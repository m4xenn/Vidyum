"""On-demand, bounded pywebview page inspection. No credentials or JS API exposed."""
import threading
import time
import uuid
from urllib.parse import urlsplit

SNAPSHOT = """(() => ({
 title: document.querySelector('h1')?.textContent || document.title,
 thumbnail: document.querySelector('meta[property="og:image"]')?.content || '',
 embeds: Array.from(document.querySelectorAll('iframe')).map(e => e.getAttribute('data-src') || e.getAttribute('src')).filter(Boolean)
}))()"""


PLAYER_SNAPSHOT = r"""(() => {
 const sources=[]; let drm=false;
 try {
   if(typeof jwplayer === 'function') {
     const item=jwplayer().getPlaylist()?.[0];
     if(item) {
       drm=Boolean(item.drm);
       if(item.file) sources.push(item.file);
       for(const source of (item.sources || []).slice(0,12)) {
         if(source.drm) drm=true;
         if(source.file) sources.push(source.file);
       }
     }
   }
 } catch(_) {}
 for(const element of document.querySelectorAll('video,video source')) {
   const value=element.currentSrc || element.src;
   if(value && /^https:\/\//i.test(value)) sources.push(value);
 }
 return {sources:[...new Set(sources)].slice(0,12),drm,user_agent:navigator.userAgent};
})()"""


def changed_page_host(start,final):
    if not final:return False
    try:
        before,after=urlsplit(start),urlsplit(final)
        if after.scheme not in ('http','https') or not before.hostname or not after.hostname:return False
        pair=(before.hostname.removeprefix('www.'),after.hostname.removeprefix('www.'))
        return pair[0]!=pair[1] and pair not in (('hdfilmcehennemi.nl','hdfilmcehennemi.is'),
                                              ('hdfilmizle.vip','hdfilmizle.live'))
    except (TypeError,ValueError):return False


class NoPlayerFound(ValueError):
    """A completed page inspection found no player or verification prompt."""


class PageLoadError(ValueError):
    """Browser navigation failed before any player or challenge was observed."""


class EpisodeConnectionError(PageLoadError):
    code='episode_connection'

    def __init__(self):
        super().__init__('Connection to the new episode address failed.')


class PlayerUnavailable(ValueError):
    code='player_unavailable'

    def __init__(self,status=None):
        if status in (404,410,500,502,503,504):
            self.code=f'player_http_{int(status)}'
        super().__init__('The embedded player could not load. No working alternative was found.')


class BrowserRequired(ValueError):
    def __init__(self, token, *, player_moved=False, verification=False):
        super().__init__('Sayfa kullanıcı doğrulaması veya etkileşim bekliyor. Tarayıcıda devam edip tekrar kontrol edin.')
        self.token = token
        self.player_moved = player_moved
        self.verification = verification
        self.notice=None
        self.page_title=None


class SiteBrowser:
    def __init__(self):
        self.lock = threading.RLock()
        self.session = None
        self.enabled = False
        self.handoffs={}

    @staticmethod
    def _try_alternative(session, result):
        from services.player_controls import alternative_script
        frames=result.get('broken_frames') or []
        if result.get('player_moved'):frames=frames+(result.get('moved_frames') or [])
        tried=session.setdefault('tried_sources',[])
        if (len(frames)!=1 or len(tried)>=3 or session.get('shown') or session.get('closed')
                or result.get('url')!=session['url']
                or any(result.get(k) for k in ('ad_pending','verification','drm','media','players'))):
            return False
        # One initial server and at most two alternatives per inspection.
        attempts=session.get('source_switches',0)
        if attempts>=2:return False
        session['source_switches']=attempts+1
        try:
            switched=session['window'].evaluate_js(alternative_script(session['url'],frames[0],tried))
        except Exception:
            return False
        if not isinstance(switched,list) or len(switched)!=2 or not all(isinstance(v,str) and 0<len(v)<=64 for v in switched):
            return False
        if switched[0]==switched[1] or switched[1] in tried:return False
        tried[:]=list(dict.fromkeys(tried+switched))
        for key in ('evaluation_result','selected_signature','activation_attempts','awaiting_frame_request','manifest_relations'):
            session.pop(key,None)
        return True

    def finish_source(self,session):
        from services.source_operation import current_operation,report_stage
        report_stage('validating_source')
        operation=current_operation()
        if not operation or not operation.retain:
            self.close(session['token']);return
        # Keep the session, not a second competing video download in the browser.
        from services.player_activation import PAUSE_PLAYBACK
        try:
            session['window'].evaluate_js(PAUSE_PLAYBACK)
            if session.get('frame_probe'):session['frame_probe'].read(PAUSE_PLAYBACK)
        except Exception:pass
        with self.lock:
            if self.session is session:self.session=None
            self.handoffs[session['token']]=session
            session['operation']=operation
            operation.transferred=operation.retain=='preview'
            if session.get('timer'):session['timer'].cancel()
            timer=threading.Timer(45,operation.release)
            timer.daemon=True;session['timer']=timer
        with operation.lock:operation.releases.append(lambda:self.release_handoff(session['token']))
        timer.start()
        return session['token']

    def hls_snapshot(self,token,root):
        from services.source_operation import current_operation
        with self.lock:
            session=self.handoffs.get(token)
            if not session or session['closed'] or session['operation'] is not current_operation():return {}
            probe=session.get('frame_probe')
            return probe.hls_snapshot(root) if probe else {}

    def adopt_handoff(self,token):
        from services.source_operation import current_operation
        operation=current_operation()
        if not operation or not operation.retain or not token:return
        with self.lock:
            session=self.handoffs.get(token)
            if not session or session['closed']:return
            previous=session.get('operation')
            if previous is operation:return True
            session['operation']=operation
            if session.get('timer'):session['timer'].cancel()
            timer=threading.Timer(45,operation.release);timer.daemon=True;session['timer']=timer
        with operation.lock:operation.releases.append(previous.release)
        operation.transferred=operation.retain=='preview'
        timer.start()
        return True

    def release_handoff(self,token):
        with self.lock:session=self.handoffs.pop(token,None)
        if not session:return
        if session.get('operation'):session['operation'].release()
        session['closed']=True
        if session.get('timer'):session['timer'].cancel()
        if session.get('frame_probe'):session['frame_probe'].close()
        try:session['window'].destroy()
        except Exception:pass

    def close_all(self):
        self.close()
        with self.lock:tokens=list(self.handoffs)
        for token in tokens:self.release_handoff(token)

    def _create_window(self,session,visible=False):
        import webview
        url=session['url']
        discovery=session.get('discovery',False)
        player_url=session['target'] if discovery or session['target']!=url else None
        window = webview.create_window('Vidyum · '+(urlsplit(player_url or url).hostname or ''), html='<html><body></body></html>',
            hidden=not visible, focus=visible, width=1000, height=760, js_api=None)
        session['window'] = window
        window.events.loaded += lambda: session['loaded'].set() if session.get('window') is window else None
        window.events.closed += lambda: self._closed(session) if session.get('window') is window else None
        # Attach capture/popup policy before navigating any remote helper page.
        from services.webview_frames import NativeFrames
        if window.events.loaded.wait(8):
            probe=NativeFrames(window)
            if probe.attach():session['frame_probe']=probe
        if not session.get('frame_probe'):
            # A remote page must never load if its native safety hooks failed.
            window.destroy()
            raise ValueError('Source browser security initialization failed.')
        if player_url or discovery:
            from webview.event import Event
            # Apply navigation headers synchronously before WebView2 sends them.
            window.events.request_sent = Event(window, should_lock=True)
            def on_request(request):
                if session.get('window') is not window or session['closed']:return
                if player_url and player_url != url and request.url.split('#')[0] == player_url.split('#')[0]:
                    request.headers['Referer'] = url
                if discovery:
                    # Credentials stay in memory and only follow their exact media URL.
                    names={'referer':'Referer','origin':'Origin','user-agent':'User-Agent','cookie':'Cookie'}
                    captured={names[k.lower()]:str(v) for k,v in request.headers.items() if k.lower() in names}
                    with self.lock:
                        if len(session['requests'])>=128:session['requests'].pop(next(iter(session['requests'])))
                        session['requests'][request.url]=captured
            def on_response(response):
                if session.get('window') is not window or session['closed']:return
                content_type=next((str(v).split(';')[0].strip().lower() for k,v in response.headers.items() if k.lower()=='content-type'),'')
                from services.network_media import media_kind
                if media_kind(response.url,content_type,response.status_code):
                    with self.lock:
                        if len(session['candidates'])>=40:session['candidates'].pop(0)
                        session['candidates'].append({'url':response.url,'mime':content_type,'status':response.status_code,'headers':dict(session['requests'].get(response.url) or {})} if discovery else response.url)
            window.events.request_sent += on_request
            window.events.response_received += on_response
        window.load_url(player_url or url)

    def inspect(self, url, player_url=None, discovery=False):
        from services.security_policy import require_public_link
        require_public_link(url)
        if player_url:require_public_link(player_url)
        from services.source_operation import report_stage,current_operation
        report_stage('finding_player')
        operation=current_operation()
        if operation and operation.retain=='preview':
            with self.lock:
                stale=[token for token,session in self.handoffs.items() if session.get('operation') and session['operation'].retain=='preview']
            for token in stale:self.release_handoff(token)
        if operation and operation.retain:
            operation.acquire_browser();report_stage('finding_player')
        import webview
        if not self.enabled or not webview.windows:
            raise ValueError('Bu sayfa için masaüstü uygulamasındaki tarayıcı desteği gerekiyor.')
        require_public_link(url,resolve=True)
        if player_url:require_public_link(player_url,resolve=True)
        with self.lock:
            session = self.session
            if session and (session['url'] != url or session.get('target') != (player_url or url) or session.get('discovery', False) != discovery):
                raise ValueError('Önce açık olan site incelemesini tamamlayın veya iptal edin.')
            if not session:
                session = {'url': url, 'target':player_url or url, 'discovery':discovery, 'requests':{}, 'candidates':[], 'token': uuid.uuid4().hex, 'loaded': threading.Event(), 'closed': False}
                self.session = session
                try:
                    self._create_window(session)
                    from services.diagnostics import diagnostics
                    diagnostics.record('browser', url, 'started')
                    timer = threading.Timer(180, lambda: self.close(session['token']))
                    timer.daemon = True
                    session['timer'] = timer
                    timer.start()
                except Exception:
                    self.session = None
                    raise ValueError('[browser_start_failed] Kaynak inceleme tarayıcısı başlatılamadı.')
        deadline = time.monotonic() + 18
        broken_url = None
        broken_since = 0
        moved_since = None
        verification_since = None
        browser_error_since = None
        while time.monotonic() < deadline:
            if session['closed']:
                raise ValueError('Site inceleme penceresi kapatıldı. Bağlantıyı tekrar deneyin.')
            probe=session.get('frame_probe')
            if (discovery and not session.get('shown') and not session.get('reset_retry')
                    and probe and getattr(probe,'reset_page',None)==session['target']):
                session['reset_retry']=True
                session['loaded'].clear()
                session.pop('evaluation',None)
                session.pop('evaluation_result',None)
                browser_error_since=None
                probe.retry_reset(session['target'])
                time.sleep(.75)
                continue
            if discovery and probe and getattr(probe,'failed_navigation',False) is True:
                self.close(session['token'])
                raise PageLoadError('Network connection failed while loading the player page.')
            if session['loaded'].is_set() or session['window'].events.loaded.is_set():
                pending = session.get('evaluation')
                if pending is None:
                    pending = {'done': threading.Event(), 'result': None}
                    session['evaluation'] = pending
                    def evaluate(target=pending):
                        try:
                            from services.media_discovery import DISCOVERY_SNAPSHOT
                            script=DISCOVERY_SNAPSHOT
                            if discovery:
                                from services.player_activation import activation_document,inspection_script
                                document=activation_document(session.get('evaluation_result'))
                                attempts=session.setdefault('activation_attempts',{})
                                now=time.monotonic()
                                if document and sum(v[0] for v in attempts.values())<4:
                                    count,last=attempts.get(document,(0,0))
                                    if count<2 and now-last>=5:
                                        if operation:operation.stage('starting_player')
                                        from services.diagnostics import diagnostics
                                        diagnostics.record('playback', session['url'], 'started')
                                        script=inspection_script(document)
                                        attempts[document]=(count+1,now)
                            target['result'] = session['window'].evaluate_js(script if discovery else (PLAYER_SNAPSHOT if player_url else SNAPSHOT))
                            if discovery and session.get('frame_probe'):
                                from services.webview_frames import merge_frames
                                frame_script=DISCOVERY_SNAPSHOT if isinstance(target['result'],dict) and target['result'].get('verification') else script
                                target['result']=merge_frames(target['result'],session['frame_probe'].read(frame_script))
                        except Exception:
                            pass
                        finally:
                            target['done'].set()
                    threading.Thread(target=evaluate, daemon=True).start()
                pending['done'].wait(.5)
                if pending['done'].is_set():
                    result = pending['result']
                    session['evaluation_result'] = result
                    session['evaluation'] = None
                    if isinstance(result, dict):
                        if discovery:
                            # WebView2 sometimes completes an internal network error
                            # document with status Unknown. Leave one tick for a reset event.
                            if str(result.get('url','')).startswith(('chrome-error://','edge-error://')):
                                if browser_error_since is None:
                                    browser_error_since=time.monotonic()
                                if time.monotonic()-browser_error_since>=1.5:
                                    self.close(session['token'])
                                    raise PageLoadError('Network error while loading the player page.')
                                time.sleep(.75)
                                continue
                            browser_error_since=None
                            if result.get('verification') and not result.get('drm'):
                                broken_url=None
                                moved_since=None
                                if verification_since is None:
                                    verification_since=time.monotonic()
                                if time.monotonic()-verification_since>=4:
                                    raise BrowserRequired(session['token'],verification=True)
                                time.sleep(.75)
                                continue
                            verification_since=None
                            broken=result.get('broken_frames') or []
                            eligible=(len(broken)==1 and not session.get('shown')
                                      and len([f for f in result.get('embeds',[]) if f.get('player_frame')])==1
                                      and not any(result.get(k) for k in ('player_moved','players','media','ad_pending','drm','watch_pages')))
                            if not eligible:
                                broken_url=None
                            elif broken_url!=broken[0]:
                                broken_url=broken[0]
                                # A slow source switch can leave the previous error in the DOM.
                                broken_since=time.monotonic()+(3 if session.get('source_switches') else 0)
                            elif time.monotonic()-broken_since>=3:
                                if self._try_alternative(session,result):
                                    broken_url=None
                                    deadline=max(deadline,time.monotonic()+10)
                                    time.sleep(.75)
                                    continue
                                self.close(session['token'])
                                raise PlayerUnavailable(result.get('broken_status',{}).get(broken_url))
                            # Wait briefly for transient covers to disappear. Keep the
                            # window open for a manual source switch, never follow notices.
                            if result.get('player_moved') and not any(result.get(k) for k in ('players','media','verification','drm')):
                                if moved_since is None:
                                    moved_since=time.monotonic()
                                elif time.monotonic()-moved_since>=3:
                                    if self._try_alternative(session,result):
                                        moved_since=None
                                        deadline=max(deadline,time.monotonic()+8)
                                        time.sleep(.75)
                                        continue
                                    prompt=BrowserRequired(session['token'],player_moved=True)
                                    if (not session.get('shown') and not result.get('ad_pending')
                                            and result.get('url')==session['url'] and len(result.get('moved_frames',[]))==1):
                                        prompt.notice=result.get('episode_notice')
                                        prompt.page_title=result.get('title')
                                    raise prompt
                            else:
                                moved_since=None
                            if result.get('players') or result.get('media') or result.get('ad_pending'):session['player_seen']=True
                            from services.media_discovery import choose_media
                            try:
                                with self.lock:
                                    observed=[{'url':source,'headers':dict(headers)} for source,headers in session['requests'].items()]
                                    # Only successful media responses can resolve a blob URL.
                                    candidates=list(session['candidates'])
                                if session.get('frame_probe'):
                                    candidates.extend(session['frame_probe'].network_candidates())
                                selected=choose_media(result,candidates)
                                if not selected and not result.get('verification') and not result.get('drm') and (result.get('players') or result.get('media')):
                                    from services.manifest_relations import ManifestRelations
                                    relations=session.setdefault('manifest_relations',ManifestRelations())
                                    candidates=relations.enrich(candidates)
                                    selected=choose_media(result,candidates)
                                if not selected and candidates and (result.get('players') or result.get('media')):
                                    result['interaction']=True
                            except ValueError:
                                self.close(session['token'])
                                raise
                            if selected:
                                signature=tuple(selected['sources'])
                                if session.get('selected_signature') != signature:
                                    session['selected_signature']=signature
                                    session['selected_at']=time.monotonic()
                                if time.monotonic()-session['selected_at']<2:
                                    time.sleep(.25)
                                    continue
                                native_headers=session['frame_probe'].headers(selected['sources']) if session.get('frame_probe') else {}
                                # An iframe's initial configuration can precede
                                # its real request or require visible playback.
                                # Keep its parent alive until that context exists.
                                if session.get('frame_probe') and selected.get('document')!=result.get('url') and not any(native_headers.values()) and not any(item['url'] in selected['sources'] for item in observed):
                                    session['awaiting_frame_request']=True
                                    continue
                                session['awaiting_frame_request']=False
                                # Direct DOM URLs can have headers even before a response arrives.
                                for source in selected['sources']:
                                    request=next((item for item in observed if item['url']==source),None)
                                    if request:selected['source_headers'][source].update(request['headers'])
                                if session.get('frame_probe'):
                                    for source,headers in native_headers.items():
                                        selected['source_headers'][source].update(headers)
                                result.update(selected)
                                from services.diagnostics import diagnostics
                                diagnostics.record('browser', url, 'network_resolved' if selected.get('discovery_method')=='network' else 'resolved')
                                result['_handoff_token']=self.finish_source(session)
                                return result
                            if result.get('embeds') and not session.get('frame_probe') and time.monotonic()-session.setdefault('discovered_at',time.monotonic())>=2:
                                self.close(session['token'])
                                return result
                        elif player_url:
                            if result.get('drm'):
                                self.close(session['token'])
                                raise ValueError('Bu oynatıcının kaynağı DRM korumalı.')
                            sources=result.get('sources') or session['candidates']
                            if sources:
                                result['sources']=sources
                                if session.get('frame_probe'):result['source_headers']=session['frame_probe'].headers(sources)
                                result['_handoff_token']=self.finish_source(session)
                                return result
                        elif result.get('embeds'):
                            self.close(session['token'])
                            return result
            time.sleep(.75)
        # The last snapshot can arrive during the reset grace period. An
        # internal network error page has no player for the user to start.
        last_snapshot=session.get('evaluation_result')
        if (discovery and isinstance(last_snapshot,dict)
                and str(last_snapshot.get('url','')).startswith(('chrome-error://','edge-error://'))):
            self.close(session['token'])
            raise PageLoadError('Network error while loading the player page.')
        if discovery and verification_since is not None:
            raise BrowserRequired(session['token'],verification=True)
        if discovery and isinstance(session.get('evaluation_result'),dict):
            result=session['evaluation_result']
            if result.get('watch_pages') and not result.get('verification') and not result.get('drm'):
                self.close(session['token'])
                return result
        if discovery and moved_since is not None:
            raise BrowserRequired(session['token'],player_moved=True)
        if discovery and session.get('shown') and isinstance(session.get('evaluation_result'),dict):
            # Preserve the real parent across preroll -> iframe initialization gaps.
            # Navigating the child alone can lose the working parent/session context.
            if session.get('player_seen') or session['evaluation_result'].get('embeds'):
                raise BrowserRequired(session['token'])
        if discovery and isinstance(session.get('evaluation_result'),dict) and session['evaluation_result'].get('embeds'):
            result=session['evaluation_result']
            if session.get('frame_probe') and (result.get('interaction') or result.get('verification') or session.get('awaiting_frame_request')):
                raise BrowserRequired(session['token'])
            self.close(session['token'])
            return result
        if discovery and isinstance(session.get('evaluation_result'),dict) and session['evaluation_result'].get('deferred_app'):
            # Client applications can defer hydration while the native window is hidden.
            # Offer the existing visible Continue flow rather than declaring no player.
            raise BrowserRequired(session['token'])
        if discovery and isinstance(session.get('evaluation_result'), dict) and not session['evaluation_result'].get('interaction') and not session['evaluation_result'].get('verification'):
            from services.diagnostics import diagnostics
            diagnostics.record('browser', url, 'no_player')
            self.close(session['token'])
            error=NoPlayerFound('Bu çerçevede kullanılabilir video oynatıcısı bulunamadı.')
            error.redirected=changed_page_host(url,session['evaluation_result'].get('url'))
            raise error
        from services.diagnostics import diagnostics
        last_result=session.get('evaluation_result')
        verification=isinstance(last_result,dict) and last_result.get('verification')
        diagnostics.record('browser', url, 'verification_required' if verification else 'interaction_required')
        raise BrowserRequired(session['token'],verification=bool(verification))

    def inspect_player(self, player_url, page_url):
        return self.inspect(page_url, player_url=player_url)

    def discover(self, page_url, parent_url=None):
        return self.inspect(parent_url or page_url, player_url=page_url, discovery=True)

    def _closed(self, session):
        with self.lock:
            session['closed'] = True
            session['loaded'].set()
            if self.session is session:
                self.session = None
            self.handoffs.pop(session['token'],None)
            if session.get('timer'):
                session['timer'].cancel()
            if session.get('frame_probe'):session['frame_probe'].close()
        if session.get('operation'):session['operation'].release()

    def bind_inspection(self, token, page):
        with self.lock:
            session=self.session
            if session and session['token']==token and not session['closed']:
                session.setdefault('inspection_page',page)

    def inspection_state(self, token, page):
        """Observe the existing page only. Never navigate, play or click from a poll."""
        with self.lock:
            session=self.session
            if (not session or session['token']!=token or session['closed']
                    or session.get('inspection_page')!=page):
                return 'closed'
            pending=session.get('evaluation')
            if pending and not pending['done'].is_set():return 'waiting'
            if not (session.get('evaluation_result') or {}).get('verification'):
                return 'ready'
            window=session['window']
            probe=session.get('frame_probe')
        from services.media_discovery import DISCOVERY_SNAPSHOT
        from services.webview_frames import merge_frames
        try:
            snapshot=window.evaluate_js(DISCOVERY_SNAPSHOT)
            if not isinstance(snapshot,dict) or 'verification' not in snapshot:return 'waiting'
            if probe and not snapshot['verification']:
                snapshot=merge_frames(snapshot,probe.read(DISCOVERY_SNAPSHOT))
        except Exception:
            return 'waiting'
        with self.lock:
            if self.session is not session or session['closed']:return 'closed'
            if session['window'] is not window or snapshot.get('verification'):return 'waiting'
            return 'ready'

    def show(self, token):
        with self.lock:
            session=self.session
            if not session or session['token']!=token or session['closed']:
                raise ValueError('Site incelemesi sona erdi. Bağlantıyı tekrar kontrol edin.')
            old=session['window']
            # Recreating a verification page would discard progress and reload the challenge.
            verifying=(session.get('evaluation_result') or {}).get('verification')
            recreate=session.get('discovery') and not session.get('shown') and not verifying
            session['shown']=True
            if recreate:
                # A control initially created hidden can remain background-only
                # on Windows. Start a visible control only after explicit Continue.
                # Keep the token/frontier, but do not keep stale DOM observations.
                session['window']=None
                probe=session.pop('frame_probe',None)
                if probe:probe.close()
                session['loaded'].clear()
                session['requests']={};session['candidates']=[]
                for key in ('evaluation','evaluation_result','selected_signature','selected_at','discovered_at','awaiting_frame_request','manifest_relations'):
                    session.pop(key,None)
        # Never hold the capture lock while invoking the UI thread.
        if recreate:
            old.destroy()
            try:self._create_window(session,visible=True)
            except Exception:
                self.close(token)
                raise ValueError('Kaynak inceleme penceresi açılamadı. Bağlantıyı tekrar kontrol edin.')
        else:
            old.show()

    def close(self, token=None):
        with self.lock:
            session = self.session
            if not session or (token is not None and session['token'] != token):
                return
            self.session = None
            session['closed'] = True
            session['loaded'].set()
            if session.get('timer'):
                session['timer'].cancel()
            if session.get('frame_probe'):session['frame_probe'].close()
        if session.get('window'):
            try:
                session['window'].destroy()
            except Exception:
                pass


site_browser = SiteBrowser()
