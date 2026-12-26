"""Isolated Chromium iframe -> companion -> bridge -> real local HLS download."""
import functools, http.server, json, os, shutil, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from extension_fixture import companion_worker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))


class Assets(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def guess_type(self, path):
        if path.endswith('.playlist'):
            return 'application/vnd.apple.mpegurl'
        if path.endswith('.m3u8'):
            return 'application/octet-stream'
        return super().guess_type(path)

    def do_GET(self):
        if self.path=='/denied.html':
            self.send_error(403)
            return
        if self.path=='/playlist-data':
            data=(Path(self.directory)/'master.playlist').read_bytes()
            self.send_response(200)
            self.send_header('Content-Type','application/octet-stream')
            self.send_header('Content-Disposition','inline; filename="master.m3u8"')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path.endswith(('.m3u8', '.ts')) and self.headers.get('Referer') != 'http://player.test/':
            self.send_error(403)
            return
        super().do_GET()


def check(base):
    os.environ.update(APPDATA=str(base), LOCALAPPDATA=str(base/'local'),
                      VIDEO_DOWNLOADER_DATA_DIR=str(base/'YoutubePro'))
    from services.extension_bridge import ExtensionBridge
    from services.generic_resolver import generic_resolver
    from core.queue_manager import DownloadManager
    assets = base/'assets'
    assets.mkdir()
    out = base/'out'
    out.mkdir()
    ffmpeg = Path(shutil.which('ffmpeg'))
    subprocess.run([str(ffmpeg),'-loglevel','error','-f','lavfi','-i','color=blue:s=320x180:r=5:d=65',
                    '-f','lavfi','-i','sine=duration=65','-c:v','libx264','-g','25','-c:a','aac',
                    '-hls_playlist_type','vod',str(assets/'movie.m3u8'),'-map','0:v','-c:v','libvpx',
                    str(assets/'play.webm')],check=True,timeout=40)
    (assets/'index.html').write_text("""<script src="http://ads.test/ad.js"></script>
        <div class="ad-overlay">sponsored</div>
        <div class="popup-ad"><button>Keep controls</button></div>
        <div class="advertisement-overlay"><div class="cf-turnstile">verification</div></div>
        <iframe width="560" height="320" src="http://player.test/embed.html?private=1"></iframe>""")
    (assets/'ad.js').write_text('window.adLoaded=true;')
    (assets/'poster.html').write_text("""<title>Test episode</title><h1>Test episode</h1>
        <div class="player-container">
          <div class="play-that-video" style="width:480px;height:270px"><picture><img alt="Test episode"></picture></div>
          <div class="card-video" hidden><iframe width="560" height="320" data-src="http://player.test/embed.html"></iframe></div>
        </div>
        <script>
        window.starts=0;
        const box=document.querySelector('.player-container'),cover=box.firstElementChild;
        const mode=location.search.slice(1);
        if(mode==='missing'||mode==='denied'){
          const region=document.createElement('section');
          region.dataset.playerRegion='';
          box.before(region);
          region.innerHTML='<button class="active" data-player-source="1">A</button><button data-player-source="2">B</button>';
          region.append(box);
          const iframe=box.querySelector('iframe');
          iframe.dataset.src='http://player.test/'+mode+'.html';
          window.switches=0;
          region.lastElementChild.previousElementSibling.addEventListener('click',()=>{
            window.switches++;
            iframe.src='http://player.test/embed.html';
          });
        }
        if(mode==='paired'||mode==='svg'||mode==='svg-wrong'){
          const frame=box.querySelector('iframe');
          frame.parentElement.className='video-container';
          frame.className='';
          if(mode==='svg')box.style.cssText='position:absolute;top:calc(100vh - 132px);left:8px';
          cover.setAttribute('aria-label','Play video');
          if(mode!=='paired'){
            box.className='player--area udvb-container';
            frame.parentElement.className='after-player';
            cover.className='before-player';
            cover.insertAdjacentHTML('beforeend','<svg></svg>');
            if(mode==='svg-wrong')cover.querySelector('img').alt='Another movie';
          }
        }
        if(mode==='ok')box.insertAdjacentHTML('afterend','<div hidden><input type=password></div>');
        if(mode==='login')box.insertAdjacentHTML('afterend','<input type=password>');
        if(mode==='challenge')box.insertAdjacentHTML('afterend','<div class="cf-turnstile"></div>');
        if(mode==='ad')box.classList.add('ad-container');
        if(mode==='ambiguous')box.after(box.cloneNode(true));
        if(mode==='wrong')cover.querySelector('img').alt='Other movie';
        if(mode==='overlay')box.insertAdjacentHTML('afterend','<div style="position:fixed;inset:0"></div>');
        if(mode==='ok'||mode==='notice'){
          box.style.position='relative';
          const layer=document.createElement('div');
          layer.style.cssText='position:absolute;inset:0;z-index:2147483644';
          if(mode==='notice')layer.textContent='Confirm';
          layer.addEventListener('click',()=>starts+=10);
          box.append(layer);
        }
        cover.onclick=()=>{
          starts++;
          const f=box.querySelector('iframe');
          cover.hidden=true;f.parentElement.hidden=false;f.src=f.dataset.src;
        };
        </script>""")
    (assets/'standalone.html').write_text("""<title>Test episode</title>
    <style>.player,.facade,.play-box-iframe{display:grid;place-items:center;width:480px;height:270px}
    .play-button{width:96px;height:96px}input{display:none}</style>
    <body><script>
    window.starts=0;
    const mode=location.search.slice(1);
    document.body.insertAdjacentHTML('beforeend',mode.startsWith('label')?
      '<div class="player"><input id="toggle" class="play-toggle" type="checkbox"><label class="facade" for="toggle"><span class="play-ico">Oynat</span></label><iframe hidden></iframe></div>':
      '<div class="play-box-iframe"><div class="image-container"><div class="play-button"></div></div></div>');
    const box=document.querySelector('.player,.play-box-iframe');
    const control=box.querySelector('.play-button,label');
    if(mode==='ad')box.classList.add('ad-container');
    if(mode==='label-checked')document.querySelector('input').checked=true;
    if(mode==='label-form'){const form=document.createElement('form');document.body.append(form);form.append(box)}
    if(mode==='overlay')box.insertAdjacentHTML('afterend','<div style="position:fixed;inset:0"></div>');
    if(mode==='challenge')box.insertAdjacentHTML('afterend','<div class="cf-turnstile"></div>');
    if(mode==='duplicate')box.after(box.cloneNode(true));
    control.addEventListener('click',()=>{
      window.starts++;
      box.innerHTML='<iframe width="480" height="270" src="http://player.test/embed.html"></iframe>';
    });
    </script>""")
    (assets/'embed.html').write_text("""<title>Test movie</title><video muted autoplay width="400" height="225"></video>
    <script>fetch('/movie.m3u8',{referrerPolicy:'origin'});fetch('/play.webm').then(r=>r.blob()).then(b=>{
    const v=document.querySelector('video');v.src=URL.createObjectURL(b);v.play()})</script>""")
    # The first twelve unrelated requests must not crowd out the iframe.
    (assets/'busy.html').write_text("""<title>Test episode</title><script>
    Promise.all(Array.from({length:12},(_,i)=>fetch('/clip.playlist?other='+i))).then(()=>{
      const frame=document.createElement('iframe');frame.width=560;frame.height=320;
      frame.src='http://player.test/busy-player.html';document.body.append(frame);
    });</script><body></body>""")
    (assets/'clip.playlist').write_text('#EXTM3U\n#EXTINF:12,\nclip.ts\n#EXT-X-ENDLIST\n')
    (assets/'feature.playlist').write_bytes((assets/'movie.m3u8').read_bytes())
    (assets/'master.playlist').write_text('#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=320x180\nfeature.playlist\n')
    (assets/'declared.html').write_text("""<title>Declared movie</title>
    <video width="480" height="270" preload="none">
      <source src="/playlist-data" type="application/vnd.apple.mpegurl">
    </video><script>fetch('/playlist-data')</script>""")
    (assets/'busy-player.html').write_text("""<div id="host"></div>
    <script>
    const outer=document.querySelector('#host').attachShadow({mode:'open'});
    outer.innerHTML='<div></div>';
    const inner=outer.firstChild.attachShadow({mode:'open'});
    inner.innerHTML='<video preload="metadata" width="400" height="225"></video>';
    fetch('/clip.playlist');fetch('/play.webm').then(r=>r.blob()).then(b=>{
    const v=inner.querySelector('video');v.src=URL.createObjectURL(b);
    setTimeout(()=>{fetch('/master.playlist');fetch('/feature.playlist')},5100);
    })</script>""")
    ext = base/'extension' 
    shutil.copytree(ROOT/'browser-extension',ext)
    domains=ext/'ad-domains.json'
    domains.write_text(json.dumps(json.loads(domains.read_text())+['ads.test']))
    # Substitute the native port only. No browser registration or user profile.
    script = ext/'background.js'
    script.write_text("""globalThis.sent=[];
    chrome.runtime.connectNative=()=>({onDisconnect:{addListener(){}},
    onMessage:{addListener(f){globalThis.receive=f}},postMessage(m){if(['result','episode_notice','navigation_hint'].includes(m.type))sent.push(m)}});
    """ + script.read_text(encoding='utf8'),encoding='utf8')
    page = 'http://movie.test/index.html'
    server = http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Assets,directory=str(assets)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            rules = ', '.join(f'MAP {name}.test 127.0.0.1:{server.server_port}' for name in ('movie','player','ads'))
            ctx = p.chromium.launch_persistent_context(str(base/'profile'),executable_path=p.chromium.executable_path,
                headless=True,chromium_sandbox=True,ignore_default_args=['--disable-extensions'],
                args=['--headless=new','--no-proxy-server','--host-resolver-rules='+rules,
                f'--disable-extensions-except={ext}',f'--load-extension={ext}'])
            try:
                ctx.on('weberror',lambda err:print('Browser error',err.error,flush=True))
                from services.companion_setup import extension_id
                ctx.pages[0].goto(f'chrome-extension://{extension_id()}/popup.html')
                worker = companion_worker(ctx,extension_id())
                worker.evaluate("url=>receive({jobs:[{id:'test',url}]})",page)
                for _ in range(60):
                    ctx.pages[0].wait_for_timeout(250)
                    result = worker.evaluate('sent[0]')
                    if result:
                        break
                assert result, worker.evaluate('[...jobs.values()]')
                assert result['source']=='http://player.test/movie.m3u8' and result['kind']=='hls',result
                assert result['playerOrigin']=='http://player.test',result
                tracked=next(tab for tab in ctx.pages if tab.url==page)
                assert not tracked.evaluate('Boolean(window.adLoaded)')
                assert tracked.locator('.ad-overlay').is_hidden()
                assert tracked.locator('.cf-turnstile').is_visible() and tracked.locator('button').is_visible()
                normal=ctx.new_page()
                normal.goto(page)
                assert normal.evaluate('window.adLoaded') and normal.locator('.ad-overlay').is_visible()
                await_rules='chrome.declarativeNetRequest.getSessionRules()'
                assert len(worker.evaluate(await_rules))==1
                worker.evaluate('receive({jobs:[]})')
                assert worker.evaluate(await_rules)==[]
                tracked.locator('.ad-overlay').wait_for(state='visible',timeout=6000)
                tracked.reload()
                assert tracked.evaluate('window.adLoaded')
                print('PASS ad network rule, overlay, verification, untracked tab and cleanup')
                worker.evaluate("receive({jobs:[{id:'busy',expected_title:'Test episode',url:'http://movie.test/busy.html'}]})")
                for _ in range(64):
                    ctx.pages[0].wait_for_timeout(250)
                    choice=worker.evaluate("sent.find(s=>s.id==='busy')")
                    if choice:break
                assert choice and choice['source']=='http://player.test/master.playlist', (choice,worker.evaluate('[...jobs.values()]'))
                worker.evaluate('receive({jobs:[]})')
                assert choice['document_title']=='Test episode' and choice['document_url']=='http://movie.test/busy.html'
                print('PASS muted start and verified top-level episode identity')
                print('PASS nested open shadow roots, 12 unrelated streams, same-frame clip, delayed video and quality master')
                worker.evaluate("receive({jobs:[{id:'declared',url:'http://movie.test/declared.html'}]})")
                for _ in range(48):
                    ctx.pages[0].wait_for_timeout(250)
                    found=worker.evaluate("""()=>{const j=jobs.get('declared');
                        return j?.candidates.filter(c=>selectable(j,c)&&c.role==='master').length}""")
                    if found:break
                assert found==1,worker.evaluate("[...jobs.values()]")
                assert not worker.evaluate("sent.some(m=>m.id==='declared')")
                worker.evaluate('receive({jobs:[]})')
                print('PASS declared HLS, extensionless response and explicit selection only')
                for mode in ('ad','label-form','label-checked','challenge','overlay','duplicate','button','label'):
                    url='http://movie.test/standalone.html?'+mode
                    with ctx.expect_page() as opened:
                        worker.evaluate("job=>receive({jobs:[job]})",dict(id=mode,url=url,expected_title='Test episode'))
                    tab=opened.value
                    tab.wait_for_url(url)
                    tab.wait_for_timeout(3200)
                    positive=mode in ('button','label')
                    assert tab.evaluate('window.starts')==int(positive),mode
                    if positive:
                        for _ in range(48):
                            if worker.evaluate("id=>sent.some(s=>s.id===id&&s.kind==='hls')",mode):break
                            tab.wait_for_timeout(250)
                        else:raise AssertionError('No HLS handoff for '+mode)
                    worker.evaluate('receive({jobs:[]})')
                    tab.close()
                print('PASS standalone poster and label to HLS, six negative checks')
                poster='http://movie.test/poster.html'
                for mode in ('denied','missing'):
                    url=poster+'?'+mode
                    with ctx.expect_page() as opened:
                        worker.evaluate("job=>receive({jobs:[job]})",dict(id=mode,url=url,expected_title='Test episode'))
                    tab=opened.value
                    tab.wait_for_url(url)
                    for _ in range(60):
                        if worker.evaluate("id=>jobs.get(id)?.state==='playerDenied'||sent.some(s=>s.id===id&&s.kind==='hls')",mode):break
                        tab.wait_for_timeout(250)
                    assert tab.evaluate('window.starts')==1
                    assert tab.evaluate('window.switches')==int(mode=='missing'),mode
                    if mode=='denied':
                        assert worker.evaluate("jobs.get('denied').state")== 'playerDenied'
                        assert not worker.evaluate("sent.some(s=>s.id==='denied')")
                    else:
                        assert worker.evaluate("sent.some(s=>s.id==='missing'&&s.kind==='hls')")
                    worker.evaluate('receive({jobs:[]})')
                    tab.close()
                print('PASS 403 surfaced without retry and 404 switched to working HLS')
                for mode in ('challenge','login','ad','ambiguous','wrong','overlay','notice','mismatch','svg-wrong','svg','paired','ok'):
                    url=poster+'?'+mode
                    title='Other episode' if mode=='mismatch' else 'Test episode'
                    with ctx.expect_page() as opened:
                        worker.evaluate("job=>receive({jobs:[job]})",dict(id=mode,url=url,expected_title=title))
                    tab=opened.value
                    tab.wait_for_url(url)
                    tab.wait_for_timeout(3300)
                    positive=mode in ('ok','paired','svg')
                    assert tab.evaluate('window.starts')==int(positive),mode
                    if positive:
                        for _ in range(48):
                            if worker.evaluate("id=>sent.some(s=>s.id===id&&s.kind==='hls')",mode):break
                            tab.wait_for_timeout(250)
                        else:raise AssertionError('Missing HLS after poster activation')
                    worker.evaluate('receive({jobs:[]})')
                    tab.close()
                print('PASS three poster layouts to HLS and nine negative poster checks')
                # Intercept all requests for this synthetic episode. No live page
                # or external video is used for the address change.
                old='https://www.hdfilmizle.to/dizi/test/sezon-1/bolum-1/'
                new=old.replace('.to/','.vip/')
                player='https://vidrame.pro/fixture'
                movie=new+'sample.webm'
                watch='https://freeflix.life/movie/test-771'
                def fixture(route):
                    url=route.request.url
                    if url==watch:
                        html="""<title>Fixture movie</title><button type="button" class="primary watch-btn"
                          data-id="771" data-kind="movie">watch</button>
                          <div id="global-player-overlay" class="hidden"></div>
                          <script>window.started=0;document.querySelector('button').addEventListener('click',()=>started++)</script>"""
                    elif url==old:
                        html=(assets/'poster.html').read_text().replace('http://player.test/embed.html',player)
                    elif url==player:
                        html=f'<meta charset="utf-8"><a href="{new}">Yeni site adresimize girmek için tıklayın</a>'
                    elif url==new:
                        html=f'<h1>Test episode</h1><video width="480" height="270" muted autoplay src="{movie}"></video>'
                    elif url==movie:
                        return route.fulfill(path=assets/'play.webm',content_type='video/webm')
                    else:return route.abort()
                    route.fulfill(body=html,content_type='text/html; charset=utf-8')
                ctx.route('https://**/*',fixture)
                with ctx.expect_page() as opening:
                    worker.evaluate("url=>receive({jobs:[{id:'watch',url}]})",watch)
                watch_tab=opening.value
                watch_tab.wait_for_url(watch)
                assert any(r['id']==9202 for r in worker.evaluate(await_rules))
                watch_tab.wait_for_timeout(4000)
                assert watch_tab.evaluate('window.started')==0
                # A bare watch button is insufficient. Validate movie identity,
                # an initialized empty overlay, and a clear view of the button.
                watch_tab.evaluate('''()=>{
                    const b=document.querySelector('button');
                    const a=document.createElement('div');a.className='actions';b.before(a);a.append(b);
                    b.style.cssText='width:90px;height:32px';
                    const box=document.querySelector('#global-player-overlay');
                    box.style.display='none';box.dataset.initialized='true';
                    box.innerHTML='<iframe id="player-iframe" sandbox="" src=""></iframe>';
                    document.body.insertAdjacentHTML('beforeend','<div class="title-row"><h1>Other</h1></div><div aria-modal="true" style="display:none">Notice</div>');
                }''')
                watch_tab.wait_for_timeout(2300)
                assert watch_tab.evaluate('window.started')==0
                watch_tab.evaluate('''()=>{document.querySelector('h1').innerText='Test';
                    document.querySelector('[aria-modal]').style.display='block'}''')
                watch_tab.wait_for_timeout(2300)
                assert watch_tab.evaluate('window.started')==0
                watch_tab.evaluate("document.querySelector('[aria-modal]').style.display='none'")
                watch_tab.wait_for_function('window.started===1',timeout=6000)
                watch_tab.wait_for_timeout(2300)
                assert watch_tab.evaluate('window.started')==1
                assert not worker.evaluate("sent.some(s=>s.type==='navigation_hint')")
                watch_tab.evaluate("()=>{location.assign('https://landing.test/other?private=hidden')}")
                for _ in range(24):
                    hint=worker.evaluate("sent.find(s=>s.id==='watch'&&s.type==='navigation_hint')")
                    if hint:break
                    ctx.pages[0].wait_for_timeout(200)
                assert hint and hint['reason']=='redirect_filter' and 'hidden' not in json.dumps(hint),hint
                print('PASS blocked external navigation distinguished from ad resources')
                worker.evaluate('receive({jobs:[]})')
                assert worker.evaluate(await_rules)==[]
                watch_tab.close()
                print('PASS overlay activated once, bare button, title mismatch and visible modal rejected')
                move=ExtensionBridge()
                pending=move.jobs['move']=dict(url=old,created=time.monotonic(),event=threading.Event())
                with patch('services.extension_bridge.public_url',side_effect=lambda url,**kw:url in (new,movie)):
                    worker.evaluate('r=>receive(r)',move.exchange(dict(type='poll')))
                    for kind in ('episode_notice','result'):
                        for _ in range(56):
                            event=worker.evaluate("kind=>sent.find(s=>s.id==='move'&&s.type===kind)",kind)
                            if event:break
                            ctx.pages[0].wait_for_timeout(250)
                        assert event,kind
                        worker.evaluate('r=>receive(r)',move.exchange(event))
                assert pending['result']['stream']==movie and pending['result']['title']=='Test episode'
                assert pending['original_url']==old and pending['url']==new
                print('PASS synthetic poster, exact episode move, title guard and 65s media handoff')
            finally:
                ctx.close()
        bridge = ExtensionBridge()
        job = bridge.jobs['test'] = dict(url=page,created=time.monotonic(),event=threading.Event())
        bridge.start()
        try:
            with patch('services.extension_bridge.public_url',side_effect=lambda u,resolve: u in (result['source'],result['playerOrigin'])):
                framed=json.dumps(result).encode()
                response=subprocess.check_output([sys.executable,str(ROOT/'scripts/extension_native_host.py')],
                    input=struct.pack('<I',len(framed))+framed,timeout=10)
                assert json.loads(response[4:])['jobs']==[]
        finally:
            bridge.close()
        details = job['result']
        local = f'http://127.0.0.1:{server.server_port}/movie.m3u8'
        details.update(stream=local,streams=[local],source_headers={local:details['source_headers'][result['source']]},
                       source_types={local:'hls'})
        generic_resolver.cache[page]=(generic_resolver.clock(),details)
        with patch('services.media_discovery.public_url',return_value=True),patch('services.generic_resolver.public_url',return_value=True),patch('services.secure_transport.attach_network_guard'),patch('core.queue_manager.show_notification'):
            manager=DownloadManager()
            try:
                manager.submit([page],dict(format='video',quality='max',embed_subs=False),str(out),str(ffmpeg.parent))
                manager.wait()
            finally:
                manager.close()
        files=list(out.glob('*.mp4'))
        assert len(files)==1, list(out.iterdir())
        data=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(files[0])]))
        assert {s['codec_type'] for s in data['streams']} >= {'audio','video'}
        assert abs(float(data['format']['duration'])-65)<1
        subprocess.run([str(ffmpeg),'-v','error','-xerror','-i',str(files[0]),'-f','null','-'],check=True,timeout=30)
        print('PASS Chromium iframe, opaque MIME, origin-only Referer, 65s HLS to fully decoded MP4 with audio')
    finally:
        server.shutdown()
        server.server_close()


if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=ROOT/'build') as tmp:
        check(Path(tmp))
