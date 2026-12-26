import sys,json,tempfile,unittest,types
from pathlib import Path
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from services import companion_setup as setup
from services.extension_bridge import ExtensionBridge
ORIGINAL_HOST_SOURCE=setup.host_source

class FakeRegistry(types.ModuleType):
 HKEY_CURRENT_USER=1;REG_SZ=1
 def __init__(self):super().__init__('winreg');self.values={}
 class Key:
  def __init__(self,path):self.path=path
  def __enter__(self):return self
  def __exit__(self,*args):pass
 def OpenKey(self,root,path):
  if path not in self.values:raise FileNotFoundError()
  return self.Key(path)
 def CreateKey(self,root,path):self.values.setdefault(path,'');return self.Key(path)
 def SetValueEx(self,key,name,reserved,kind,value):self.values[key.path]=value
 def QueryValueEx(self,key,name):return self.values[key.path],1

class SetupTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir='build');self.root=Path(self.tmp.name);self.target=self.root/'user-profile-\u00fc';self.exe=self.root/'helper.exe';self.exe.write_bytes(b'MZ test helper')
  self.registry=FakeRegistry();self.patches=[patch.object(setup,'install_root',return_value=self.target),patch.object(setup,'host_source',return_value=self.exe),patch.object(setup,'browser_exe',return_value=self.exe),patch.dict(sys.modules,winreg=self.registry)]
  for p in self.patches:p.start()
 def tearDown(self):
  for p in reversed(self.patches):p.stop()
  setup.extension_bridge.installed=None
  self.tmp.cleanup()
 def test_explicit_consent_required_without_writes(self):
  for consent in (False,None,1,'true'):
   with self.assertRaisesRegex(ValueError,'consent_required'):setup.prepare('brave',consent)
  self.assertFalse(self.target.exists());self.assertFalse(self.registry.values)
 def test_invalid_browser(self):
  with self.assertRaisesRegex(ValueError,'invalid_browser'):setup.prepare('file:///bad',True)
 def test_missing_package(self):
  with patch.object(setup,'host_source',return_value=self.root/'absent'),self.assertRaisesRegex(ValueError,'package_incomplete'):setup.prepare('brave',True)
  self.assertFalse(self.target.exists())
 def test_prepare_complete_and_registered(self):
  result=setup.prepare('brave',True)
  self.assertTrue(result['prepared']);self.assertTrue(next(b for b in result['browsers'] if b['id']=='brave')['registered'])
  self.assertEqual((self.target/'BrowserBridge/VDPBrowserBridge.exe').read_bytes(),self.exe.read_bytes())
  manifest=json.loads(setup.manifest_path().read_text(encoding='utf-8'))
  self.assertEqual(manifest['allowed_origins'],['chrome-extension://'+setup.extension_id()+'/'])
  self.assertTrue((self.target/'BrowserExtension/icons/icon-128.png').is_file())
  self.assertNotIn(chr(92)*2,setup.registry_path('brave'))
 def test_preserves_other_approved_ids(self):
  setup.prepare('edge',True);p=setup.manifest_path();d=json.loads(p.read_text());old='chrome-extension://'+'a'*32+'/'
  d['allowed_origins']+=[old,'https://untrusted.example/'];p.write_text(json.dumps(d))
  setup.prepare('brave',True);origins=json.loads(p.read_text())['allowed_origins']
  self.assertIn(old,origins);self.assertNotIn('https://untrusted.example/',origins)
  self.assertEqual(len(self.registry.values),2)
 def test_stable_identity_after_copy(self):
  original=setup.extension_id();setup.prepare('brave',True)
  with patch.object(setup,'extension_source',return_value=self.target/'BrowserExtension'):self.assertEqual(original,setup.extension_id())
 def test_open_only_known_browser_page(self):
  with patch.object(setup.subprocess,'Popen') as launch:
   setup.open_browser('brave');self.assertEqual(launch.call_args.args[0],[str(self.exe),'--new-window','brave://extensions/'])
  with self.assertRaises(ValueError):setup.open_browser('https://evil.example')
 def test_current_client_required(self):
  b=ExtensionBridge();b.server=Mock();identity='a'*32
  b.exchange({'type':'poll','extension_id':identity,'version':'0.2.0'})
  self.assertTrue(b.client_connected(identity,'0.2.0'));self.assertFalse(b.client_connected(identity,'0.1.0'));self.assertFalse(b.client_connected('b'*32,'0.2.0'))

 def test_live_disk_and_bundle_versions_are_independent(self):
  bridge=ExtensionBridge();bridge.server=Mock()
  with patch.object(setup,'extension_bridge',bridge),patch('services.extension_bridge.time.monotonic',return_value=100) as now:
   state=setup.prepare('chrome',True)
   identity,version,digest=bridge.installed
   self.assertEqual((state['disk_version'],state['live_versions'],state['issue']),(version,[],''))
   message=dict(type='poll',extension_id=identity,version='0.4.1')
   bridge.exchange(message)
   state=setup.status()
   self.assertEqual(state['issue'],'reload')
   self.assertEqual(state['live_versions'],['0.4.1'])
   self.assertFalse(state['connected'])
   now.return_value=109
   self.assertFalse(setup.status()['issue'])
   bridge.exchange(dict(message,version=version,host_digest='old'))
   self.assertEqual(setup.status()['issue'],'reload')
   bridge.exchange(dict(message,version=version,host_digest=digest))
   self.assertEqual(setup.status()['issue'],'')
   bridge.exchange(message)
   self.assertEqual(set(setup.status()['live_versions']),{'0.4.1',version})
   now.return_value=120
   bridge.exchange(dict(message,extension_id='b'*32))
   self.assertEqual(setup.status()['issue'],'manual')
   self.assertFalse(setup.status()['connected'])

 def test_repair_requires_managed_files_and_does_not_register(self):
  with self.assertRaises(ValueError):setup.repair()
  self.assertFalse(self.target.exists())
  setup.prepare('edge',True)
  values=self.registry.values.copy()
  worker=self.target/'BrowserExtension/background.js'
  worker.unlink()
  state=setup.status()
  self.assertTrue(state['can_repair'])
  self.assertEqual(state['issue'],'repair')
  with patch.dict(setup.extension_bridge.jobs,{'active':{}}),self.assertRaisesRegex(ValueError,'busy'):
   setup.repair()
  self.assertFalse(worker.exists())
  state=setup.repair()
  self.assertEqual(worker.read_bytes(),(setup.extension_source()/'background.js').read_bytes())
  self.assertEqual(self.registry.values,values)
  self.assertEqual(state['issue'],'')
  self.assertFalse(state['connected'])

 def test_unmanaged_and_newer_files_never_replaced(self):
  setup.prepare('edge',True)
  path=self.target/'BrowserExtension/manifest.json'
  manifest=json.loads(path.read_bytes())
  for change,issue in [({'key':'custom'},'manual'),({'version':'9.9.9'},'newer')]:
   data=json.dumps(dict(manifest,**change)).encode()
   path.write_bytes(data)
   self.assertEqual(setup.status()['issue'],issue)
   with self.assertRaises(ValueError):setup.repair()
   with self.assertRaises(ValueError):setup.prepare('edge',True)
   self.assertEqual(path.read_bytes(),data)
 def test_frozen_resources_resolve_without_source_checkout(self):
  with patch.object(setup.sys,'frozen',True,create=True),patch.object(setup.sys,'_MEIPASS',str(self.root),create=True):
   self.assertEqual(setup.extension_source(),self.root/'browser-extension');self.assertEqual(ORIGINAL_HOST_SOURCE(),self.root/'browser-bridge/VDPBrowserBridge.exe')

 def test_versioned_worker_entry(self):
  source=setup.extension_source()
  manifest=json.loads((source/'manifest.json').read_bytes())
  entry=manifest['background']['service_worker']
  self.assertEqual(entry,'worker-'+manifest['version']+'.js')
  self.assertTrue((source/entry).is_file())

 def test_no_implicit_install_or_registration(self):
  self.assertEqual(setup.sync_installed(),'absent')
  self.assertFalse(self.target.exists())
  setup.prepare('edge',True)
  self.registry.values[setup.registry_path('edge')]='unrelated.json'
  self.exe.write_bytes(b'new')
  self.assertEqual(setup.sync_installed(),'absent')
  self.assertNotEqual((setup.manifest_path().parent/'VDPBrowserBridge.exe').read_bytes(),b'new')

 def test_upgrade_and_repeat(self):
  setup.prepare('edge',True)
  registrations=self.registry.values.copy()
  folder=self.target/'BrowserExtension'
  manifest=folder/'manifest.json'
  data=json.loads(manifest.read_bytes())
  data['version']='0.4.1'
  manifest.write_text(json.dumps(data))
  (folder/'background.js').write_bytes(b'old')
  (folder/'custom').write_bytes(b'keep')
  host=setup.manifest_path()
  old=json.loads(host.read_bytes())
  old['allowed_origins'].append('chrome-extension://'+'b'*32+'/')
  host.write_text(json.dumps(old))
  self.exe.write_bytes(b'new host')
  self.assertEqual(setup.sync_installed(),'updated')
  self.assertEqual(self.registry.values,registrations)
  self.assertTrue(setup.registered('edge'))
  self.assertFalse(setup.registered('chrome'))
  self.assertEqual((folder/'custom').read_bytes(),b'keep')
  self.assertEqual((folder/'background.js').read_bytes(),(setup.extension_source()/'background.js').read_bytes())
  new=json.loads(host.read_bytes())
  self.assertEqual(old['allowed_origins'],new['allowed_origins'])
  self.assertEqual(Path(new['path']).read_bytes(),b'new host')
  with patch.object(setup,'_replace',side_effect=AssertionError):
   self.assertEqual(setup.sync_installed(),'current')
  (folder/'content.js').unlink()
  self.assertEqual(setup.sync_installed(),'updated')
  self.assertTrue((folder/'content.js').exists())

 def test_wrong_key_newer_or_redirected(self):
  setup.prepare('chrome',True)
  p=self.target/'BrowserExtension/manifest.json'
  data=json.loads(p.read_bytes())
  self.exe.write_bytes(b'new')
  for fields,expected in [({'key':'other'},'unmanaged'),({'version':'9.0.0'},'newer')]:
   p.write_text(json.dumps(dict(data,**fields)))
   self.assertEqual(setup.sync_installed(),expected)
  p.write_text(json.dumps(data))
  host=setup.manifest_path()
  old=json.loads(host.read_bytes())
  old['path']=str(self.exe)
  host.write_text(json.dumps(old))
  with self.assertLogs(setup.__name__):
   self.assertEqual(setup.sync_installed(),'retry')
  self.assertFalse(setup.registered('chrome'))
  self.assertEqual(self.exe.read_bytes(),b'new')

 def test_locked_manifest_rolls_back_and_retries(self):
  setup.prepare('brave',True)
  host=setup.manifest_path()
  original=host.read_bytes()
  self.exe.write_bytes(b'new binary')
  folder=self.target/'BrowserExtension'
  (folder/'background.js').write_bytes(b'old')
  (folder/'popup.js').unlink()
  replace=setup.os.replace
  def locked(src,dest):
   if dest==host:raise PermissionError()
   replace(src,dest)
  with patch.object(setup.os,'replace',side_effect=locked),self.assertLogs(setup.__name__):
   self.assertEqual(setup.sync_installed(),'retry')
  self.assertIsNone(setup.extension_bridge.installed)
  self.assertEqual((folder/'background.js').read_bytes(),b'old')
  self.assertFalse((folder/'popup.js').exists())
  self.assertEqual(host.read_bytes(),original)
  self.assertTrue(setup.status()['can_repair'])
  self.assertFalse(setup.repair()['can_repair'])
  self.assertTrue((folder/'popup.js').exists())
  self.assertEqual(setup.sync_installed(),'current')

 def test_only_idle_known_old_clients_reload(self):
  setup.prepare('chrome',True)
  setup.sync_installed()
  bridge=ExtensionBridge()
  bridge.installed=setup.extension_bridge.installed
  identity,version,digest=bridge.installed
  msg=dict(type='poll',extension_id=identity,version=version,host_digest=digest)
  self.assertNotIn('reload_companion',bridge.exchange(msg))
  self.assertNotIn('reload_companion',bridge.exchange(dict(msg,version='9.0.0')))
  self.assertNotIn('reload_companion',bridge.exchange(dict(msg,extension_id='a'*32,version='0.1.0')))
  self.assertIn('reload_companion',bridge.exchange(dict(msg,host_digest='old')))
  msg['version']='0.4.1'
  self.assertIn('reload_companion',bridge.exchange(msg))
  import time
  bridge.jobs['busy']=dict(created=time.monotonic(),url='https://example.org')
  self.assertNotIn('reload_companion',bridge.exchange(msg))

class RouteTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  import app
  cls.client=app.app.test_client()
 def test_cross_origin_rejected(self):
  response=self.client.post('/browser-companion/action',json={'action':'prepare','browser':'brave','consent':True},headers={'Origin':'https://evil.example'})
  self.assertEqual(response.status_code,403)
 def test_setup_called_only_with_explicit_action(self):
  with patch.object(setup,'prepare',return_value={'connected':False}) as prepare:
   response=self.client.post('/browser-companion/action',json={'action':'prepare','browser':'brave','consent':True})
   self.assertEqual(response.status_code,200);prepare.assert_called_once_with('brave',True)
 def test_non_json_rejected(self):self.assertEqual(self.client.post('/browser-companion/action',data='x').status_code,403)
 def test_repair_waits_for_idle_app(self):
  with patch('app.media_download_active',return_value=True),patch.object(setup,'repair') as repair:
   response=self.client.post('/browser-companion/action',json={'action':'repair'})
   self.assertEqual(response.status_code,409)
   repair.assert_not_called()
 def test_invalid_action(self):self.assertEqual(self.client.post('/browser-companion/action',json={'action':'execute','browser':'brave'}).status_code,400)
if __name__=='__main__':unittest.main()
