"""Isolated UI diagnosis check. No live requests or external application launches."""
import json,os,time
from pathlib import Path
import sys
from urllib.parse import urlsplit
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];folder=ROOT/'build/diagnosis/ui';folder.mkdir(exist_ok=True)
profile=folder/'profiles'/str(time.time_ns());profile.mkdir(parents=True)
os.environ['VIDEO_DOWNLOADER_DATA_DIR']=str(profile)
sys.path.insert(0,str(ROOT/'src'))
import app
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
  if u.path=='/source/open':
   submissions.append(json.loads(r.request.post_data))
   r.fulfill(json={'status':'success'});return
  from services.site_browser import PlayerUnavailable
  from services.diagnostics import NavigationIssue
  if u.path=='/get-info':
   case=json.loads(r.request.post_data)['url'].split('/')[-1]
   if case=='local':r.abort();return
   exc={'redirect':NavigationIssue('page_redirect'),'filter':NavigationIssue('redirect_filter'),'ads':NavigationIssue('ad_filter'),'client':NavigationIssue('client_blocked'),'site':PlayerUnavailable(404),'connection':TimeoutError('SECRET'),'app':ModuleNotFoundError('SECRET'),'unknown':ValueError('SECRET'),'disk':OSError('disk full')}[case]
   pending.append(case)
   with patch.object(app,'extract_media_info',side_effect=exc):
    response=client.post('/get-info',json=json.loads(r.request.post_data))
   r.fulfill(json=response.json);return
  with patch.object(app.app_updater,'installed_notes',return_value=None), patch.object(app,'ensure_download_state'):
   response=client.open(u.path+('?' + u.query if u.query else ''),method=r.request.method,data=r.request.post_data,
        headers={k:v for k,v in r.request.headers.items() if k.lower() in ('content-type','origin','sec-fetch-site')},base_url='http://127.0.0.1:18081')
  r.fulfill(status=response.status_code,content_type=response.content_type,body=response.data)
 context.route('**/*',route)
 page.add_init_script("""localStorage.setItem('ytpro_lang','tr');
 document.addEventListener('DOMContentLoaded',()=>document.body.dataset.welcomeSeen='true');
 window.copiedReport = null;
 Object.defineProperty(navigator, 'clipboard', {value: {writeText: async text => window.copiedReport = text}});
 """)
 page.goto('http://127.0.0.1:18081/')
 page.set_default_timeout(7500)
 box=page.locator('#sourceDiagnosis')
 for test,label in [('site','Kaynak sitenin yanıtı'),('connection','Bağlantı sorunu'),('app','Uygulama sorunu'),('disk','Cihaz sorunu'),('unknown','Neden belirlenemedi'),('local','Uygulama sorunu'),('redirect','Sayfa yönlendirmesi'),('filter','Tarayıcı filtresi'),('ads','Tarayıcı filtresi'),('client','Tarayıcı filtresi')]:
  url='https://example.com/'+test
  page.locator('#urlInput').fill(url)
  page.wait_for_function("label=>!document.getElementById('sourceDiagnosis').hidden && document.getElementById('sourceDiagnosisTitle').innerText===label",arg=label)
  assert 'SECRET' not in box.inner_text()
  if test in ('redirect','filter','ads','client'):
   box.screenshot(path=str(folder/(test+'.png')))
  if test=='site':
   assert '404' in box.inner_text()
   box.screenshot(path=str(folder/'site.png'))
   assert '404' in page.evaluate("queueErrorLabel('player_http_404')")
   assert 'Kaynak sitenin yanıtı' in page.evaluate("queueErrorLabel('player_http_404')")
   assert 'Uygulama sorunu' in page.evaluate("queueErrorLabel('app_error')")
   assert 'Bağlantı sorunu' in page.evaluate("queueErrorLabel('network_error')")
   assert 'Cihaz sorunu' in page.evaluate("queueErrorLabel('disk_full')")
   assert page.evaluate("Object.values(appMessageLocales).every(m=>m['error.player_http_404'].includes('404')&&m['diagnosis.site']&&m['diagnosis.open'])")
   assert not submissions
   page.locator('#sourceOpen').click()
   page.wait_for_timeout(300)
   assert submissions==[{'url':url}]
   page.locator('#sourceRetry').click()
   page.wait_for_timeout(600)
   assert pending==['site','site'],pending
  print('PASS',test,box.inner_text(),flush=True)
 page.locator('#urlInput').fill('')
 assert box.is_hidden()
 page.evaluate("document.getElementById('sourceOpen').click()")
 page.wait_for_timeout(150)
 assert len(submissions)==1
 page.locator('#urlInput').fill('https://example.com/site')
 page.locator('#sourceDiagnosticReport').click()
 page.wait_for_function("!document.getElementById('diagnosticsText').hidden")
 report=page.locator('#diagnosticsText').input_value()
 assert 'player_http_404' in report and 'Operation' in report
 assert 'example.com' not in report and 'SECRET' not in report
 assert page.evaluate('window.copiedReport') is None
 page.locator('#diagnosticsCopy').click()
 assert page.evaluate('window.copiedReport')==report
 print('PASS diagnostics preview and explicit copy',flush=True)
 assert not errors,errors
 browser.close()
app.download_manager.close()
