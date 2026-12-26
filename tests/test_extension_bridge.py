import sys, pathlib,unittest,tempfile,os,json,time,threading,struct,subprocess
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'src'))
from services.extension_bridge import ExtensionBridge

class BridgeTests(unittest.TestCase):
 def test_navigation_hint_is_scoped_and_does_not_stop_success(self):
  url='https://example.com/watch'
  job=self.b.jobs['job']=dict(url=url,created=time.monotonic(),event=threading.Event())
  m=dict(type='navigation_hint',id='job',page=url,reason='page_redirect')
  for bad in (dict(page=url+'/other'),dict(id='other'),dict(reason='unexpected'),dict(reason=['ad_filter'])):
   self.b.exchange(m|bad)
  self.assertNotIn('navigation_hint',job)
  self.b.exchange(m)
  self.assertFalse(job['event'].is_set())
  self.assertEqual(job['navigation_hint'],'page_redirect')
  self.b.exchange(m|dict(reason='redirect_filter'))
  self.b.exchange(m|dict(reason='client_blocked'))
  self.assertEqual(job['navigation_hint'],'redirect_filter')
  with patch('services.extension_bridge.public_url',return_value=True):
   self.b.exchange(dict(type='result',id='job',page=url,source='https://cdn.example/movie.mp4'))
  self.assertTrue(job['event'].is_set())
  self.assertTrue(job['result'])

 def test_navigation_hint_only_replaces_timeout(self):
  from services.diagnostics import NavigationIssue,error_code
  url='https://example.com/watch'
  for reason in ('page_redirect','client_blocked','ad_filter','redirect_filter'):
   self.b.jobs['job']=dict(url=url,created=time.monotonic(),event=threading.Event(),navigation_hint=reason)
   with patch.object(self.b,'available',return_value=True),patch('services.extension_bridge.public_url',return_value=True):
    with self.assertRaises(NavigationIssue) as raised:self.b.resolve(url,timeout=0)
    self.assertEqual(error_code(raised.exception),reason)
   self.assertFalse(self.b.jobs)

 def test_simultaneous_inspections_share_one_browser_job(self):
  results=[];failures=[]
  def resolve():
   try:results.append(self.b.resolve('https://example.com/watch',timeout=2))
   except Exception as error:failures.append(type(error).__name__)
  with patch.object(self.b,'available',return_value=True),patch('services.extension_bridge.public_url',return_value=True):
   workers=[threading.Thread(target=resolve) for _ in range(2)]
   for worker in workers:worker.start()
   deadline=time.monotonic()+1
   while time.monotonic()<deadline:
    with self.b.lock:
     if len(self.b.jobs)==1 and next(iter(self.b.jobs.values())).get('waiters')==2:break
    time.sleep(.01)
   with self.b.lock:
    self.assertEqual(len(self.b.jobs),1);identity=next(iter(self.b.jobs));self.assertEqual(self.b.jobs[identity]['waiters'],2)
   self.b.exchange({'type':'result','id':identity,'page':'https://example.com/watch','source':'https://cdn.example/video.mp4'})
   for worker in workers:worker.join(3)
  self.assertFalse(failures);self.assertEqual(len(results),2);self.assertEqual(results[0],results[1]);self.assertFalse(self.b.jobs)
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir='build');self.env=patch.dict(os.environ,VIDEO_DOWNLOADER_DATA_DIR=self.tmp.name);self.env.start();self.b=ExtensionBridge();self.b.start()
 def tearDown(self):self.b.close();self.env.stop();self.tmp.cleanup()
 def request(self,msg,token=None,origin=None):
  headers={'Authorization':'Bearer '+(token or self.b.secret),'Content-Type':'application/json'}
  if origin:headers['Origin']=origin
  with urlopen(Request(f'http://127.0.0.1:{self.b.server.server_port}/exchange',data=json.dumps(msg).encode(),headers=headers),timeout=2) as r:return json.load(r)
 def test_focus_only_targets_pending_app_owned_jobs(self):
  self.b.jobs['job']={'url':'https://example.com/watch','created':time.monotonic(),'event':threading.Event()}
  with self.assertRaises(ValueError):self.b.request_focus('https://example.com/other')
  self.b.request_focus('https://example.com/watch');self.assertEqual(self.b.exchange({'type':'poll'})['jobs'][0]['focus_seq'],1)
  self.b.request_focus('https://example.com/watch');self.assertEqual(self.b.exchange({'type':'poll'})['jobs'][0]['focus_seq'],2)
 def test_player_notice_requires_exact_migration_and_retains_identity(self):
  original='https://www.hdfilmizle.to/dizi/test/sezon-1/bolum-1/'
  target=original.replace('.to/','.vip/')
  job=self.b.jobs['j']=dict(created=time.monotonic(),url=original,event=threading.Event())
  msg=dict(type='episode_notice',id='j',page=original,notice=target,title='Test episode')
  with patch('services.extension_bridge.public_url',return_value=True):
   for bad in (dict(title=''),dict(page=target),dict(notice=target+'?x'),dict(notice=target.replace('bolum-1','bolum-2'))):
    self.b.exchange(msg|bad)
    self.assertEqual(job['url'],original)
   self.assertEqual(self.b.exchange(msg)['jobs'][0]['expected_title'],'Test episode')
   self.assertEqual(job['url'],target)
   self.b.request_focus(original)
   self.assertEqual(job['focus_seq'],1)
   self.b.exchange(msg|dict(title='Another episode'))
   self.assertEqual(job['expected_title'],'Test episode')
   with self.assertRaises(ValueError):
    self.b.exchange(dict(type='result',id='j',page=original,source='https://cdn.example/test.mp4'))
   self.assertFalse(job['event'].is_set())
   self.b.exchange(dict(type='navigation_failed',id='j',page=target))
   self.assertTrue(job['event'].is_set())
 def test_moved_document_requires_exact_destination_and_identity(self):
  target='https://www.hdfilmizle.vip/dizi/test/sezon-1/bolum-1/'
  live=target.replace('.vip/','.live/')
  job=self.b.jobs['j']=dict(created=time.monotonic(),url=target,expected_title='Test episode',event=threading.Event())
  msg=dict(type='result',id='j',page=target,document_title='Test episode',document_url=live,preview=False,source='https://cdn.example/file.mp4')
  with patch('services.extension_bridge.public_url',return_value=True):
   for other in [live+'?session=x',live+'#x',live.replace('.live/','.live.other/'),live.replace('bolum-1','bolum-2'),live.replace('https:','http:')]:
    with self.assertRaises(ValueError):self.b.exchange(msg|dict(document_url=other))
   for bad in [dict(preview=True),dict(document_title='Other')]:
    with self.assertRaises(ValueError):self.b.exchange(msg|bad)
   self.assertFalse(job['event'].is_set())
   self.b.exchange(msg)
   self.assertEqual(job['result']['embed'],live)
   self.assertEqual(job['result']['source_headers'][msg['source']]['Referer'],live)

 def test_failed_navigation_distinguishes_moved_from_original(self):
  from services.diagnostics import error_code
  for moved in (False,True):
   url='https://example.com/a'
   original='https://example.com/old' if moved else url
   title='Test episode' if moved else None
   event=threading.Event();event.set()
   self.b.jobs['j']=dict(created=time.monotonic(),url=url,original_url=original,expected_title=title,event=event,failed=True)
   with patch.object(self.b,'available',return_value=True),patch('services.extension_bridge.public_url',return_value=True):
    with self.assertRaises(ValueError) as caught:self.b.resolve(url,timeout=1,expected_title=title,original_url=original)
   self.assertEqual(error_code(caught.exception),'episode_connection' if moved else 'network_error')
   self.assertFalse(self.b.jobs)
 def test_terminal_navigation_error_requires_matching_page(self):
  job=self.b.jobs['j']=dict(created=time.monotonic(),url='https://example.com/a',event=threading.Event())
  msg=dict(type='navigation_failed',id='j',page='https://example.com/b')
  self.assertEqual(len(self.b.exchange(msg)['jobs']),1)
  self.assertFalse(job['event'].is_set())
  msg['page']=job['url']
  self.assertEqual(self.b.exchange(msg)['jobs'],[])
  self.assertTrue(job['event'].is_set())
  self.assertTrue(job['failed'])
 def test_moved_episode_checks_top_document_and_rejects_preview(self):
  original='https://example.com/1'
  target='https://new.example.com/1'
  job=self.b.jobs['j']=dict(created=time.monotonic(),url=target,expected_title='Episode 1',original_url=original,event=threading.Event())
  self.b.request_focus(original)
  outgoing=self.b.exchange({'type':'poll'})['jobs'][0]
  self.assertEqual(outgoing['expected_title'],'Episode 1')
  self.assertEqual(outgoing['focus_seq'],1)
  msg=dict(type='result',id='j',page=target,source='https://cdn.example/movie.mp4',document_url=target,document_title='Episode 1',preview=False)
  with patch('services.extension_bridge.public_url',return_value=True):
   for changes in (dict(document_url=original),dict(document_title='Episode 2'),dict(document_title=None),dict(preview=True)):
    with self.assertRaises(ValueError):self.b.exchange(dict(msg,**changes))
    self.assertFalse(job['event'].is_set())
   self.b.exchange(msg)
   self.assertEqual(job['result']['title'],'Episode 1')
   self.assertTrue(job['event'].is_set())
 def test_unauthorized(self):
  with self.assertRaises(HTTPError) as e:self.request({},token='wrong')
  self.assertEqual(e.exception.code,403)
 def test_web_origin(self):
  # Reject-before-body can surface as a reset on Windows when unread bytes
  # remain. Both outcomes must be fail-closed, with no exchange side effects.
  with self.assertRaises((HTTPError,ConnectionError)) as error:self.request({},origin='https://example.com')
  if isinstance(error.exception,HTTPError):self.assertEqual(error.exception.code,403)
  self.assertEqual(self.b.seen,0);self.assertFalse(self.b.jobs)
  self.assertIn('language',self.request({}))
 def test_disconnected_noop(self):self.assertIsNone(self.b.resolve('https://example.com'))
 def job(self):
  self.request({});result=[]
  with patch('services.extension_bridge.public_url',return_value=True):
   t=threading.Thread(target=lambda:result.append(self.b.resolve('https://example.com/watch',timeout=2)));t.start()
   for _ in range(100):
    jobs=self.request({})['jobs']
    if jobs:break
    time.sleep(.01)
  return t,result,jobs[0]
 def test_resolve(self):
  t,result,j=self.job()
  with patch('services.extension_bridge.public_url',return_value=True):self.request({'type':'result','id':j['id'],'page':j['url'],'source':'https://example.com/video.m3u8','kind':'hls'})
  t.join(3);self.assertEqual(result[0]['discovery_method'],'extension');self.assertNotIn('Cookie',result[0]['source_headers'][result[0]['stream']]);self.assertFalse(self.b.jobs)
 def test_embedded_origin_only(self):
  self.b.jobs['id']={'url':'https://movie.example/watch','created':time.monotonic(),'event':threading.Event()}
  msg=dict(type='result',id='id',page='https://movie.example/watch',source='https://cdn.example/film.mpd',kind='dash')
  with patch('services.extension_bridge.public_url',side_effect=lambda url,resolve: url in (msg['source'],'https://player.example')):
   for invalid in ['https://player.example/embed?token=x','https://user@player.example','http://127.0.0.1','https://private.example','https://player.example\r\nCookie:x']:
    with self.assertRaises(ValueError):self.b.exchange(dict(msg,playerOrigin=invalid))
   self.b.exchange(dict(msg,playerOrigin='https://player.example'))
  data=self.b.jobs['id']['result']
  self.assertEqual(data['source_headers'][msg['source']],{'Referer':'https://player.example/'})
  self.assertEqual(data['embed'],msg['page'])
  self.assertEqual(data['source_types'][msg['source']],'dash')
 def test_bad_page_and_private(self):
  self.b.jobs['id']={'url':'https://example.com','created':time.monotonic(),'event':threading.Event()}
  for page,source in [('https://evil.example','https://example.com/a'),('https://example.com','http://127.0.0.1/a')]:
   with self.assertRaises(HTTPError):self.request({'type':'result','id':'id','page':page,'source':source})
 def test_drm(self):
  self.b.jobs['id']={'url':'https://example.com','created':time.monotonic(),'event':threading.Event()}
  with patch('services.extension_bridge.public_url',return_value=True),self.assertRaises(HTTPError):self.request({'type':'result','id':'id','page':'https://example.com','source':'https://example.com/a','drm':True})
 def test_expired(self):
  self.b.jobs['old']={'url':'https://example.com','created':time.monotonic()-181};self.assertEqual(self.request({})['jobs'],[])
 def test_generic_handoff_cached(self):
  from services.generic_resolver import GenericResolver
  browser=unittest.mock.Mock()
  resolver=GenericResolver(browser=browser)
  data={'stream':'https://cdn.example/a.mp4','streams':['https://cdn.example/a.mp4'],'title':'Test','thumbnail':'','headers':{}}
  with patch('services.extension_bridge.extension_bridge.resolve',return_value=data) as resolve,patch('services.generic_resolver.public_url',return_value=True):
   self.assertEqual(resolver.details('https://example.com/watch'),data)
   self.assertEqual(resolver.details('https://example.com/watch'),data)
   self.assertEqual(resolve.call_count,1);browser.discover.assert_not_called()
 def test_supported_verification_stays_in_desktop(self):
  from services.site_resolver import extract_media_info
  from services.site_browser import BrowserRequired
  for prompt in (BrowserRequired('token',verification=True),BrowserRequired('token',player_moved=True)):
   with patch('services.site_resolver.site_resolver.extract',side_effect=prompt),patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.generic_resolver.generic_resolver.extract') as fallback:
    with self.assertRaises(BrowserRequired):extract_media_info(None,'https://www.fullhdfilmizlesene.now/film/example/')
    fallback.assert_not_called()

 def test_automatic_wait_extends_only_on_focus(self):
  url='https://example.com/watch'
  for focused,expected in [(False,30),(True,120)]:
   clock=[0]
   def wait(seconds):
    if focused and clock[0]==0:self.b.request_focus(url)
    clock[0]+=10
    return False
   with patch.object(self.b,'available',return_value=True),patch('services.extension_bridge.public_url',return_value=True),patch('services.extension_bridge.time') as fake,patch('services.extension_bridge.threading.Event') as event:
    fake.monotonic.side_effect=lambda:clock[0]
    event.return_value.wait.side_effect=wait
    with self.assertRaises(ValueError):self.b.resolve(url,automatic=True)
    self.assertEqual(clock[0],expected)
    self.assertFalse(self.b.jobs)

 def test_supported_interaction_uses_extension(self):
  from services.site_resolver import extract_media_info
  from services.site_browser import BrowserRequired
  with patch('services.site_resolver.site_resolver.extract',side_effect=BrowserRequired('token')),patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.generic_resolver.generic_resolver.extract',return_value={'id':'extension'}) as external:
   self.assertEqual(extract_media_info(None,'https://www.fullhdfilmizlesene.now/film/example/'),{'id':'extension'})
   external.assert_called_once()
 def test_supported_interaction_without_extension_preserved(self):
  from services.site_resolver import extract_media_info
  from services.site_browser import BrowserRequired
  with patch('services.site_resolver.site_resolver.extract',side_effect=BrowserRequired('token')),patch('services.extension_bridge.extension_bridge.available',return_value=False),self.assertRaises(BrowserRequired):
   extract_media_info(None,'https://www.fullhdfilmizlesene.now/film/example/')
 def test_language_changes_are_sent_on_every_exchange_without_jobs(self):
  from state.app_state import state
  with patch.dict(state,current_lang='fr'):
   self.assertEqual(self.request({'type':'poll'})['language'],'fr')
   state['current_lang']='ja'
   self.assertEqual(self.request({'type':'poll'})['language'],'ja')
   state['current_lang']='unsupported'
   self.assertEqual(self.request({'type':'poll'})['language'],'en')
 def test_language_is_not_controlled_by_extension_message(self):
  from state.app_state import state
  with patch.dict(state,current_lang='de'):
   self.assertEqual(self.request({'type':'poll','language':'fr'})['language'],'de')
 def test_set_language_route_syncs_live_bridge(self):
  import app
  from state.app_state import state
  with patch.dict(state,current_lang='tr'),patch.object(app,'save_settings_to_file') as save:
   data=app.app.test_client().post('/set-lang',json={'lang':'fr','persist':False}).get_json()
   self.assertEqual(data['status'],'success')
   self.assertEqual(self.request({'type':'poll'})['language'],'fr')
   save.assert_not_called()
 def test_native_host(self):
  folder=pathlib.Path(self.tmp.name)/'YoutubePro';folder.mkdir();(folder/'extension-endpoint.json').write_text(json.dumps({'port':self.b.server.server_port,'token':self.b.secret}))
  data=b'{"type":"poll"}';host=pathlib.Path(__file__).resolve().parents[1]/'scripts/extension_native_host.py'
  p=subprocess.run([sys.executable,str(host)],input=struct.pack('<I',len(data))+data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=dict(os.environ,APPDATA=self.tmp.name),timeout=5)
  n=struct.unpack('<I',p.stdout[:4])[0];self.assertEqual(json.loads(p.stdout[4:4+n])['jobs'],[]);self.assertIn(json.loads(p.stdout[4:4+n])['language'],('tr','en','de','es','fr','pt','ru','zh','ja','hi'))
if __name__=='__main__':unittest.main()
