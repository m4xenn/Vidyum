"""Check the installed update dialog in Chromium with in-process fixtures."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / 'src'))
    with tempfile.TemporaryDirectory(prefix='vidyum-update-dialog-') as profile:
        os.environ['VIDEO_DOWNLOADER_DATA_DIR'] = profile
        import app
        from utils import file_helpers

        settings = {'language': 'tr', 'welcome_seen': True}
        notes = {'version': app.CURRENT_VERSION, 'release_notes': 'Örnek güncelleme notu'}
        available = False
        update_calls = []
        client = app.app.test_client()

        def serve(route):
            nonlocal notes
            request = route.request
            url = urlsplit(request.url)
            if url.hostname != 'workspace.test':
                route.abort()
                return
            if url.path == '/check-components':
                route.fulfill(json={'ready': True})
                return
            if url.path == '/check-app-update':
                route.fulfill(json={'status': 'available' if available else 'up_to_date',
                                    'update_available': available, 'current_version': app.CURRENT_VERSION,
                                    'latest_version': 'v99.0.0', 'release_notes': 'Yeni sürüm'})
                return
            if url.path.startswith('/app-update/'):
                update_calls.append(url.path)
                if url.path == '/app-update/acknowledge':
                    notes = None
                route.fulfill(json={'status': 'idle'})
                return
            with patch.object(app, 'ensure_download_state'), patch.object(app.app_updater, 'installed_notes', return_value=notes):
                response = client.open(url.path + ('?' + url.query if url.query else ''), method=request.method,
                                       data=request.post_data, content_type=request.headers.get('content-type'))
            route.fulfill(status=response.status_code, body=response.data, content_type=response.content_type)

        (Path(profile) / 'settings.json').write_text('{"language":"tr","welcome_seen":true}', encoding='utf-8')
        with patch.object(app, 'load_settings', return_value=settings), \
                patch.object(file_helpers, 'SETTINGS_FILE', str(Path(profile) / 'settings.json')), \
                patch.object(file_helpers, 'LEGACY_SETTINGS_FILE', str(Path(profile) / 'legacy.json')), \
                sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.route('**/*', serve)
            page.goto('http://workspace.test/', wait_until='domcontentloaded')
            dialog = page.get_by_role('dialog', name='Vidyum güncellendi')
            expect(dialog).to_be_visible()
            expect(dialog.get_by_role('button')).to_have_count(1)
            expect(page.locator('#appUpdateAction')).to_be_hidden()
            expect(page.locator('#appUpdateStatus')).to_be_hidden()
            page.evaluate('updateTexts()')
            page.evaluate('Promise.all([downloadAppUpdate(), installAppUpdate(), refreshAppUpdate()])')
            assert update_calls == []
            dialog.get_by_role('button', name='Devam et').click()
            expect(dialog).to_be_hidden()
            assert update_calls == ['/app-update/acknowledge']
            page.reload(wait_until='domcontentloaded')
            expect(page.locator('#appUpdateModal')).to_be_hidden()
            available = True
            page.evaluate('checkAppUpdate(true)')
            expect(page.locator('#appUpdateAction')).to_be_visible()
            expect(page.locator('#appUpdateDismiss')).to_be_visible()
            expect(page.locator('#appUpdateContinue')).to_be_hidden()
            browser.close()
        print('Chromium verified the installed notes and the separate new update offer.')


if __name__ == '__main__':
    main()
