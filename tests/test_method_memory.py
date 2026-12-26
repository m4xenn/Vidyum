import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from services.method_memory import preference


class MemoryTests(unittest.TestCase):
    def test_verified_route_skips_one_probe_and_failure_returns_to_native(self):
        from services.site_resolver import extract_media_info
        from services.generic_resolver import generic_resolver
        from services.site_browser import NoPlayerFound
        from yt_dlp.utils import DownloadError
        url = 'https://sample.example/watch'
        result = {'height':2160,'fps':60}
        with patch.object(generic_resolver.browser,'enabled',True), \
                patch.object(generic_resolver,'pending',return_value=False), \
                patch.object(generic_resolver,'extract',return_value=result) as desktop, \
                patch('services.youtube_region.extract_info',side_effect=DownloadError('Unsupported URL')) as native, \
                patch('services.method_memory.preference',return_value=False) as memory:
            self.assertEqual(extract_media_info(None,url),result)
            self.assertEqual((native.call_count,desktop.call_count),(1,1))
            memory.return_value=True
            self.assertEqual(extract_media_info(None,url),result)
            self.assertEqual((native.call_count,desktop.call_count),(1,2))
            desktop.side_effect=NoPlayerFound()
            native.side_effect=None
            native.return_value=result
            self.assertEqual(extract_media_info(None,url),result)
            self.assertEqual((native.call_count,desktop.call_count),(2,3))
            memory.assert_called_with(url,'reset')

    def test_only_verified_results_count_with_opt_in(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, VIDEO_DOWNLOADER_DATA_DIR=folder), \
                patch('services.method_memory.load_settings', return_value={}) as settings:
            url = 'https://private.example/item?secret=PRIVATE'
            self.assertFalse(preference(url, 'verified'))
            self.assertFalse(list(Path(folder).iterdir()))
            settings.return_value = {'method_learning':True}
            self.assertFalse(preference(url, 'verified'))
            self.assertTrue(preference(url, 'verified'))
            self.assertTrue(preference('https://private.example/another'))
            self.assertFalse(preference('https://other.example/another'))
            self.assertNotIn(b'private.example', (Path(folder)/'methods.sqlite3').read_bytes())
            self.assertTrue(preference(action='clear'))
            self.assertFalse(preference(url))
