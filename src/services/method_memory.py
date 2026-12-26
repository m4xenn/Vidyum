"""Local, opt-in preference for previously verified embedded desktop sources."""
from contextlib import closing
import hashlib
import sqlite3
import time
from urllib.parse import urlsplit

from antigravity_config import CURRENT_VERSION
from services.download_store import DownloadStore
from utils.file_helpers import load_settings


def preference(url='', action='read'):
    try:
        if action != 'clear' and load_settings().get('method_learning') is not True:
            return False
        path = DownloadStore().path.with_name('methods.sqlite3')
        if not path.exists() and action != 'verified':
            return action == 'clear'
        path.parent.mkdir(parents=True, exist_ok=True)
        host = (urlsplit(url).hostname or '').lower()
        key = hashlib.sha256(host.encode()).hexdigest()
        now = int(time.time())
        with closing(sqlite3.connect(path, timeout=.3)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS methods(site TEXT PRIMARY KEY, hits INTEGER, updated INTEGER, version TEXT)')
            db.execute('DELETE FROM methods WHERE updated < ? OR version <> ?', (now-14*86400, CURRENT_VERSION))
            if action == 'clear':
                db.execute('DELETE FROM methods')
                return True
            if not host:
                return False
            if action == 'verified':
                db.execute('''INSERT INTO methods VALUES (?,1,?,?) ON CONFLICT(site)
                              DO UPDATE SET hits=min(8,hits+1), updated=excluded.updated''', (key,now,CURRENT_VERSION))
                db.execute('DELETE FROM methods WHERE site NOT IN (SELECT site FROM methods ORDER BY updated DESC LIMIT 128)')
            if action == 'reset':
                db.execute('DELETE FROM methods WHERE site=?', (key,))
            return bool(db.execute('SELECT 1 FROM methods WHERE site=? AND hits>=2', (key,)).fetchone())
    except (OSError, sqlite3.Error, ValueError):
        return False
