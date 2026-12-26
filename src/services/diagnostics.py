"""Bounded local diagnostics. Raw errors, URLs, headers and paths never persist."""
from datetime import datetime, timedelta, timezone
from contextlib import closing, contextmanager
from contextvars import ContextVar
import errno
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import threading
import platform
import time
from uuid import uuid4
from urllib.parse import urlsplit


MESSAGES = {
    'quality_mismatch':'Output differs from selected source quality; media preserved.',
    'container_incompatible':'Selected streams cannot be copied into this container; try MKV.',
    'publication_changed':'Saved file changed or destination is occupied; files preserved.',
    'recording_incompatible':'Recording parts have incompatible stream parameters.',
    'recording_ack_required':'Recording continuity is unknown; explicit acknowledgement is required.',
    'recording_part_missing':'A retained recording part is missing or changed.',
    'recording_part_limit':'Save the recording parts before starting another session.',
    'processing_timeout':'Media processing timed out; original parts preserved.',
    'security_review':'File withheld because the local security scan requires attention.',
    'security_unavailable':'Media process protection could not be initialized.',
    'region_restricted': 'The platform restricts this video in the current country or region.',
    'video_unavailable': 'The platform reports that this video is unavailable. Check playback on the original page.',
    'recording_gap':'Live segments are missing; the captured temporary recording is preserved.',
    'partial_source':'Only a truncated recording or preview is accessible; full download stopped.',
    'started': 'Operation started.', 'resolved': 'Media source resolved.',
    'finished': 'Download completed.', 'interaction_required': 'Browser interaction required.',
    'no_player': 'No usable player was detected before the inspection deadline.',
    'network_resolved': 'Media source correlated with a successful browser network response.',
    'source_refresh': 'Refreshing an expired or rejected source once before media download.',
    'source_mismatch': 'Refreshed source failed the video identity or format check.',
    'player_unavailable': 'The embedded player could not load. No working alternative was found.',
    'episode_connection': 'Connection to the new episode address failed.',
    'partial_preserved': 'Partial media was preserved; automatic source replacement was stopped.',
    'verification_required': 'A verification or login screen was detected.',
    'rate_limited': 'Server returned HTTP 429 (too many requests).',
    'access_denied': 'Server denied access (HTTP 401/403).',
    'not_found': 'Remote source not found (HTTP 404).',
    'fragment_failed': 'A video fragment could not be downloaded.',
    'local_file_missing': 'A local or temporary file could not be found.',
    'network_error': 'Connection failed or timed out.', 'unsupported': 'No supported media source was found.',
    'encrypted_unsupported': 'Encrypted stream scheme is unsupported; DRM was not established.',
    'file_access_denied': 'A local file is in use or write permission was denied; downloaded files are preserved.',
    'disk_full': 'The destination disk has no free space.',
    'drm': 'Protected media detected.', 'unexpected': 'Operation failed; see the stage and error code.',
    'invalid_media': 'Embedded media metadata or playable formats could not be validated.',
}
PLAYER_STATUSES=(404,410,500,502,503,504)
MESSAGES.update({f'player_http_{n}':f'Embedded player returned HTTP {n}. No alternative worked.' for n in PLAYER_STATUSES})
MESSAGES.update(browser_start_failed='The application could not start the inspection window.',
                app_error='Internal application error.',offline='The device reports no network connection.',
                server_error='Remote server returned a 5xx response.',gone='Remote source removed (410).')
NAVIGATION_HINTS=('page_redirect','redirect_filter','ad_filter','client_blocked')
MESSAGES.update(page_redirect='The main page redirected to a different host. No video was found.',
                redirect_filter='Blocked page navigation matched the Vidyum redirect rule.',
                ad_filter='Blocked page or player request matched a Vidyum ad rule.',
                client_blocked='The browser blocked the page or player. The responsible filter is unknown.')


class NavigationIssue(ValueError):
    def __init__(self,code):
        if code not in NAVIGATION_HINTS:raise ValueError('Unknown navigation issue')
        self.code=code
        super().__init__(MESSAGES[code])


ORIGINS={
    'page_redirect':'redirect',
    **dict.fromkeys(('redirect_filter','ad_filter','client_blocked'),'filter'),
    **{f'player_http_{n}':'site' for n in PLAYER_STATUSES},
    **dict.fromkeys(('not_found','gone','server_error','access_denied','rate_limited','video_unavailable',
                     'region_restricted','drm','verification_required'),'site'),
    **dict.fromkeys(('network_error','episode_connection','offline'),'network'),
    **dict.fromkeys(('app_error','browser_start_failed'),'app'),
    **dict.fromkeys(('disk_full','file_access_denied','local_file_missing'),'device'),
}
STAGES = ('metadata', 'browser', 'playback', 'download', 'component', 'postprocess', 'disk', 'output')
METHODS = ('desktop', 'adapter', 'extension', 'network', 'dom', 'unknown')
SUCCESS_CODES = {'resolved', 'network_resolved', 'finished', 'checked'}
UNCERTAIN_CODES = {'started', 'unexpected', 'interaction_required', 'verification_required',
                   'source_refresh', 'browser_transport_retry'}
MESSAGES.update(checked='Stage checks passed.', browser_transport_retry='Retrying the media transport.',
                unsafe_link='The network destination was rejected.',
                format_missing='The requested format is no longer available. Inspect the source again.')
_operation = ContextVar('diagnostic_operation', default=None)


class DiagnosticOperation:
    def __init__(self, method):
        self.id = uuid4().hex
        self.started = time.monotonic()
        self.method = method if method in METHODS else 'unknown'
        self.stage = ''


@contextmanager
def diagnostic_operation(method='unknown'):
    existing = _operation.get()
    if existing is not None:
        yield existing
        return
    operation = DiagnosticOperation(method)
    token = _operation.set(operation)
    try:
        yield operation
    finally:
        _operation.reset(token)


def diagnostic_method(info):
    operation = _operation.get()
    if operation is None:
        return
    method = info.get('discovery_method')
    if method in METHODS:
        operation.method = method
    elif info.get('extractor_key') == 'FullHDFilmizlesene':
        operation.method = 'adapter'


def diagnostic_stage(stage, url):
    operation = _operation.get()
    if operation is not None and stage != operation.stage:
        operation.stage = stage
        diagnostics.record(stage, url, 'started')


def current_diagnostic_stage():
    operation = _operation.get()
    return operation.stage if operation else ''


HTTP_CODES={401:'access_denied',403:'access_denied',404:'not_found',410:'gone',429:'rate_limited'}
HTTP_STATUS=re.compile(r'(?:^|\bhttp(?:/\d(?:\.\d)?)?(?: error)?[ :]+|\bstatus(?: code)?[ :=]+)(401|403|404|410|429|5\d\d)\b')


def _classify_error(error):
    explicit=getattr(error,'code',None)
    if isinstance(explicit,str) and explicit in MESSAGES:return explicit
    # Prefer typed evidence. Numbers in URLs and paths are not HTTP responses.
    status=getattr(getattr(error,'response',None),'status_code',None)
    if status is None:status=getattr(error,'status',None)
    if status is None and isinstance(explicit,int):status=explicit
    if isinstance(status,int):
        if status in HTTP_CODES:return HTTP_CODES[status]
        if 500<=status<=599:return 'server_error'
    if getattr(error,'winerror',None)==10050:return 'offline'
    if getattr(error,'errno',None)==errno.ENOSPC or getattr(error,'winerror',None)==112:return 'disk_full'
    if isinstance(error,FileNotFoundError):return 'local_file_missing'
    if isinstance(error,TimeoutError) and str(error).startswith('[processing_timeout]'):return 'processing_timeout'
    if isinstance(error,(TimeoutError,ConnectionError)):return 'network_error'
    if isinstance(error,(ImportError,NameError,AssertionError)):return 'app_error'
    text = re.sub(r'https?://\S+', '', str(error).lower()).strip()
    if text.startswith('[browser_start_failed]'):return 'browser_start_failed'
    if re.search(r'net::err_internet_disconnected\b|winerror 10050\b',text):return 'offline'
    if 'unsafe link or network destination' in text:return 'unsafe_link'
    marker=re.match(r'^\[(encrypted_unsupported|invalid_media|partial_source|recording_gap|security_review|security_unavailable|quality_mismatch|container_incompatible|publication_changed|recording_incompatible|recording_ack_required|recording_part_missing|recording_part_limit|processing_timeout)\]',text)
    if marker:return marker[1]
    if isinstance(error,PermissionError) or re.search(r'winerror (?:5|32|33)\b|permission denied|access is denied|erişim engellendi',text):return 'file_access_denied'
    if re.search(r'no space left|disk full|winerror 112\b',text):return 'disk_full'
    if re.search(r'could not find tag for codec|not (?:currently )?supported in container',text):return 'container_incompatible'
    response=HTTP_STATUS.search(text)
    if response and 'kısmi dosya korundu' not in text:
        return HTTP_CODES.get(int(response[1]),'server_error')
    for pattern, code in [
        (r'legal complaint|not available (?:on this country domain|in your country|in your region)|geo.?restricted', 'region_restricted'),
        (r'video unavailable|video is unavailable|video has been removed|private video', 'video_unavailable'),
        (r'aynı video ve format', 'source_mismatch'),(r'kısmi dosya korundu', 'partial_preserved'),
        (r'drm|widevine|playready', 'drm'),
        (r'doğrulaması|etkileşim bekliyor', 'interaction_required'),
        (r'kaynak doğrulanamadı|formatı doğrulanamadı|tekil medya kaynağı', 'invalid_media'),
        (r'no such file|filenotfounderror|winerror 2\b', 'local_file_missing'),
        (r'requested format (?:is (?:not available|missing)|missing)', 'format_missing'),
        (r'fragment|parça', 'fragment_failed'),
        (r'timeout|timed out|connection|network|name resolution', 'network_error'),
        (r'unsupported|no video|no formats|kaynağı bulunamadı|kaynak bulamadı|oynatıcısı bulunamadı', 'unsupported'),
    ]:
        if re.search(pattern, text): return code
    return 'unexpected'


def error_code(error):
    seen = set()
    while error is not None and id(error) not in seen and len(seen) < 8:
        seen.add(id(error))
        code = _classify_error(error)
        if code != 'unexpected':
            return code
        error = getattr(error, '__cause__', None) or getattr(error, '__context__', None)
    return 'unexpected'


def safe_error_text(code):
    return MESSAGES.get(code, MESSAGES['unexpected'])


def source_identity(url):
    """Keep a host and opaque correlation ID, never URL paths/query/userinfo."""
    try:
        host = urlsplit(url).hostname or ''
        host = host.encode('idna').decode('ascii').lower()
        if not re.fullmatch(r'[a-z0-9.-]{1,253}', host): host = ''
    except (ValueError, UnicodeError, TypeError):
        host = ''
    return host, hashlib.sha256(str(url).encode()).hexdigest()[:16]


class Diagnostics:
    def __init__(self, path=None, limit=300):
        folder = Path(os.environ.get('VIDEO_DOWNLOADER_DATA_DIR') or
                      Path(os.environ.get('APPDATA', str(Path.home()))) / 'YoutubePro')
        self.path = Path(path) if path else folder / 'diagnostics.sqlite3'
        self.limit = limit
        self.lock = threading.RLock()
        self.available = True

    @contextmanager
    def _database(self):
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute('PRAGMA secure_delete=ON')
            db.execute('BEGIN IMMEDIATE')
            db.execute('''CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, first_at TEXT, last_at TEXT,
                stage TEXT, host TEXT, source TEXT, code TEXT, count INTEGER,
                operation TEXT, method TEXT, elapsed_ms INTEGER)''')
            columns = {row[1] for row in db.execute('PRAGMA table_info(events)')}
            if 'operation' not in columns:
                db.execute('ALTER TABLE events ADD COLUMN operation TEXT')
                db.execute('ALTER TABLE events ADD COLUMN method TEXT')
                db.execute('ALTER TABLE events ADD COLUMN elapsed_ms INTEGER')
            db.execute("UPDATE events SET host='' WHERE host<>''")
            expiry = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec='seconds')
            db.execute('DELETE FROM events WHERE last_at < ?', (expiry,))
            yield db

    def record(self, stage, url='', code=None, error=None):
        stage = stage if stage in STAGES else 'download'
        code = error_code(error) if error is not None else code
        code = code if code in MESSAGES else 'unexpected'
        if code in ('disk_full','file_access_denied','local_file_missing'):
            stage = 'disk'
        elif code in ('processing_timeout','browser_start_failed','app_error'):
            stage = 'component'
        elif code.startswith('player_http_') or code == 'player_unavailable':
            stage = 'playback'
        source = source_identity(url)[1]
        operation = _operation.get()
        operation_id = operation.id if operation else None
        method = operation.method if operation else 'unknown'
        elapsed = min(2147483647, int((time.monotonic() - operation.started) * 1000)) if operation else None
        now = datetime.now(timezone.utc).isoformat(timespec='seconds')
        try:
            with self.lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self._database() as db:
                    last = db.execute('SELECT id,stage,source,code,operation,method FROM events ORDER BY id DESC LIMIT 1').fetchone()
                    if last and last[1:] == (stage, source, code, operation_id, method):
                        db.execute('UPDATE events SET last_at=?,elapsed_ms=?,count=count+1 WHERE id=?', (now, elapsed, last[0]))
                    else:
                        db.execute('''INSERT INTO events(first_at,last_at,stage,host,source,code,count,operation,method,elapsed_ms)
                                      VALUES(?,?,?,'',?,?,1,?,?,?)''',
                                   (now, now, stage, source, code, operation_id, method, elapsed))
                    db.execute('DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT ?)', (self.limit,))
                self.available = True
        except (OSError, sqlite3.Error):
            self.available = False  # Diagnostics must never interrupt the download.

    def report(self,url=None):
        events = []
        try:
            with self.lock:
                if self.path.exists():
                    with self._database() as db:
                        db.row_factory = sqlite3.Row
                        fields = 'operation,stage,method,code,count,elapsed_ms'
                        query = (f'SELECT {fields} FROM events ORDER BY id DESC LIMIT ?' if url is None else
                                 f'SELECT {fields} FROM events WHERE source=? ORDER BY id DESC LIMIT ?')
                        params=(source_identity(url)[1],self.limit) if url is not None else (self.limit,)
                        events = [dict(row) for row in db.execute(query,params)]
        except (OSError, sqlite3.Error):
            self.available = False
        # Construct export from explicit fields and fixed messages only.
        lines = ['Vidyum — diagnostic report',
                 'Stage | Method | Result | Elapsed since start | Code and count']
        try:
            from antigravity_config import CURRENT_VERSION
            from services.component_runtime import runtime_version
            engine = runtime_version()
            safe_version = lambda value: value if isinstance(value, str) and re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,4}', value) else 'unknown'
            lines.append(f'App: {safe_version(CURRENT_VERSION)} | Python: {platform.python_version()} | yt-dlp: {safe_version(engine)}')
        except (ImportError, OSError, ValueError):
            pass
        operations = {}
        for event in events:
            operations.setdefault(event['operation'], []).append(event)
        for number, (operation, group) in enumerate(operations.items(), 1):
            lines.append(f'Operation {number}' if operation else 'Earlier or unassociated events')
            seen = set()
            known_method = next((event['method'] for event in group if event['method'] in METHODS and event['method'] != 'unknown'), 'unknown')
            for event in reversed(group):
                stage = event['stage'] if event['stage'] in STAGES else 'download'
                method = event['method'] if event['method'] in METHODS and event['method'] != 'unknown' else known_method
                code = event['code'] if event['code'] in MESSAGES else 'unexpected'
                status = ('passed' if code in SUCCESS_CODES else 'uncertain' if code in UNCERTAIN_CODES else 'failed')
                count = event['count'] if type(event['count']) is int and event['count'] >= 1 else 1
                elapsed = f"{event['elapsed_ms']} ms" if type(event['elapsed_ms']) is int and event['elapsed_ms'] >= 0 else 'unknown'
                lines.append(f'{stage} | {method} | {status} | {elapsed} | {code} x{count} | {MESSAGES[code]}')
                seen.add(stage)
            if operation:
                lines.extend(f'{stage} | {known_method} | not_attempted' for stage in STAGES if stage not in seen)
        return {'text': '\n'.join(lines), 'count': len(events), 'available': self.available}


class DiagnosticLogger:
    def __init__(self, stage, url, progress=None, warning_callback=None):
        self.stage, self.url, self.progress, self.warning_callback = stage, url, progress, warning_callback
    def debug(self, message):
        # yt-dlp reports fragment retry errors through to_screen/logger.debug.
        if isinstance(message,str) and '[download] Got error:' in message:self.warning(message)
    def warning(self, message):
        diagnostics.record(self.stage, self.url, error=message)
        if self.warning_callback:self.warning_callback(message)
        if self.progress and error_code(message)=='rate_limited':self.progress('waiting_server')
    def error(self, message): diagnostics.record(self.stage, self.url, error=message)


diagnostics = Diagnostics()
