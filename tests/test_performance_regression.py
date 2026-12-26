"""Performance paths must retain exact selection semantics and script order."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT))
from services.download_store import DownloadStore
from vdp_build_runtime import package_ui


class PerformanceRegressionTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)

    def test_batch_lookup_preserves_aliases_tracks_and_missing_files(self):
        store=DownloadStore(self.root/'test.sqlite3')
        media=self.root/'sample.mp4'
        media.write_bytes(b'fixture')
        opts=dict(format='video',quality='4k',embed_subs=False)
        original=dict(opts,id='1',media_key='id:199',url='https://example.com/old',title='Örnek',thumbnail='',
                      path=str(media),size=7,completed_at='2026-12-01')
        store.commit_queue([],[
            original,dict(original,id='2',completed_at='2026-12-02',track_options=json.dumps(dict(audio_language='tr'))),
            dict(original,id='3',completed_at='2026-12-03',path=str(self.root/'missing.mp4'))])
        pairs=[('id:'+str(i),'https://example.com/'+str(i)) for i in range(500)]
        pairs[201]=('other',original['url'])
        pairs[499]=(original['media_key'],pairs[499][1])
        with patch.object(store,'connection',wraps=store.connection) as opened:
            result=store.match_many(pairs,opts)
            self.assertEqual(opened.call_count,1)
        self.assertEqual(set(result),{pairs[i][1] for i in [199,201,499]})
        self.assertEqual({x['id'] for x in result.values()},{'1'})
        self.assertEqual(store.match_many(pairs)[original['url']]['id'],'2')
        self.assertEqual(store.match_many(pairs,dict(opts,audio_language='tr'))[original['url']]['id'],'2')
        for change in [dict(quality='max'),dict(video_container='mkv'),dict(embed_subs=True),dict(live_record_minutes=1)]:
            self.assertFalse(store.match_many(pairs,dict(opts,**change)))

    def test_page_rank_and_count(self):
        store=DownloadStore(self.root/'test.sqlite3')
        base=dict(format='audio',quality='mp3',embed_subs=False,media_key='x',url='https://example.com/x',
                  thumbnail='',path=str(self.root/'missing'),size=1,completed_at='2026-12-01')
        store.commit_queue([], [dict(base,id=str(i),title='İstanbul Gülüm') for i in range(110)]+[
            dict(base,id='top',title='Gülüm'),dict(base,id='last',title='Gülümn')])
        page=store.history('gulum')
        self.assertEqual(page['total'],112)
        self.assertEqual(page['items'][0]['id'],'top')
        self.assertEqual(len(store.history('gulum',100)['items']),12)
        self.assertEqual(store.history('gulum',111)['items'][0]['id'],'last')

    def test_packaged_script_order(self):
        files=package_ui(ROOT,self.root)
        html=(self.root/'index.html').read_text(encoding='utf8')
        self.assertEqual(len(files),3)
        self.assertLess(html.index('messages.js'),html.index('workspace-bundle.js'))
        self.assertLess(html.index('workspace-bundle.js'),html.index('library-tools.js'))
        self.assertIn('workspace-bundle.css',html)
        body=(self.root/'workspace-bundle.js').read_text(encoding='utf8')
        source=(ROOT/'src/templates/index.html').read_text(encoding='utf8')
        import re
        names=re.findall(r"filename='([a-z-]+\.js)'",source)
        pos=0
        for name in names[names.index('recovery.js'):names.index('library-locales.js')+1]:
            code=(ROOT/'src/static'/name).read_text(encoding='utf8')
            pos=body.index(code,pos)+len(code)

    def test_desktop_serves_only_after_restore_and_closes_once(self):
        import main, threading
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        view=MagicMock()
        view.settings={}
        window=view.create_window.return_value
        waiting=threading.Event()
        showing=threading.Event()
        def wait_for_window(timeout):
            waiting.set()
            self.assertTrue(showing.wait(timeout))
        window.events.before_show.wait.side_effect=wait_for_window
        gate=threading.Event()
        entered=threading.Event()
        desktop=SimpleNamespace(app=MagicMock(return_value=['ok']),shutdown=MagicMock())
        def prepare(window):
            entered.set()
            self.assertTrue(gate.wait(5))
            return desktop
        def start(**kwargs):
            self.assertTrue(waiting.wait(3))
            self.assertFalse(entered.is_set())
            showing.set()
            self.assertTrue(entered.wait(3))
            dispatch=view.create_window.call_args.args[1]
            result=[]
            request=threading.Thread(target=lambda:result.extend(dispatch({},None)))
            request.start()
            try:
                self.assertTrue(request.is_alive())
                desktop.app.assert_not_called()
            finally:
                gate.set()
                request.join(5)
            self.assertEqual(result,['ok'])
        view.start.side_effect=start
        with patch.dict(sys.modules,{'webview':view}),patch.object(main,'_prepare_desktop',side_effect=prepare):
            main._start_window()
        desktop.shutdown.manager.close.assert_called_once()
        desktop.shutdown.cleanup.assert_called_once()

