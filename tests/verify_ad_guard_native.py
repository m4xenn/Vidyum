"""Run WebView2 ad isolation checks against a temporary loopback server."""
import http.server
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import webview

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from services import browser_security
from services.webview_frames import NativeFrames


class Fixture(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def do_GET(self):
        self.server.paths.append(self.path)
        body=('<script src="http://ads.localhost:PORT/banner.js"></script>'
              '<div class="ad-overlay">advertisement</div>'
              '<div class="popup-ad"><input type="password"></div>'
              '<iframe width="500" height="300" src="http://localhost:PORT/player"></iframe>'
              '<script>window.player=false;addEventListener("message",e=>window.player=e.data==="ready");</script>')
        if self.path=='/player':
            body='<video muted controls></video><script>parent.postMessage("ready","*")</script>'
        if self.path=='/banner.js':body='window.adRan=true'
        data=body.replace('PORT',str(self.server.server_port)).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/javascript' if self.path.endswith('.js') else 'text/html')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    with tempfile.TemporaryDirectory(dir=ROOT/'build') as profile, http.server.ThreadingHTTPServer(('127.0.0.1',0),Fixture) as server:
        server.paths=[]
        threading.Thread(target=server.serve_forever,daemon=True).start()
        url=f'http://127.0.0.1:{server.server_port}/movie'
        def fixture_only(uri,resolve=False):
            u=urlsplit(uri)
            return u.scheme=='http' and u.hostname in ('127.0.0.1','localhost','ads.localhost') and u.port==server.server_port
        window=webview.create_window('Local protection check',html='<html></html>',hidden=True)
        errors=[]
        def verify():
            probe=NativeFrames(window)
            try:
                assert window.events.loaded.wait(8)
                assert probe.attach()
                window.load_url(url)
                for _ in range(60):
                    time.sleep(.15)
                    if window.evaluate_js('window.player === true'):break
                assert window.evaluate_js('window.player === true'),server.paths
                assert window.evaluate_js('document.querySelector(".ad-overlay").offsetWidth===0')
                assert window.evaluate_js('document.querySelector("input").offsetWidth>0')
                assert not window.evaluate_js('!!window.adRan')
                assert '/banner.js' not in server.paths
                assert any(x['host']=='ads.localhost' and x['status']==403 for x in probe.response_failures),probe.response_failures
                window.evaluate_js("location.href=location.origin.replace('127.0.0.1','localhost')+'/unrelated';true")
                time.sleep(.7)
                current=window.evaluate_js('location.href')
                assert current==url and '/unrelated' not in server.paths,(current,server.paths)
                window.evaluate_js("location.href='/same-site';true")
                for _ in range(30):
                    if '/same-site' in server.paths:break
                    time.sleep(.1)
                assert '/same-site' in server.paths,server.paths
            except BaseException as exc:
                errors.append(exc)
            finally:
                probe.close()
                window.destroy()
        try:
            with patch.object(browser_security,'public_link',side_effect=fixture_only),patch.object(browser_security,'ad_domains',return_value={'ads.localhost'}):
                webview.start(verify,gui='edgechromium',private_mode=True,storage_path=profile)
        finally:
            server.shutdown()
        if errors:raise errors[0]
        print('PASS WebView2 blocked ad request and overlay, kept player and login controls, blocked unrelated navigation, allowed same-site link')


if __name__=='__main__':main()
