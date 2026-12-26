"""User-initiated companion setup using bundled assets; no Python/PowerShell required."""
import tempfile,logging,threading
import base64,hashlib,json,os,re,shutil,subprocess,sys
from pathlib import Path
from services.extension_bridge import HOST_NAME,extension_bridge

BROWSERS={
 'brave':('Brave','brave','BraveSoftware/Brave-Browser/Application/brave.exe',r'Software\Google\Chrome\NativeMessagingHosts'),
 'chrome':('Chrome','chrome','Google/Chrome/Application/chrome.exe',r'Software\Google\Chrome\NativeMessagingHosts'),
 'edge':('Edge','edge','Microsoft/Edge/Application/msedge.exe',r'Software\Microsoft\Edge\NativeMessagingHosts'),
}
def resource_root():
 return Path(sys._MEIPASS) if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2]
def install_root():
 return Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'VideoDownloaderPro'
def extension_source():return resource_root()/'browser-extension'
def host_source():
 return resource_root()/('browser-bridge/VDPBrowserBridge.exe' if getattr(sys,'frozen',False) else 'dist/BrowserBridge/VDPBrowserBridge.exe')
def extension_id():
 manifest=json.loads((extension_source()/'manifest.json').read_text(encoding='utf-8'))
 key=base64.b64decode(manifest['key'],validate=True)
 return ''.join(chr(ord('a')+int(c,16)) for c in hashlib.sha256(key).hexdigest()[:32])
def browser_exe(browser):
 if browser not in BROWSERS:raise ValueError('invalid_browser')
 suffix=BROWSERS[browser][2]
 for env in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA'):
  base=os.environ.get(env)
  if base:
   p=Path(base)/suffix
   if p.is_file():return p
 return None
def manifest_path():return install_root()/'BrowserBridge'/f'{HOST_NAME}.json'
def registry_path(browser):
 if browser not in BROWSERS:raise ValueError('invalid_browser')
 return BROWSERS[browser][3]+chr(92)+HOST_NAME

def _linked(path):
 return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()

def _owned_host():
 p=manifest_path()
 if any(_linked(q) for q in (install_root(),p.parent,p)):
  raise ValueError('redirected_host')
 data=json.loads(p.read_text(encoding='utf-8'))
 target=Path(data['path'])
 origins=data['allowed_origins']
 if (data['name']!=HOST_NAME or data['type']!='stdio' or target.parent!=p.parent
     or not re.fullmatch(r'VDPBrowserBridge(?:-[a-f0-9]{64})?\.exe',target.name)
     or _linked(target) or not isinstance(origins,list)
     or 'chrome-extension://'+extension_id()+'/' not in origins):
  raise ValueError('foreign_host')
 return data

def _points_here(browser):
 import winreg
 try:
  with winreg.OpenKey(winreg.HKEY_CURRENT_USER,registry_path(browser)) as key:
   value,kind=winreg.QueryValueEx(key,'')
  return kind==winreg.REG_SZ and Path(value)==manifest_path()
 except FileNotFoundError:
  return False

def registered(browser):
 try:
  return _points_here(browser) and Path(_owned_host()['path']).is_file()
 except (ImportError,OSError,ValueError,KeyError,TypeError):return False

def _digest(path):
 with path.open('rb') as f:
  return hashlib.file_digest(f,'sha256').hexdigest()

def _replace(path,content):
 path.parent.mkdir(parents=True,exist_ok=True)
 with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
  temp=Path(out.name)
  try:
   out.write(content)
   out.close()
   os.replace(temp,path)
  finally:
   out.close()
   temp.unlink(missing_ok=True)

def _sync_files():
 if not any(_points_here(b) for b in BROWSERS):
  return 'absent'
 folder=install_root()/'BrowserExtension'
 manifest=folder/'manifest.json'
 if _linked(install_root()) or _linked(folder) or _linked(manifest) or not manifest.is_file():
  return 'unmanaged'
 host=_owned_host()
 source=extension_source()
 current=json.loads(manifest.read_text(encoding='utf-8'))
 bundle=json.loads((source/'manifest.json').read_text(encoding='utf-8'))
 if not isinstance(current,dict) or current.get('key')!=bundle['key']:
  return 'unmanaged'
 if _version(current['version'])>_version(bundle['version']):
  return 'newer'
 # Keep the original folder and unrelated files. Commit the version last.
 changes=[]
 for item in sorted(source.rglob('*'),key=lambda f:f==source/'manifest.json'):
  if not item.is_file():continue
  dest=folder/item.relative_to(source)
  for part in (dest,*dest.parents):
   if part==folder:break
   if _linked(part):raise ValueError('redirected_asset')
  old=dest.read_bytes() if dest.exists() else None
  new=item.read_bytes()
  if old!=new:changes.append((dest,old,new))
 binary=host_source()
 digest=_digest(binary)
 active=Path(host['path'])
 if not active.is_file() or _digest(active)!=digest:
  # Windows can keep the old executable mapped while a browser is open.
  target=active.with_name('VDPBrowserBridge-'+digest+'.exe')
  if _linked(target):raise ValueError('redirected_binary')
  if not target.exists() or _digest(target)!=digest:
   _replace(target,binary.read_bytes())
   if _digest(target)!=digest:raise ValueError('binary_mismatch')
  if active!=target:
   host['path']=str(target)
   changes.append((manifest_path(),manifest_path().read_bytes(),json.dumps(host,indent=2).encode()))
 applied=[]
 try:
  for path,old,new in changes:
   _replace(path,new)
   applied.append((path,old))
 except OSError:
  for path,old in reversed(applied):
   try:
    if old is None:path.unlink(missing_ok=True)
    else:_replace(path,old)
   except OSError:pass  # Next launch reconciles every file even at equal version.
  raise
 extension_bridge.installed=(extension_id(),bundle['version'],digest)
 for stale in active.parent.glob('VDPBrowserBridge-*.exe'):
  if (stale!=Path(host['path']) and re.fullmatch(r'VDPBrowserBridge-[a-f0-9]{64}\.exe',stale.name)
      and not _linked(stale)):
   try:
    if _digest(stale)==stale.stem.split('-')[1]:stale.unlink()
   except OSError:pass
 return 'updated' if changes else 'current'

_setup_lock=threading.RLock()
_sync_result=None

def sync_installed():
 global _sync_result
 with _setup_lock:
  _sync_result=_sync_once()
  return _sync_result

def _sync_once():
 extension_bridge.installed=None
 try:
  return _sync_files()
 except (ImportError,OSError,ValueError,KeyError,TypeError):
  logging.getLogger(__name__).warning('Companion sync deferred',exc_info=True)
  return 'retry'

def _version(value):
 if not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){2,3}',value):
  raise ValueError('invalid_version')
 return tuple(map(int,value.split('.')))

def _disk_state(folder,bundle):
 manifest=folder/'manifest.json'
 if any(_linked(path) for path in (install_root(),folder,manifest)):
  return 'unmanaged',None
 if not manifest.is_file():
  return 'absent',None
 try:
  current=json.loads(manifest.read_bytes())
  if not isinstance(current,dict) or current.get('key')!=bundle['key']:
   return 'unmanaged',None
  local,target=_version(current.get('version')),_version(bundle['version'])
  if local>target:return 'newer',current['version']
  if local<target:return 'old',current['version']
  for name in ('background.js','popup.js',bundle['background']['service_worker']):
   path=folder/name
   if _linked(path):return 'unmanaged',None
   if not path.is_file():return 'incomplete',current['version']
  return 'current',current['version']
 except (OSError,ValueError,KeyError,TypeError):
  return 'unmanaged',None

def status():
 with _setup_lock:
  return _status()

def _status():
 folder=install_root()/'BrowserExtension'
 bundle=json.loads((extension_source()/'manifest.json').read_bytes())
 version,identity=bundle['version'],extension_id()
 disk,local=_disk_state(folder,bundle)
 live=extension_bridge.live_clients()
 versions=sorted((v for i,v in live if i==identity),key=_version)
 connected=version in versions
 older=any(_version(v)<_version(version) for v in versions)
 newer=any(_version(v)>_version(version) for v in versions)
 installed=extension_bridge.installed
 stale_host=bool(connected and installed and installed[:2]==(identity,version)
                 and live[identity,version]!=installed[2])
 browsers=[{'id':b,'name':v[0],'installed':browser_exe(b) is not None,'registered':registered(b)}
           for b,v in BROWSERS.items()]
 known=any(b['registered'] for b in browsers)
 ready=host_source().is_file()
 repairable=False
 if ready and disk in ('old','current','incomplete'):
  try:
   if any(_points_here(b) for b in BROWSERS):
    _owned_host()
    repairable=True
  except (ImportError,OSError,ValueError,KeyError,TypeError):
   pass
 issue=''
 if disk=='newer' or newer:issue='newer'
 elif disk=='unmanaged' or (live and not versions):issue='manual'
 elif repairable and (disk!='current' or _sync_result=='retry' or not known):issue='repair'
 elif older or stale_host:issue='reload' if known and disk=='current' else 'manual'
 elif disk in ('old','incomplete') or (known and disk=='absent'):issue='manual'
 return {'connected':connected,'needs_update':older,'extension_id':identity,
  'extension_version':version,'disk_version':local,'live_versions':versions,'issue':issue,
  'can_repair':repairable and issue=='repair','disk_state':disk,
  'folder':str(folder),'prepared':disk in ('current','old','newer','incomplete'),
  'package_ready':ready,'browsers':browsers}

def repair():
 with _setup_lock:
  if not _status()['can_repair']:raise ValueError('manual_setup')
  with extension_bridge.lock:
   if extension_bridge.jobs:raise ValueError('busy')
  if sync_installed() not in ('updated','current'):raise ValueError('repair_failed')
  return _status()

def prepare(browser,consent):
 global _sync_result
 with _setup_lock:
  _prepare(browser,consent)
  _sync_result='current'
  return _status()

def _prepare(browser,consent):
 if browser not in BROWSERS:raise ValueError('invalid_browser')
 if consent is not True:raise ValueError('consent_required')
 if browser_exe(browser) is None:raise ValueError('browser_missing')
 exe=host_source()
 if not exe.is_file():raise ValueError('package_incomplete')
 source=extension_source();identity=extension_id()
 folder=install_root()/'BrowserExtension';host=manifest_path()
 disk,_=_disk_state(folder,json.loads((source/'manifest.json').read_bytes()))
 if disk in ('unmanaged','newer') or any(_linked(p) for p in (host.parent,host)):
  raise ValueError('manifest_conflict')
 if host.exists():_owned_host()
 if _linked(host.parent/'VDPBrowserBridge.exe'):raise ValueError('manifest_conflict')
 for item in source.rglob('*'):
  if _linked(folder/item.relative_to(source)):raise ValueError('manifest_conflict')
 host.parent.mkdir(parents=True,exist_ok=True)
 shutil.copytree(source,folder,dirs_exist_ok=True)
 target=host.parent/'VDPBrowserBridge.exe'
 if not target.is_file() or _digest(target)!=_digest(exe):
  try:_replace(target,exe.read_bytes())
  except PermissionError:
   target=target.with_name('VDPBrowserBridge-'+_digest(exe)+'.exe')
   if not target.is_file() or _digest(target)!=_digest(exe):_replace(target,exe.read_bytes())
 origins={'chrome-extension://'+identity+'/'}
 if host.exists():
  previous=json.loads(host.read_text(encoding='utf-8'))
  if previous.get('name')!=HOST_NAME:raise ValueError('manifest_conflict')
  origins.update(o for o in previous.get('allowed_origins',[]) if isinstance(o,str) and re.fullmatch(r'chrome-extension://[a-p]{32}/',o))
 data={'name':HOST_NAME,'description':'Vidyum companion','path':str(target),'type':'stdio','allowed_origins':sorted(origins)}
 _replace(host,json.dumps(data,indent=2).encode())
 import winreg
 with winreg.CreateKey(winreg.HKEY_CURRENT_USER,registry_path(browser)) as key:winreg.SetValueEx(key,'',0,winreg.REG_SZ,str(host))
 version=json.loads((source/'manifest.json').read_text(encoding='utf-8'))['version']
 extension_bridge.installed=(identity,version,_digest(target))

def open_browser(browser):
 if browser not in BROWSERS:raise ValueError('invalid_browser')
 executable=browser_exe(browser)
 if executable is None:raise ValueError('browser_missing')
 subprocess.Popen([str(executable),'--new-window',BROWSERS[browser][1]+'://extensions/'])
def open_folder():
 folder=install_root()/'BrowserExtension'
 if not (folder/'manifest.json').is_file():raise ValueError('prepare_first')
 os.startfile(str(folder))
