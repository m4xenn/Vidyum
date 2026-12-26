"""Explicit Windows acceptance. Only a unique, temporary native host is registered."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from unittest.mock import patch
import uuid
import winreg

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from services import companion_setup as setup


def copy_extension(package, directory, host):
    shutil.copytree(package / 'browser-extension', directory)
    script = directory / 'background.js'
    text = script.read_text(encoding='utf-8')
    assert text.count(setup.HOST_NAME) == 1
    script.write_text(text.replace(setup.HOST_NAME, host), encoding='utf-8')
    return json.loads((directory / 'manifest.json').read_bytes())['version']


def run(base, old, new, browser):
    host = 'com.vidyum.fixture_' + uuid.uuid4().hex
    folder = base / 'BrowserExtension'
    first = copy_extension(old, base / 'old', host)
    last = copy_extension(new, base / 'new', host)
    assert first != last
    registry = r'Software\Chromium\NativeMessagingHosts'
    key = registry + '\\' + host
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry):
        pass  # Never create browser registry roots.
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key):
            raise RuntimeError('Unexpected fixture name collision')
    except FileNotFoundError:
        pass
    bridge = setup.extension_bridge
    def launch():
        return browser.launch_persistent_context(str(base/'chromium'),
            executable_path=browser.executable_path, headless=True, chromium_sandbox=True, env=dict(os.environ),
            ignore_default_args=['--disable-extensions'],
            args=['--headless=new','--disable-background-networking',
                  f'--disable-extensions-except={folder}',f'--load-extension={folder}'])

    def heartbeat(version):
        with bridge.lock:
            bridge.clients.clear()
        context = launch()
        try:
            page = context.pages[0]
            page.goto('chrome-extension://'+setup.extension_id()+'/popup.html')
            assert page.evaluate('chrome.runtime.getManifest().version') == version
            deadline = time.monotonic()+15
            while not setup.status()['connected'] and time.monotonic()<deadline:
                page.wait_for_timeout(200)
            if not setup.status()['connected']:
                reason = page.evaluate("""host=>new Promise(resolve=>{
                    const port=chrome.runtime.connectNative(host);
                    port.onDisconnect.addListener(()=>resolve(chrome.runtime.lastError?.message));
                    port.onMessage.addListener(reply=>resolve(reply.error||'received'));
                    port.postMessage({type:'poll'});
                    setTimeout(()=>resolve('timeout'),3000);
                })""",host)
                raise RuntimeError('No authenticated browser heartbeat: '+str(reason))
            print('PASS real Chromium native heartbeat',version,flush=True)
            assert bridge.take_command() is None
            if version==first:
                extension.return_value = base/'new'
                binary.return_value = new/'browser-bridge/VDPBrowserBridge.exe'
                assert setup.sync_installed()=='updated'
                state=setup.status()
                assert state['issue']=='reload' and state['live_versions']==[first],state
                assert state['disk_version']==last and not state['connected']
                print('PASS browser still on old version while updated files are on disk',flush=True)
            if version==last:
                assert not setup.status()['issue']
                token = uuid.uuid4().hex
                link = 'https://fixture.example/watch'
                message = dict(type='download_page',extension_id=setup.extension_id(),
                               version=version,id=token,url=link)
                def send(data):
                    result=page.evaluate('([host,data])=>chrome.runtime.sendNativeMessage(host,data)',
                                         [host,data])
                    assert result.get('jobs')==[],result
                send(dict(message,version=first))
                assert bridge.take_command() is None
                send(message)
                assert bridge.take_command()==dict(id=token,url=link)
                page.wait_for_timeout(2200)
                send(message)
                assert bridge.take_command() is None
                print('PASS stale version ignored, one command across two native connections',flush=True)
        finally:
            context.close()

    browsers = {'chrome':('Chromium','chrome','unused',registry)}
    with patch.dict(os.environ,APPDATA=str(base),LOCALAPPDATA=str(base),
                    VIDEO_DOWNLOADER_DATA_DIR=str(base/'YoutubePro')), \
         patch.object(setup,'HOST_NAME',host),patch.object(setup,'BROWSERS',browsers), \
         patch.object(setup,'install_root',return_value=base), \
         patch.object(setup,'browser_exe',return_value=Path(browser.executable_path)), \
         patch.object(setup,'extension_source',return_value=base/'old') as extension, \
         patch.object(setup,'host_source',return_value=old/'browser-bridge/VDPBrowserBridge.exe') as binary:
        assert setup.registry_path('chrome') == key
        bridge.start()
        try:
            assert setup.sync_installed() == 'absent'
            assert not setup.registered('chrome') and not folder.exists()
            try:
                setup.prepare('chrome',False)
            except ValueError as exc:
                assert str(exc)=='consent_required'
            else:
                raise AssertionError('Setup without consent')
            assert not setup.registered('chrome') and not folder.exists()
            setup.prepare('chrome',True)
            assert setup.registered('chrome') and not setup.status()['connected']
            heartbeat(first)
            assert setup.registered('chrome') and setup.sync_installed()=='current'
            heartbeat(last)
        finally:
            bridge.close()
            if setup._points_here('chrome'):
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER,key)
            assert not setup._points_here('chrome')
            print('PASS temporary host removed',flush=True)


if __name__=='__main__':
    old,new = [Path(path).resolve()/'_internal' for path in sys.argv[1:]]
    with tempfile.TemporaryDirectory(dir=ROOT/'build',prefix='native-test-') as temp, sync_playwright() as p:
        run(Path(temp),old,new,p.chromium)
