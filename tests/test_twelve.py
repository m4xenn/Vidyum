import sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from core.queue_manager import DownloadManager, Job
from services.download_store import DownloadStore


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = DownloadStore(self.root/'test.db')
        self.manager = DownloadManager(store=self.store)
        self.addCleanup(self.manager.close)
        self.manager._start_scheduler = lambda: None

    def job(self, i):
        return Job(f'https://youtu.be/{i:011}', {'format':'audio','quality':'mp3'}, str(self.root), '')

    def test_batch_retry(self):
        m = self.manager
        for count in [1,9,25,50]:
            m.jobs = [self.job(i) for i in range(count)]
            for i, job in enumerate(m.jobs):
                if i%3:
                    job.status = 'finished'
                    continue
                m._failed(job,'HTTP Error 403: Forbidden',0)
                self.assertEqual(job.status,'retry_wait')
                m._failed(job,'HTTP Error 403: Forbidden',6)
                self.assertEqual(job.status,'error')
            ids = {j.id for j in m.jobs}
            self.assertEqual(m.retry_failed(ids),(count+2)//3)
            self.assertEqual(m.retry_failed(ids),0)
            self.assertEqual(sum(j.status=='finished' for j in m.jobs),count-(count+2)//3)
            self.assertTrue(all(j.options['quality']=='mp3' for j in m.jobs))

    def test_no_automatic_retry(self):
        for message, done in [('HTTP Error 401: Unauthorized',0),('HTTP Error 403: Forbidden',1),('HTTP Error 403: private video',0)]:
            job = self.job(0)
            job.downloaded_bytes = done
            self.manager._failed(job,message,0)
            self.assertEqual(job.status,'error')
        job.security_status='blocked'
        self.assertFalse(self.manager.can_retry(job))

    def test_names(self):
        from core.output_paths import output_name
        self.assertEqual(output_name('CON.mp3'),'_CON')
        self.assertEqual(output_name('A:B / Ç.mp4'),'A_B _ Ç')
        self.assertLessEqual(len(output_name('ü'*100)),72)
        with self.assertRaises(ValueError):output_name('..')
        job=self.job(1)
        self.manager.submit_specs([dict(url=job.url,path=job.path,custom_name='01 - Çiçek')],job.options)
        self.assertEqual(self.store.load_queue()[0]['custom_name'],'01 - Çiçek')

    def test_folder(self):
        from utils.download_settings import normalize_settings
        self.assertEqual(normalize_settings(dict(remember_folder=False,recent_folders=['X']))['recent_folders'],[])
        self.assertEqual(len(normalize_settings(dict(recent_folders=list('ABCDEFG')))['recent_folders']),5)

    def test_youtube(self):
        from services import safe_thumbnails as covers
        for url in ['https://youtu.be/01234567890','https://music.youtube.com/watch?v=01234567890','https://youtube.com/shorts/01234567890']:
            item=dict(url=url,thumbnail='')
            covers.sanitize(item)
            first=item['thumbnail']
            covers._urls.clear()
            covers.sanitize(item)
            self.assertEqual(item['thumbnail'],first)
            with patch.object(covers,'_fetch',side_effect=[None,b'ok']) as fetch:
                covers._cache.clear()
                self.assertEqual(covers.render(first.split('/')[-1][:-4]),b'ok')
                self.assertIn('mqdefault',fetch.call_args.args[0])


    def test_history_only_and_search(self):
        from services.download_store import completion_record
        import time
        path=self.root/'video.mp4'
        path.write_bytes(b'unchanged'*1000)
        job=self.job(5)
        job.output_path=str(path)
        base=completion_record(job)
        titles=['Mobb Deep - Shook Ones','Bu Şehir Girdap Gülüm','Nas - N.Y. State of Mind']
        rows=[dict(base,id=str(i),title=title) for i,title in enumerate(titles)]
        rows.extend(dict(base,id='other'+str(i),title='Test recording '+str(i)) for i in range(5000))
        self.store.commit_queue([],rows)
        start=time.monotonic()
        for q,index in [('mob dep',0),('shok ones',0),('bu sehir',1),('gulumm',1),('state nas',2),('ny state',2)]:
            self.assertEqual(self.store.history(q)['items'][0]['title'],titles[index])
        print('6 searches / 5003 rows',time.monotonic()-start)
        self.assertEqual(self.store.history(kind='video')['total'],0)
        self.assertEqual(self.store.history(kind='audio',days=1)['total'],5003)
        removed=self.store.remove_history({'0','1'})
        self.assertEqual(self.store.history()['total'],5001)
        self.assertEqual(self.store.undo_history(removed['token']),2)
        self.assertEqual(self.store.remove_history(until=base['completed_at'])['count'],5003)
        self.assertEqual(self.store.history()['total'],0)
        self.assertEqual(path.read_bytes(),b'unchanged'*1000)


    def test_protected_clear_and_reorder(self):
        m=self.manager
        m.jobs=[self.job(i) for i in range(7)]
        first,second,partial,active,failed,done,restored=m.jobs
        partial.status='paused'
        partial.downloaded_bytes=12
        active.status='downloading'
        failed.status='error'
        done.status='finished'
        restored.status='paused'
        restored.restored=True
        m.reorder(second.id,'move',first.id)
        self.assertIs(m.jobs[0],second)
        self.store.save_drafts([{'url':'a'},{'url':'b'}])
        ids={j.id for j in m.jobs}
        self.assertEqual(m.clear_selected(ids,{'a'}),4)
        self.assertEqual(m.jobs,[partial,active,restored])
        self.assertEqual(self.store.load_drafts(),[{'url':'b'}])

    def test_real_mp3_batch(self):
        import functools, http.server, os, subprocess, threading, json
        from collections import Counter
        binary=Path(os.environ['APPDATA'])/'YoutubePro/bin'
        if not (binary/'ffmpeg.exe').exists():self.skipTest('FFmpeg required')
        source=self.root/'source'
        source.mkdir()
        subprocess.run([binary/'ffmpeg.exe','-loglevel','error','-f','lavfi','-i','sine=frequency=440:duration=3','-c:a','aac',source/'test.m4a'],check=True)
        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self,*args):pass
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(source)))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        calls=Counter()
        def resolve(ydl,url,fresh):
            self.assertTrue(fresh)
            calls[url]+=1
            if url.endswith(('0','4','8')) and calls[url]==1:raise ValueError('HTTP Error 403: Forbidden')
            info=ydl.extract_info(f'http://127.0.0.1:{server.server_port}/test.m4a',download=False)
            return info
        manager=DownloadManager(store=self.store)
        self.addCleanup(manager.close)
        specs=[dict(url=self.job(i).url,path=str(self.root),custom_name=f'{i:02} - Örnek') for i in range(9)]
        existing=self.root/'00 - Örnek.mp3'
        existing.write_bytes(b'untouched')
        with patch('services.site_resolver.extract_media_info',side_effect=resolve),patch('services.secure_transport.attach_network_guard'),patch('core.queue_manager.show_notification'):
            manager.submit_specs(specs,self.job(0).options,str(binary))
            manager.wait(130)
        self.assertEqual(existing.read_bytes(),b'untouched')
        self.assertEqual([j.status for j in manager.jobs],['finished']*9,[(j.error_code,j.phase) for j in manager.jobs])
        self.assertEqual(sum(calls.values()),12)
        for i,job in enumerate(manager.jobs):
            self.assertTrue(Path(job.output_path).stem.startswith(specs[i]['custom_name']))
            info=json.loads(subprocess.check_output([binary/'ffprobe.exe','-v','error','-show_streams','-of','json',job.output_path]))
            stream=info['streams'][0]
            self.assertEqual(stream['codec_name'],'mp3')
            from core.format_resolver import AUDIO_PREFERRED_QUALITY
            self.assertEqual(int(stream['bit_rate']),int(AUDIO_PREFERRED_QUALITY)*1000)
            self.assertGreater(float(stream['duration']),2.9)
        self.assertEqual(self.store.history()['total'],9)
        print('9 MP3 outputs, 3 transient denials, 12 attempts, original preserved')


    def test_folder_restart_and_missing(self):
        import app
        from utils import file_helpers
        folder=self.root/'chosen'
        folder.mkdir()
        with patch.object(file_helpers,'SETTINGS_FILE',str(self.root/'settings.json')),patch.object(file_helpers,'LEGACY_SETTINGS_FILE',str(self.root/'legacy.json')),patch.dict(app.state,current_download_path=''),patch.object(app,'ensure_download_state'),patch.object(app,'open_folder_dialog',return_value=str(folder)),patch.object(app.app_updater,'installed_notes',return_value=None):
            client=app.app.test_client()
            self.assertEqual(client.post('/select-folder').json['path'],str(folder))
            app.state['current_download_path']=''
            self.assertEqual(client.get('/').status_code,200)
            self.assertEqual(app.state['current_download_path'],str(folder))
            folder.rmdir()
            app.state['current_download_path']=''
            client.get('/')
            self.assertFalse(app.state['current_download_path'])
            self.assertEqual(client.post('/recent-folder',json={'path':str(folder)}).status_code,409)
            with patch.object(app.download_manager,'configure'):
                self.assertEqual(client.post('/save-settings',json={'remember_folder':False}).status_code,200)
            self.assertEqual(file_helpers.load_settings()['recent_folders'],[])

