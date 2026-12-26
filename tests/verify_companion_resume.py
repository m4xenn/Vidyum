"""Isolated companion resume check. No live requests or external application launches."""
import json,os,time
from pathlib import Path
import sys
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[1];folder=ROOT/'build/companion-resume/ui';folder.mkdir(parents=True,exist_ok=True)
profile=folder/'profiles'/str(time.time_ns())/'YoutubePro';profile.mkdir(parents=True)
os.environ['APPDATA']=str(profile.parent)
os.environ['LOCALAPPDATA']=str(profile.parent/'local')
os.environ['VIDEO_DOWNLOADER_DATA_DIR']=str(profile)
sys.path.insert(0,str(ROOT/'src'))
import app
import subprocess,struct
from services import companion_setup
from services.extension_bridge import extension_bridge
def heartbeat(version):
 data=json.dumps(dict(type='poll',extension_id=companion_setup.extension_id(),version=version)).encode()
 reply=subprocess.run([str(companion_setup.host_source())],input=struct.pack('<I',len(data))+data,
     stdout=subprocess.PIPE,timeout=8,creationflags=subprocess.CREATE_NO_WINDOW,check=True)
 result=json.loads(reply.stdout[4:])
 assert 'error' not in result and result['jobs']==[],result
from utils import file_helpers
from state.app_state import state
file_helpers.SETTINGS_FILE=str(profile/'settings.json');file_helpers.LEGACY_SETTINGS_FILE=str(profile/'legacy.json')
state['current_download_path']=r'C:\Videos'
client=app.app.test_client();submissions=[];pending=[]
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
 browser=p.chromium.launch(headless=True,chromium_sandbox=True)
 context=browser.new_context(viewport={'width':1040,'height':800},device_scale_factor=1)
 page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
 def route(r):
  u=urlsplit(r.request.url)
  if u.hostname!='127.0.0.1':r.abort();return
  if u.path=='/check-components':r.fulfill(json={'ready':True});return
  if u.path.startswith(('/components/','/app-update/')):r.fulfill(json={'status':'up_to_date'});return
  from unittest.mock import patch
  from services.site_browser import PlayerUnavailable,NoPlayerFound,BrowserRequired
  if case=='native' and u.path=='/browser-companion/status':
   with patch.object(companion_setup,'browser_exe',return_value=Path('browser')),patch.object(companion_setup,'registered',return_value=False):
    response=client.post(u.path,json={})
   state_mock['connected']=response.json['connected']
   r.fulfill(json=response.json);return
  if u.path.startswith('/browser-companion/'):
   if u.path.endswith('/action'):
    req=json.loads(r.request.post_data)
    actions.append(req['action'])
    assert req['browser']=='chrome' and req['consent']
    state_mock['prepared']=True
   r.fulfill(json=dict(status='success',folder='C:/test',browsers=[
    dict(id='chrome',installed=True,registered=state_mock['prepared'])],**state_mock));return
  if u.path=='/get-info':
   url=json.loads(r.request.post_data)['url']
   pending.append(url)
   if state_mock['connected'] and case not in ('already','repeat'):
    r.fulfill(json=dict(status='success',url=url,title='Sample',video_qualities=[],is_live=case=='live'));return
   exc={'site':PlayerUnavailable(404),'verify':BrowserRequired('a'*32,verification=True),
        'player':BrowserRequired('b'*32),'network':TimeoutError(),'other':ValueError('unsupported')
        }.get(case,NoPlayerFound('Sayfada indirilebilir ana video kaynağı bulunamadı.'))
   with patch.object(app,'extract_media_info',side_effect=exc):
    response=client.post('/get-info',json={'url':url})
   r.fulfill(json=response.json);return
  if u.path=='/download':
   submissions.append(json.loads(r.request.post_data)['urls'])
   r.fulfill(json={'status':'error','message':'test stop'});return
  if 'draft' in u.path:
   r.fulfill(json={'status':'success','items':[]});return
  response=client.open(u.path+('?' + u.query if u.query else ''),method=r.request.method,data=r.request.post_data,
       headers={k:v for k,v in r.request.headers.items() if k.lower() in ('content-type','origin','sec-fetch-site')},base_url='http://127.0.0.1:18081')
  r.fulfill(status=response.status_code,content_type=response.content_type,body=response.data)
 context.route('**/*',route)
 page.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText:async path=>{window.testCopy=path}}})")
 page.add_init_script("localStorage.setItem('ytpro_lang','tr');document.addEventListener('DOMContentLoaded',()=>document.body.dataset.welcomeSeen='true');")
 page.set_default_timeout(6500)
 for case in ('native','preview','add','download','cancel','skip','changed','already','site','verify','network','other','missing','player','live','repeat','reconnect'):
  print('Checking',case,flush=True)
  actions=[];pending=[];submissions=[]
  state_mock=dict(connected=case=='already',prepared=case=='reconnect',needs_update=False,package_ready=case!='missing')
  if case=='native':extension_bridge.start()
  page.goto('http://127.0.0.1:18081/')
  url='https://example.com/'+case
  page.locator('#urlInput').fill(url)
  if case=='add':page.locator('#addBtn').click()
  if case in ('download','live'):page.locator('#dlBtn').click()
  offer=page.locator('#companionOffer')
  if case in ('already','site','verify','network','other','missing'):
   page.wait_for_function('!qualityLoadingURL && (!sourceDiagnosis.hidden || !document.getElementById("siteInspection").hidden)')
   assert pending==[url] and offer.is_hidden(),(pending,errors)
  else:
   offer.wait_for()
   assert not actions and not submissions
   if case=='skip':
    page.locator('#companionSkip').click()
   else:
    page.locator('#companionAccept').click()
    page.locator('#companionPending').wait_for()
    if case=='preview':
     assert page.locator('#companionPrepare').is_disabled()
     page.locator('#companionConsent').check()
     page.locator('#companionPrepare').click()
     page.wait_for_function('!companionBusy && companionState.prepared')
     assert actions==['prepare','browser'],actions
     assert page.evaluate('window.testCopy')=='C:/test'
    if case=='cancel':page.locator('#companionCancel').click()
    if case=='changed':
     page.evaluate('closeSettings()')
     page.locator('#urlInput').fill('')
   if case=='native':
    heartbeat('0.0.1')
    page.wait_for_function('companionState.needs_update')
    assert not page.evaluate('companionState.connected') and pending==[url]
    heartbeat(page.evaluate('companionState.extension_version'))
   else:state_mock['connected']=True
   if case in ('native','preview'):page.wait_for_function('companionState.connected')
   else:page.evaluate('Promise.all([refreshCompanion(),refreshCompanion()])')
   page.wait_for_function('!qualityLoadingURL && !addingLinks && !downloadSubmitting')
   page.wait_for_timeout(300)
   assert offer.is_hidden()
   assert pending==[url]*(1 if case in ('skip','cancel','changed') else 2),(pending,errors)
   assert submissions==([[url]] if case=='download' else []),(submissions,errors)
   assert page.evaluate('downloadQueue')==([url] if case in ('add','download','live') else [])
  if case=='native':extension_bridge.close()
  assert not errors,errors
  print('PASS',case,flush=True)
 browser.close()
