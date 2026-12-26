from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from services.extension_bridge import ExtensionBridge
from services.download_store import DownloadStore


class QuickCommandTests(unittest.TestCase):
    def test_profile_snapshot_and_missing_language(self):
        import app
        from services.media_catalog import MediaCatalog
        catalog = MediaCatalog()
        client = app.app.test_client()
        url = 'https://example.com/test'
        settings = {'concurrency_mode':'auto'}
        with tempfile.TemporaryDirectory() as folder, patch.dict(app.state, current_download_path=folder), \
                patch.object(app,'load_settings',return_value=settings),patch.object(app,'save_settings_to_file'), \
                patch.object(app,'ensure_download_state'),patch.object(app,'media_catalog',catalog), \
                patch.object(app,'prepare_download',return_value=({'status':'success'},202)) as submit:
            data = dict(name='Film',format='video',quality='max',audio_language='tr')
            self.assertEqual(client.post('/profiles/save',json=data).status_code,200)
            payload = dict(profile_name='Film',urls=[url])
            self.assertEqual(client.post('/download',json=payload).status_code,400)
            submit.assert_not_called()
            catalog.remember(url,dict(formats=[dict(acodec='aac',language='tr')]))
            self.assertEqual(client.post('/download',json=payload).status_code,202)
            specs,options,_ = submit.call_args.args
            settings['profiles'][0]['quality']='720p'
            self.assertEqual(options['quality'],'max')
            self.assertEqual(specs[0]['path'],folder)

    def test_only_current_bridge_and_once(self):
        bridge = ExtensionBridge()
        message = dict(type='download_page', id='1'*32, url='https://example.com/film',
                       extension_id='a'*32, version='0.4.15')
        bridge.exchange(message)
        self.assertIsNone(bridge.take_command())
        bridge.installed = ('a'*32, '0.4.15', 'hash')
        bridge.exchange(dict(message, version='0.4.14'))
        self.assertIsNone(bridge.take_command())
        bridge.exchange(message)
        self.assertEqual(bridge.take_command()['id'], message['id'])
        bridge.exchange(message)
        self.assertIsNone(bridge.take_command())

    def test_command_survives_queue_cleanup_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'fixture.sqlite3'
            store = DownloadStore(path)
            store.commit_queue([{'options':{'command_id':'2'*32}}])
            store.commit_queue([])
            self.assertTrue(DownloadStore(path).accepted_command('2'*32))
