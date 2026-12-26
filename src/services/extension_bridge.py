"""Opt-in native messaging bridge. Ephemeral media data stays in memory."""
import json, secrets, threading, time, os, re, hmac
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from services.media_discovery import public_url

HOST_NAME='com.videodownloaderpro.bridge'

def app_language():
    from state.app_state import state
    from services.language_service import supported_language
    return supported_language(state.get('current_lang')) or 'en'
def endpoint_file():
    return Path(os.environ.get('VIDEO_DOWNLOADER_DATA_DIR') or Path(os.environ.get('APPDATA',str(Path.home())))/'YoutubePro')/'extension-endpoint.json'

class CompanionTimeout(ValueError):
    pass


class ExtensionBridge:
    def __init__(self):
        self.installed=None
        self.commands = {}
        self.pending_command = None
        self.lock=threading.RLock();self.jobs={};self.clients={};self.seen=0;self.server=None;self.secret=secrets.token_urlsafe(32)
    def exchange(self,message):
        with self.lock:
            self.seen=time.monotonic()
            now=time.monotonic()
            identity=message.get('extension_id');version=message.get('version')
            if message.get('type') == 'download_page':
                token, url = message.get('id'), message.get('url')
                self.commands = {key:at for key,at in self.commands.items() if now-at < 300}
                if (self.installed and (identity,version) == self.installed[:2]
                        and isinstance(token,str) and re.fullmatch('[0-9a-f]{32}',token)
                        and isinstance(url,str) and len(url)<=8192 and public_url(url)
                        and token not in self.commands and len(self.commands)<128
                        and not any(now-at < 2 for at in self.commands.values())
                        and (not self.pending_command or now-self.pending_command[0]>20)):
                    self.commands[token] = now
                    self.pending_command = (now,dict(id=token,url=url))
            if (message.get('type')=='poll' and isinstance(identity,str) and re.fullmatch(r'[a-p]{32}',identity)
                    and isinstance(version,str) and re.fullmatch(r'\d{1,4}(?:\.\d{1,4}){2,3}',version)):
                self.clients={k:v for k,v in self.clients.items() if now-v[0]<60}
                key=(identity,version)
                if len(self.clients)<8 or key in self.clients:self.clients[key]=(now,message.get('host_digest'))
            self.jobs={k:v for k,v in self.jobs.items() if now-v['created']<180}
            if message.get('type')=='navigation_hint':
                from services.diagnostics import NAVIGATION_HINTS
                job=self.jobs.get(message.get('id'))
                reason=message.get('reason')
                if (job and not job.get('result') and not job.get('failed')
                        and message.get('page')==job['url'] and reason in NAVIGATION_HINTS):
                    if reason in ('ad_filter','redirect_filter') or job.get('navigation_hint') in (None,'client_blocked'):
                        job['navigation_hint']=reason
            if message.get('type')=='episode_notice':
                from services.generic_resolver import announced_episode
                job=self.jobs.get(message.get('id'))
                title=message.get('title')
                if (job and not job.get('expected_title') and not job.get('result') and not job.get('failed')
                        and message.get('page')==job['url'] and isinstance(title,str)
                        and 5<=len(title)<=500 and title==' '.join(title.split())):
                    target=announced_episode(job['url'],message.get('notice'))
                    if target and public_url(target,resolve=True):
                        job.pop('navigation_hint',None)
                        job.update(original_url=job['url'],url=target,expected_title=title)
            if message.get('type')=='navigation_failed':
                job=self.jobs.get(message.get('id'))
                if job and job['url']==message.get('page') and not job.get('result'):
                    job['failed']=True
                    job['event'].set()
            if message.get('type')=='result':
                job=self.jobs.get(message.get('id'))
                if job and not job.get('result'):
                    source=message.get('source');page=message.get('page')
                    if page!=job['url'] or not public_url(source,resolve=True):raise ValueError('Invalid source')
                    if job.get('expected_title'):
                        from services.generic_resolver import same_episode_document
                        document=message.get('document_url')
                        if (not same_episode_document(page,document) or message.get('document_title')!=job['expected_title']
                                or (document!=page and not public_url(document,resolve=True))
                                or message.get('preview') is not False):
                            raise ValueError('Episode identity mismatch')
                        page=document
                    if message.get('drm'):raise ValueError('Protected source')
                    origin=message.get('playerOrigin')
                    referer=page
                    if origin is not None:
                        if (not isinstance(origin,str) or not re.fullmatch(r'https?://[a-zA-Z0-9.-]+(?::(?:80|443))?',origin)
                                or not public_url(origin,resolve=True)):
                            raise ValueError('Invalid player origin')
                        referer=origin+'/'
                    job['result']={'stream':source,'streams':[source],'title':str(job.get('expected_title') or message.get('title') or 'Video')[:500],
                        'thumbnail':'','embed':page,'headers':{},'source_headers':{source:{'Referer':referer}},
                        'source_types':{source:message['kind']} if message.get('kind') in ('hls','dash') else {},
                        'content_scope':'preview' if message.get('preview') is True else 'unknown','discovery_method':'extension'}
                    job['event'].set()
            update={}
            if self.installed and not self.jobs and message.get('type')=='poll':
                expected,target,digest=self.installed
                if identity==expected and isinstance(version,str) and re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){2,3}',version):
                    older=tuple(map(int,version.split('.'))) < tuple(map(int,target.split('.')))
                    if older or (version==target and message.get('host_digest')!=digest):
                        update['reload_companion']=target+'@'+digest
            return {**update,'language':app_language(),
                    'jobs':[{'id':k,'url':v['url'],**({'expected_title':v['expected_title']} if v.get('expected_title') else {}),'focus_seq':v.get('focus_seq',0)} for k,v in self.jobs.items() if not v.get('result') and not v.get('failed')]}
    def take_command(self):
        with self.lock:
            pending, self.pending_command = self.pending_command, None
            if pending and time.monotonic()-pending[0] <= 20:
                return pending[1]

    def request_focus(self,url):
        with self.lock:
            job=next((j for j in self.jobs.values() if j.get('original_url',j['url'])==url and not j.get('result')),None)
            if job is None:raise ValueError('No pending browser inspection for this link.')
            job['focus_seq']=job.get('focus_seq',0)+1

    def live_clients(self):
        with self.lock:
            if self.server is None:return {}
            now=time.monotonic()
            return {key:digest for key,(seen,digest) in self.clients.items() if now-seen<=8}
    def client_connected(self,identity,version):
        return (identity,version) in self.live_clients()
    def available(self):
        return self.server is not None and time.monotonic()-self.seen<=8
    def resolve(self,url,timeout=120,*,automatic=False,expected_title=None,original_url=None):
        from services.source_operation import current_operation,report_stage
        if not self.available() or not public_url(url,resolve=True):return None
        with self.lock:
            identity=next((key for key,value in self.jobs.items() if value['url']==url and value.get('expected_title')==expected_title and value.get('original_url',url)==(original_url or url)),None)
            if identity is None:
                if len(self.jobs)>=2:raise ValueError('Tarayıcı eklentisi meşgul. Mevcut incelemenin bitmesini bekleyin.')
                identity=secrets.token_urlsafe(24)
                self.jobs[identity]={'url':url,'original_url':original_url or url,'expected_title':expected_title,'created':time.monotonic(),'event':threading.Event(),'waiters':0}
            job=self.jobs[identity];job['waiters']=job.get('waiters',0)+1;event=job['event']
        try:
            report_stage('browser_extension')
            deadline=min(time.monotonic()+(min(30,timeout) if automatic else timeout),job['created']+180)
            while time.monotonic()<deadline:
                # A user who explicitly focuses an automatic fallback needs
                # the ordinary interaction window, bounded by the job TTL.
                if automatic and job.get('focus_seq'):
                    deadline=job['created']+min(timeout,180)
                op=current_operation()
                if op and op.cancelled():raise ValueError('DOWNLOAD_PAUSED')
                if event.wait(.2):
                    if job.get('failed'):
                        if job.get('expected_title') and job.get('original_url')!=job['url']:
                            from services.site_browser import EpisodeConnectionError
                            raise EpisodeConnectionError()
                        raise ValueError('Network connection failed in companion browser.')
                    return dict(job['result'])
            # Observations are advisory. Let a later result, cancellation or
            # explicit navigation failure win before reporting a timeout.
            if job.get('navigation_hint'):
                from services.diagnostics import NavigationIssue
                raise NavigationIssue(job['navigation_hint'])
            raise CompanionTimeout('Tarayıcı eklentisi kaynak bulamadı. Açılan sekmede videoyu oynatıp tekrar deneyin.')
        finally:
            with self.lock:
                job['waiters']-=1
                if not job['waiters'] and self.jobs.get(identity) is job:self.jobs.pop(identity,None)
    def start(self):
        bridge=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                # Authenticate before reading an attacker-controlled request body.
                authorization=self.headers.get('Authorization','')
                if (self.path!='/exchange' or not hmac.compare_digest(authorization.encode('utf-8'),('Bearer '+bridge.secret).encode('ascii'))
                        or 'Origin' in self.headers or self.headers.get('Sec-Fetch-Site') is not None
                        or self.headers.get('Transfer-Encoding') is not None):
                    self.close_connection=True;self.send_error(403);return
                try:
                    n=int(self.headers.get('Content-Length','0'))
                    if not 0<n<=65536:raise ValueError()
                    self.connection.settimeout(3)
                    body=self.rfile.read(n)
                    if len(body)!=n:raise ValueError()
                except (ValueError,OSError):
                    self.send_error(400);return
                try:
                    result=bridge.exchange(json.loads(body))
                    data=json.dumps(result).encode();self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
                except Exception:self.send_error(400)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        try:
            path=endpoint_file();path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps({'port':self.server.server_port,'token':self.secret}),encoding='utf-8')
        except OSError:
            self.server.server_close();self.server=None
            raise
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
    def close(self):
        if self.server:self.server.shutdown();self.server.server_close();self.server=None
        with self.lock:
            self.clients.clear()
            self.seen=0
        try:
            p=endpoint_file()
            if json.loads(p.read_text()).get('token')==self.secret:p.unlink()
        except (OSError,ValueError):pass
extension_bridge=ExtensionBridge()
