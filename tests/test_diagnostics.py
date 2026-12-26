import concurrent.futures
from contextlib import closing
import json
import sqlite3
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from services.diagnostics import Diagnostics, diagnostic_operation, error_code
import app


class DiagnosticsTests(unittest.TestCase):
    def test_origin_and_safe_messages(self):
        from services.site_browser import PlayerUnavailable, EpisodeConnectionError
        from services.ui_messages import catalog
        from urllib.error import HTTPError
        cases=[(PlayerUnavailable(),'player_unavailable','unknown'),
               (EpisodeConnectionError(),'episode_connection','network'),
               (TimeoutError(),'network_error','network'),
               (RuntimeError('net::ERR_INTERNET_DISCONNECTED'),'offline','network'),
               (RuntimeError('[browser_start_failed]'),'browser_start_failed','app'),
               (ModuleNotFoundError('SECRET'),'app_error','app'),
               (PermissionError('SECRET'),'file_access_denied','device'),
               (OSError('disk full'),'disk_full','device'),
               (RuntimeError('https://example.com/404?key=SECRET'),'unexpected','unknown'),
               (ValueError('fragment 404 failed'),'fragment_failed','unknown'),
               (RuntimeError('unsupported'),'unsupported','unknown'),
               (RuntimeError('HTTP Error 429'),'rate_limited','site'),
               (RuntimeError('HTTP Error 403'),'access_denied','site'),
               (RuntimeError('HTTP Error 410'),'gone','site'),
               (HTTPError('https://example.com/SECRET',503,'SECRET',{},None),'server_error','site')]
        from services.diagnostics import NavigationIssue,NAVIGATION_HINTS
        cases.extend((NavigationIssue(code),code,'redirect' if code=='page_redirect' else 'filter') for code in NAVIGATION_HINTS)
        cases.extend((PlayerUnavailable(n),f'player_http_{n}','site') for n in (404,410,500,502,503,504))
        for exc,code,origin in cases:
            with self.subTest(code=code),patch.object(app,'extract_media_info',side_effect=exc),patch.object(app,'diagnostics',self.store):
                data=app.app.test_client().post('/get-info',json={'url':'https://example.com/a'}).get_json()
                self.assertEqual((data['error_code'],data['diagnosis']),(code,origin))
                self.assertNotIn('SECRET',json.dumps(data))
                self.assertEqual(data['message_key'],'media_info' if code=='unexpected' else 'error.'+code)
                for messages in catalog().values():
                    self.assertTrue(messages['diagnosis.'+origin])
                    self.assertTrue(messages[data['message_key']])
                    if code.startswith('player_http_'):
                        self.assertIn(code[-3:],messages[data['message_key']])
                        self.assertEqual(error_code(exc),code)

    def test_external_browser_requires_local_action_and_public_link(self):
        c=app.app.test_client()
        origin={'Origin':'http://localhost'}
        url='https://example.com/film'
        with patch('webbrowser.open_new_tab',return_value=True) as launch:
            for headers in ({},{'Origin':'https://example.com'},origin|{'Sec-Fetch-Site':'cross-site'}):
                self.assertEqual(c.post('/source/open',json={'url':url},headers=headers).status_code,403)
            for target in ('file:///C:/bad','javascript:alert(1)','https://127.0.0.1/','https://user:secret@example.com/',None):
                self.assertEqual(c.post('/source/open',json={'url':target},headers=origin).status_code,400)
            launch.assert_not_called()
            with patch('services.security_policy.public_link',return_value=True) as allowed:
                self.assertEqual(c.post('/source/open',json={'url':url},headers=origin).status_code,200)
                allowed.assert_called_once_with(url,resolve=True)
                launch.assert_called_once_with(url)
                launch.return_value=False
                self.assertEqual(c.post('/source/open',json={'url':url},headers=origin).status_code,409)

    def test_dead_player_is_localized(self):
        from services.site_browser import PlayerUnavailable
        from services.ui_messages import catalog
        with patch.object(app,'extract_media_info',side_effect=PlayerUnavailable()),patch.object(app,'diagnostics',self.store):
            data=app.app.test_client().post('/get-info',json={'url':'https://example.com/episode'}).get_json()
        self.assertEqual(data['error_code'],'player_unavailable')
        self.assertEqual(data['message_key'],'error.player_unavailable')
        for messages in catalog().values():
            self.assertTrue(messages[data['message_key']])

    def test_moved_episode_connection_is_localized(self):
        from services.site_browser import EpisodeConnectionError
        from services.ui_messages import catalog
        with patch.object(app,'extract_media_info',side_effect=EpisodeConnectionError()),patch.object(app,'diagnostics',self.store):
            data=app.app.test_client().post('/get-info',json={'url':'https://example.com/episode'}).get_json()
        self.assertEqual(data['error_code'],'episode_connection')
        self.assertEqual(data['message_key'],'error.episode_connection')
        for messages in catalog().values():
            self.assertNotEqual(messages[data['message_key']],messages['error.network_error'])

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.path=Path(self.temp.name)/'diagnostics.sqlite3'
        self.store=Diagnostics(self.path,limit=5)
    def tearDown(self):self.temp.cleanup()

    def test_restart_and_safe_export(self):
        secret='Cookie: session=VERYPRIVATE https://user:password@cdn.example/token/path?sig=VERYPRIVATE C:\\Users\\salih\\private.mp4'
        self.store.record('download','https://user:password@watch.example/private?token=VERYPRIVATE',error='HTTP Error 429 '+secret)
        report=Diagnostics(self.path).report()
        text=report['text']
        for value in ('VERYPRIVATE','password','session=','private.mp4','/private','/token/path','salih'):
            self.assertNotIn(value,text)
            self.assertNotIn(value,self.path.read_bytes().decode('latin1'))
        self.assertIn('rate_limited',text)
        self.assertNotIn('watch.example',text)
        self.assertNotIn(b'watch.example',self.path.read_bytes())
        self.assertEqual(report['count'],1)

    def test_operations_are_distinct_and_use_only_safe_fields(self):
        from urllib.error import HTTPError
        url = 'https://private-host.example/item?token=PRIVATE'
        with diagnostic_operation('extension'):
            self.store.record('metadata', url, 'resolved')
            try:
                try:
                    raise HTTPError(url, 403, 'PRIVATE', {}, None)
                except HTTPError as error:
                    raise RuntimeError('PRIVATE') from error
            except RuntimeError as error:
                self.store.record('download', url, error=error)
        with diagnostic_operation('PRIVATE'):
            self.store.record('metadata', url, 'resolved')
        text = self.store.report(url)['text']
        self.assertIn('Operation 1', text)
        self.assertIn('Operation 2', text)
        self.assertRegex(text, r'download \| extension \| failed \| \d+ ms \| access_denied x1')
        self.assertIn('output | extension | not_attempted', text)
        self.assertNotIn('PRIVATE', text)
        self.assertNotIn(b'PRIVATE', self.path.read_bytes())
        self.assertNotIn(b'private-host.example', self.path.read_bytes())

    def test_legacy_hosts_are_scrubbed_and_stale_events_expire(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE events (id INTEGER PRIMARY KEY, first_at TEXT, last_at TEXT, stage TEXT, host TEXT, source TEXT, code TEXT, count INTEGER)')
            for timestamp in ('2000-01-01', '9999-01-01'):
                db.execute('INSERT INTO events VALUES (NULL,?,?,?,?,?,?,1)',
                           (timestamp, timestamp, 'metadata', 'private-host.example', 'legacy-id', 'not_found'))
        report = self.store.report()
        self.assertEqual(report['count'], 1)
        self.assertIn('not_found', report['text'])
        self.assertNotIn('legacy-id', report['text'])
        self.assertNotIn(b'private-host.example', self.path.read_bytes())

    def test_bound_and_coalesce(self):
        for _ in range(20):self.store.record('download','https://example.com/a',error='429')
        self.assertIn('x20',self.store.report()['text'])
        for i in range(10):self.store.record('metadata',f'https://example.com/{i}','started')
        self.assertEqual(self.store.report()['count'],5)

    def test_concurrent_events(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(lambda _:self.store.record('download','https://example.com','started'),range(25)))
        self.assertIn('x25',self.store.report()['text'])

    def test_disk_failure_is_nonfatal_and_visible(self):
        store=Diagnostics(Path(self.temp.name))
        store.record('metadata',error='429')
        self.assertFalse(store.report()['available'])

    def test_empty_report_does_not_create_database(self):
        self.assertEqual(self.store.report()['count'],0);self.assertFalse(self.path.exists())
    def test_report_filtered_to_one_download_and_progress_same_origin(self):
        self.store.record('download','https://one.example/a','started')
        self.store.record('download','https://two.example/b','started')
        self.assertEqual(self.store.report('https://one.example/a')['count'],1)
        self.assertNotIn('two.example',self.store.report('https://one.example/a')['text'])
        client=app.app.test_client()
        app.source_progress.set('https://one.example/a','validating_source')
        data=client.post('/source-progress',json={'url':'https://one.example/a'}).get_json()
        self.assertEqual(data['phase'],'validating_source')
        self.assertEqual(client.post('/source-progress',json={'url':'x'},headers={'Origin':'https://evil.example'}).status_code,403)

    def test_endpoint_same_origin_and_safe_report(self):
        self.store.record('browser','https://example.com','interaction_required')
        with patch.object(app,'diagnostics',self.store):
            client=app.app.test_client()
            self.assertEqual(client.post('/diagnostics',headers={'Origin':'https://evil.example'}).status_code,403)
            data=client.post('/diagnostics',json={},headers={'Origin':'http://localhost'}).get_json()
            self.assertEqual(data['status'],'success');self.assertIn('interaction_required',data['text'])

    def test_matrix_summary_excludes_raw_secrets(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        from site_matrix import summarize
        data=summarize({'id':'case','url':'https://example.com/private?token=SECRET'},
                       {'status':'failed','error':'403 SECRET','title':'SECRET','contexts':[{'Cookie':'SECRET'}]},2)
        self.assertNotIn('SECRET',json.dumps(data));self.assertEqual(data['error_code'],'access_denied')
        self.assertEqual(data['full_download'],'not_tested')

    def test_known_error_codes(self):
        for message,code in [('HTTP Error 429','rate_limited'),('fragment 15 failed','fragment_failed'),
                             ('No such file or directory','local_file_missing'),('random secret','unexpected')]:
            self.assertEqual(error_code(message),code)
    def test_video_availability_errors(self):
        cases=[('Video unavailable. This content is not available on this country domain due to a legal complaint from the government.', 'region_restricted'),
               ('This video is not available in your country', 'region_restricted'),
               ('Video unavailable', 'video_unavailable')]
        for message,code in cases:
            with self.subTest(code=code), patch.object(app,'extract_media_info',side_effect=RuntimeError(message+' https://example.com/?sig=SECRET')):
                self.assertEqual(error_code(message),code)
                data=app.app.test_client().post('/get-info',json={'url':'https://www.youtube.com/watch?v=_hJNUVZPRuc'}).get_json()
                self.assertEqual(data['error_code'],code)
                self.assertNotIn('SECRET',json.dumps(data))
                self.assertNotIn('Troubleshooting',data['message'])

    def test_metadata_error_does_not_echo_signed_urls(self):
        with patch.object(app,'extract_media_info',side_effect=RuntimeError('403 https://cdn.example/private?sig=SECRET')):
            data=app.app.test_client().post('/get-info',json={'url':'https://example.com/video'}).get_json()
        self.assertEqual(data['status'],'error');self.assertEqual(data['error_code'],'access_denied')
        self.assertNotIn('SECRET',json.dumps(data))


if __name__=='__main__':unittest.main()
