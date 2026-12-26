"""Isolated frozen native hosts and real Chromium reload, without browser registration."""
import json, os, shutil, struct, subprocess, sys, tempfile
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright


root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'src'))
from test_companion_setup import FakeRegistry
from services import companion_setup as setup

def request(proc,version):
    msg=json.dumps(dict(type='poll',extension_id=setup.extension_id(),version=version)).encode()
    proc.stdin.write(struct.pack('<I',len(msg))+msg)
    proc.stdin.flush()
    return json.loads(proc.stdout.read(struct.unpack('<I',proc.stdout.read(4))[0]))

def native(base,old,new):
    bridge=setup.extension_bridge
    with patch.object(setup,'extension_source',return_value=old/'browser-extension'), \
         patch.object(setup,'host_source',return_value=old/'browser-bridge/VDPBrowserBridge.exe'), \
         patch.object(setup,'browser_exe',return_value=old):
        setup.prepare('edge',True)
    def start():
        exe=json.loads(setup.manifest_path().read_bytes())['path']
        return subprocess.Popen([exe],stdin=subprocess.PIPE,stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
    bridge.start()
    try:
        with start() as first:
            try:
                assert request(first,'0.4.1')['jobs']==[]
                with patch.object(setup,'extension_source',return_value=new/'browser-extension'), \
                     patch.object(setup,'host_source',return_value=new/'browser-bridge/VDPBrowserBridge.exe'):
                    assert setup.sync_installed()=='updated'
                    assert setup.registered('edge')
                    assert 'reload_companion' in request(first,'0.4.1')
                    version=bridge.installed[1]
                    with start() as second:
                        try:
                            response=request(second,version)
                            assert response['jobs']==[] and 'reload_companion' not in response,response
                            assert bridge.client_connected(setup.extension_id(),version)
                        finally:second.stdin.close()
                    assert setup.sync_installed()=='current'
            finally:first.stdin.close()
    finally:bridge.close()
    print('Old and new Windows hosts served authenticated polls during upgrade',flush=True)

def browser(base,previous,new):
    ext=setup.install_root()/'BrowserExtension'
    source=base/'next'
    shutil.copytree(new/'browser-extension',source)
    def isolate(folder):
        script=folder/'background.js'
        script.write_text("""chrome.runtime.connectNative=()=>({onDisconnect:{addListener(){}},
        onMessage:{addListener(f){globalThis.receive=f}},
        postMessage(m){if(m.type==='poll')chrome.storage.local.set({fixturePoll:{version:m.version,entry:location.pathname}})}});
        const fixtureTimer=setInterval(async()=>{
          const {fixtureReply}=await chrome.storage.local.get('fixtureReply');
          if(!fixtureReply||!globalThis.receive)return;
          clearInterval(fixtureTimer);
          await chrome.storage.local.remove('fixtureReply');
          await globalThis.receive(fixtureReply);
        },250);
        """+script.read_text('utf8'),'utf8')
    isolate(source)
    shutil.copytree(previous/'browser-extension',ext,dirs_exist_ok=True)
    isolate(ext)
    current=base/'current'
    shutil.copytree(new/'browser-extension',current)
    isolate(current)
    manifest=source/'manifest.json'
    data=json.loads(manifest.read_bytes())
    old=data['version']
    data['version']=old+'.1'
    entry='worker-'+data['version']+'.js'
    (source/entry).write_text("importScripts('background.js');globalThis.testUpgrade=true;")
    data['background']['service_worker']=entry
    manifest.write_text(json.dumps(data))
    with sync_playwright() as p:
        def launch():return p.chromium.launch_persistent_context(str(base/'chromium'),executable_path=p.chromium.executable_path,
            headless=True,chromium_sandbox=True,ignore_default_args=['--disable-extensions'],
            args=['--headless=new','--disable-background-networking',f'--disable-extensions-except={ext}',f'--load-extension={ext}'])
        def check_poll(ctx,version,entry):
            page=ctx.pages[0]
            page.goto('chrome-extension://'+setup.extension_id()+'/popup.html')
            actual=page.evaluate('chrome.runtime.getManifest().version')
            assert actual==version,(actual,version,page.evaluate("chrome.storage.local.get(['fixturePoll','lastReload'])"))
            # Chromium may start the worker before Playwright attaches. Check
            # the actual outgoing poll in the isolated test port instead.
            page.wait_for_function('''async ([version,entry])=>{
                const {fixturePoll:p}=await chrome.storage.local.get('fixturePoll');
                return p?.version===version && p.entry==='/'+entry;
            }''',arg=[version,entry],timeout=18000)
            return page
        ctx=launch()
        try:
            page=check_poll(ctx,'0.4.1','background.js')
            with patch.object(setup,'extension_source',return_value=current),patch.object(setup,'host_source',return_value=new/'browser-bridge/VDPBrowserBridge.exe'):
                assert setup.sync_installed()=='updated'
            assert page.evaluate('chrome.runtime.getManifest().version')=='0.4.1'
        finally:ctx.close()
        ctx=launch()
        try:
            page=check_poll(ctx,old,'worker-'+old+'.js')
            print('Chromium relaunched with updated folder, 0.4.1 ->',old,flush=True)
            with patch.object(setup,'extension_source',return_value=source), \
                 patch.object(setup,'host_source',return_value=new/'browser-bridge/VDPBrowserBridge.exe'):
                assert setup.sync_installed()=='updated'
                reply=setup.extension_bridge.exchange(dict(type='poll',extension_id=setup.extension_id(),version=old))
            assert 'reload_companion' in reply
            page.evaluate("reply=>chrome.storage.local.set({fixtureReply:reply})",reply)
            page.wait_for_timeout(10000)
            page=check_poll(ctx,data['version'],entry)
            assert page.evaluate("async()=> (await chrome.storage.local.get('lastReload')).lastReload")==reply['reload_companion']
            print('Chromium upgraded the running unpacked extension',old,'->',data['version'])
        finally:ctx.close()

if __name__=='__main__':
    old,new=[Path(s).resolve()/'_internal' for s in sys.argv[1:]]
    with tempfile.TemporaryDirectory(dir=root/'build') as tmp:
        base=Path(tmp)
        with patch.dict(os.environ,APPDATA=tmp,LOCALAPPDATA=tmp,VIDEO_DOWNLOADER_DATA_DIR=str(base/'YoutubePro')), \
             patch.dict(sys.modules,winreg=FakeRegistry()):
            native(base,old,new)
            browser(base,old,new)
