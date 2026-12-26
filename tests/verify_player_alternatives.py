"""Isolated Chromium tests. All documents are synthetic and routed locally."""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from services.media_discovery import DISCOVERY_SNAPSHOT
from services.player_controls import alternative_script
from services.webview_frames import merge_frames

PAGE='https://watch.example/episode/1'
OLD='https://player.example/old'
NEXT='https://next.example/player'
HTML=f"""<section data-player-region>
<div><button data-player-source="a" class="active">Server A</button>
<button data-player-source="b">Server B</button></div>
<div class="player-container"><iframe width="600" height="320" data-src="{OLD}" src="{OLD}"></iframe></div>
</section><script>
window.switches=0;
document.querySelectorAll('button').forEach(btn=>btn.addEventListener('click',()=>{{
  window.switches++;
  document.querySelector('.active').classList.remove('active');
  btn.classList.add('active');
  document.querySelector('iframe').src='{NEXT}';
}}));
</script>"""


def run():
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=p.chromium.executable_path,headless=True,chromium_sandbox=True)
        page=browser.new_page()
        assets={PAGE:HTML,OLD:'<a href="/other">Yeni site adresimize girmek için tıklayın</a>',
                NEXT:'<video width="600" height="320" src="https://media.example/video.mp4"></video>'}
        page.route('**/*',lambda r:r.fulfill(content_type='text/html; charset=utf-8',body=assets[r.request.url])
                   if r.request.url in assets else r.abort())
        page.goto(PAGE)
        def snapshot():
            return merge_frames(page.evaluate(DISCOVERY_SNAPSHOT),[
                {'key':1,'parent':None,'snapshot':page.frames[1].evaluate(DISCOVERY_SNAPSHOT)}])
        first=snapshot()
        assert first['moved_frames']==[OLD] and not first['players']
        assert page.evaluate(alternative_script(PAGE,OLD,[]))==['a','b']
        page.frames[1].wait_for_url(NEXT)
        second=snapshot()
        assert second['embeds'][0]['url']==NEXT and second['players']
        assert not page.evaluate(alternative_script(PAGE,NEXT,['a','b']))
        assert page.evaluate('window.switches')==1
        # Simulate a provider error when the browser cannot supply HTTP status.
        from services.site_browser import SiteBrowser
        from types import SimpleNamespace
        assets[OLD]='<title>404 Not Found</title><h1>404 Not Found</h1>nginx/1.14.0'
        page.goto(PAGE)
        dead=snapshot()
        assert dead['broken_frames']==[OLD]
        session=dict(window=SimpleNamespace(evaluate_js=page.evaluate),url=PAGE)
        assert SiteBrowser._try_alternative(session,dead)
        page.frames[1].wait_for_url(NEXT)
        page.wait_for_load_state()
        assert snapshot()['players'] and page.evaluate('window.switches')==1
        assets[OLD]='<title>404 Not Found</title><h1>404 Not Found</h1>Sign in'
        page.goto(PAGE)
        assert not snapshot().get('broken_frames')
        for change in (
            "btn.remove()", "btn.disabled=true", "btn.innerText='Fragman'",
            "btn.setAttribute('data-url','https://other.example/')",
            "btn.dataset.playerSource='a'", "btn.style.display='none'",
            "btn.classList.add('active')", "btn.classList.add('ad-container')",
            "document.querySelector('section').insertAdjacentHTML('beforeend','<input type=password>')",
            "document.querySelector('.player-container').append(document.createElement('iframe'))",
        ):
            page.goto(PAGE)
            page.evaluate("()=>{const btn=document.querySelectorAll('button')[1];"+change+"}")
            assert not page.evaluate(alternative_script(PAGE,OLD,[])),change
            assert page.evaluate('window.switches')==0
        from services.player_activation import inspection_script
        for markup in (
            '<div class="play-box-iframe"><div class="image-container"><div class="play-button"></div></div></div>',
            '<div class="player"><input type="checkbox" class="play-toggle" id="play"><label class="facade" for="play"><span class="play-ico"></span>Film — Oynat</label><iframe hidden></iframe></div>'
        ):
            style='<style>.player,.facade,.play-box-iframe{display:grid;place-items:center;width:640px;height:360px}.play-button{width:100px;height:100px}input{display:none}</style>'
            for blocked in (False,True):
                assets[PAGE]=style+('<form>'+markup+'</form>' if blocked else markup)
                page.goto(PAGE)
                page.evaluate("()=>{window.starts=0;document.querySelector('.facade,.play-button').addEventListener('click',()=>window.starts++)}")
                page.evaluate(inspection_script(PAGE))
                page.evaluate(inspection_script(PAGE))
                assert page.evaluate('window.starts')==int(not blocked)
        browser.close()
    print('PASS 404 recovery, two poster types, form guards, visible sibling switch, stale lazy URL, loop guard and 10 negative cases')


if __name__=='__main__':
    run()
