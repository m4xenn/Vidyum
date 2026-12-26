"""Bounded player discovery, independent of the film or page hostname."""
from copy import copy
import hashlib
from http.cookiejar import Cookie, DefaultCookiePolicy
from http.cookies import SimpleCookie
import threading
import re
from urllib.parse import urljoin, urlsplit
from requests import RequestException

from services.media_discovery import public_url
from services.site_browser import changed_page_host, BrowserRequired, PageLoadError, EpisodeConnectionError, PlayerUnavailable, NoPlayerFound
from services.site_resolver import SiteResolver, valid_embed, rapidvid_source


def announced_episode(page, notice):
    """Only the observed provider migration, never an arbitrary link from a frame."""
    if not re.fullmatch(r'https://www\.hdfilmizle\.to/dizi/[a-z0-9-]{1,180}/sezon-[0-9]{1,3}/bolum-[0-9]{1,4}/',page):
        return None
    expected=page.replace('www.hdfilmizle.to/', 'www.hdfilmizle.vip/',1)
    return expected if notice==expected else None


def same_episode_document(target, document):
    # Only the observed permanent move with the identical episode path.
    if target==document:return True
    return bool(re.fullmatch(r'https://www\.hdfilmizle\.vip/dizi/[a-z0-9-]{1,180}/sezon-[0-9]{1,3}/bolum-[0-9]{1,4}/',target)
                and document==target.replace('.vip/','.live/',1))


def can_discover_after(url, error):
    if not public_url(url):
        return False
    text=str(error).lower()
    if any(word in text for word in ('drm', 'copyright', 'private video', 'login required', 'sign in', 'geo-restricted')):
        return False
    direct_media=urlsplit(url).path.lower().endswith(('.mp4','.webm','.m3u8','.mpd','.mkv','.m4a','.mp3','.mov','.ts','.m4s','.avi','.aac','.ogg','.flac'))
    # A reset while reading a generic HTML page can still leave Chromium working.
    # Do not reinterpret errors from a platform extractor or media transfer.
    reset=('[generic]' in text and 'unable to download webpage' in text
           and re.search(r'connectionreseterror|connection reset by peer|winerror 10054\b',text))
    challenge=any(marker in text for marker in ('cloudflare challenge','cloudflare anti-bot','verify you are human','complete the captcha','cf-turnstile'))
    if reset or challenge:
        # Both browsers can present an interactive page. Never automate verification.
        from services.extension_bridge import extension_bridge
        from services.site_browser import site_browser
        return not direct_media and (extension_bridge.available() or site_browser.enabled)
    if re.search(r'http error 403|status code[: ]+403',text) and not direct_media:
        return True  # A browser can load a public page rejected by a plain HTTP client.
    return any(word in text for word in ('unsupported url', 'unsupported embed', 'no video formats', 'no video could be found', 'unable to extract video url'))


def apply_source_context(ydl, source, headers):
    """Never put a captured Cookie header in global headers (CDNs can redirect)."""
    allowed={'Referer','Origin','User-Agent'}
    clean={key:str(value) for key,value in headers.items() if key in allowed and value}
    previous=dict(ydl.params.get('http_headers') or {})
    ydl.params['http_headers']={key:value for key,value in previous.items() if key.lower() not in ('cookie','referer','origin','authorization','proxy-authorization')}
    ydl.params['http_headers'].update(clean)
    # yt-dlp snapshots default headers when its first HTTP handler is built.
    # A native-page attempt may already have created it before browser fallback.
    # Rebuild only that idle transport, preserving the same scoped cookie jar.
    if previous!=ydl.params['http_headers']:
        director=vars(ydl).pop('_request_director',None)
        if director is not None:director.close()
    raw=headers.get('Cookie')
    if raw:
        # Python's default Netscape policy also sends host-only cookies to
        # subdomains. Enable its strict host-only rule for captured credentials.
        policy=ydl.cookiejar._policy
        if isinstance(policy,DefaultCookiePolicy):
            policy=copy(policy)
            policy.strict_ns_domain |= DefaultCookiePolicy.DomainStrictNonDomain
            ydl.cookiejar.set_policy(policy)
        parsed=urlsplit(source)
        jar=SimpleCookie()
        try:jar.load(raw)
        except Exception:return
        # Request headers do not reveal the original cookie scope. Narrow it to
        # the media host and directory instead of forwarding it across hosts.
        path=parsed.path.rsplit('/',1)[0]+'/'
        for name,morsel in jar.items():
            ydl.cookiejar.set_cookie(Cookie(0,name,morsel.value,None,False,parsed.hostname,False,False,
                path,True,parsed.scheme=='https',None,True,None,None,{},False))


class GenericResolver(SiteResolver):
    extractor_key='EmbeddedMedia'

    def media_identity(self,url):
        from services.download_store import media_key
        return hashlib.sha256(media_key(url).encode('utf-8')).hexdigest()[:24]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.jobs={}
        self.work=threading.RLock()

    def pending(self,url):
        with self.lock:
            now=self.clock()
            job=self.jobs.get(url)
            cached=self.cache.get(url)
            return bool((job and now-job['created']<180) or (cached and now-cached[0]<120))

    def details(self,url,fresh=False):
        if not public_url(url,resolve=True):
            raise ValueError('Kaynak inceleme yalnızca genel internet sayfalarında kullanılabilir.')
        # Serialise helper windows without blocking native-site cache lookups.
        with self.work:
            with self.lock:
                self.jobs={key:value for key,value in self.jobs.items() if self.clock()-value['created']<180}
            cached=self.cache.get(url)
            # Reuse a just-inspected stream when Start Download immediately
            # follows a user-assisted preview; reopening the player could lose
            # that interaction. Older queue entries are resolved again.
            if cached and self.clock()-cached[0]<(60 if fresh else 120):
                token=cached[1].get('_handoff_token')
                adopted=self.browser.adopt_handoff(token)
                # A closed preview no longer owns the browser's VOD playlists.
                if not token or adopted or 'hls' not in cached[1].get('source_types',{}).values():
                    return dict(cached[1])
                with self.lock:
                    self.cache.pop(url,None)
            from services.extension_bridge import CompanionTimeout, extension_bridge
            desktop=getattr(self.browser,'enabled',False) is True
            session=self.browser.session if desktop else None
            # An adapter for this page may already have tried the desktop
            # player. Never borrow an unrelated inspection or its token.
            adapter_prompt=(isinstance(session,dict) and session.get('url')==url
                            and session.get('discovery') is False)
            if adapter_prompt:
                verifying=bool((session.get('evaluation_result') or {}).get('verification'))
                if verifying or session.get('shown'):
                    raise BrowserRequired(session['token'],verification=verifying)
            attempted_companion = set()
            def companion(episode=None,title=None):
                if (episode or url) in attempted_companion:
                    return None
                attempted_companion.add(episode or url)
                options={'automatic':True} if desktop else {}
                if episode:
                    announced=episode.replace('.live/','.vip/',1)
                    if (not title or announced_episode(url,announced)!=announced
                            or not same_episode_document(announced,episode)):return None
                    external=extension_bridge.resolve(episode,expected_title=title,original_url=url,**options)
                else:
                    external=extension_bridge.resolve(url,**options)
                if external:
                    if len(self.cache)>=20:self.cache.pop(next(iter(self.cache)))
                    self.cache[url]=(self.clock(),external)
                    self.jobs.pop(url,None)
                    return dict(external)

            # First try the automatic desktop player. Never open another tab
            # while continuing an existing inspection or verification.
            # An interaction that was closed for setup may have an old
            # discovery budget. Restart only that page after a new connection.
            if (desktop and session is None and self.jobs.get(url,{}).get('awaiting_companion')
                    and extension_bridge.available()):
                self.jobs.pop(url,None)
            automatic=desktop and session is None and url not in self.jobs
            if url not in self.jobs and (not desktop or adapter_prompt):
                if adapter_prompt:
                    try:
                        external=companion()
                    except ValueError as error:
                        if str(error)=='DOWNLOAD_PAUSED':raise
                        external=None
                    if not external:raise BrowserRequired(session['token'])
                    self.browser.close(session['token'])
                else:
                    external=companion()
                if external:return external
            if url not in self.jobs:
                if len(self.jobs)>=20:self.jobs.pop(next(iter(self.jobs)))
                self.jobs[url]={'created':self.clock(),'started':self.clock(),'queue':[(url,None,0)],'visited':set(),'title':'Video','thumbnail':''}
            job=self.jobs[url]
            job.pop("awaiting_companion",None)
            last_error=None
            while job['queue'] and len(job['visited'])<6 and self.clock()-job['started']<60:
                target,parent,depth=job['queue'][0]
                if target in job['visited'] or not public_url(target,resolve=True):
                    job['queue'].pop(0)
                    continue
                try:
                    observed=None
                    # Reuse a player adapter wherever it is embedded, regardless
                    # of the parent website. Unknown players use the common probe.
                    if valid_embed(target):
                        try:
                            stream=rapidvid_source(self._html(target,parent))
                            observed={'sources':[stream],'source_headers':{stream:{'Referer':urljoin(target,'/')}},'discovery_method':'adapter'}
                        except (ValueError,RequestException):
                            pass
                    if observed is None:
                        observed=self.browser.discover(target,parent_url=parent)
                    final_url=observed.get('url') or target
                    if not public_url(final_url,resolve=True):
                        raise ValueError('Oynatıcı genel internet dışına yönlendirildi.')
                    if job.get('announced_title') and depth==0:
                        title=' '.join(str(observed.get('title') or '').split())
                        if (not same_episode_document(target,final_url) or title!=job['announced_title'] or not observed.get('sources')
                                or observed.get('content_scope')=='preview'):
                            self.browser.release_handoff(observed.get('_handoff_token'))
                            raise ValueError('Yenilenen kaynak aynı video ve format ile eşleşmedi.')
                    if depth==0:
                        job['redirected']=changed_page_host(target,final_url)
                        job['title']=str(observed.get('title') or 'Video')[:500]
                        thumbnail=urljoin(final_url,str(observed.get('thumbnail') or '')) if observed.get('thumbnail') else ''
                        job['thumbnail']=thumbnail if public_url(thumbnail) else ''
                    streams=list(dict.fromkeys(source for source in observed.get('sources',[]) if public_url(source,resolve=True)))[:8]
                    if streams:
                        contexts=observed.get('source_headers') or {}
                        for stream in streams:
                            contexts.setdefault(stream,{'Referer':final_url,'User-Agent':observed.get('user_agent') or ''})
                        result={'stream':streams[0],'streams':streams,'embed':target,'headers':{},'source_headers':contexts,
                                'discovery_method':observed.get('discovery_method','dom'),
                                'content_scope':observed.get('content_scope','unknown'),
                                'source_types':{source:'hls' for source in streams if (observed.get('source_types') or {}).get(source)=='hls'},
                                '_handoff_token':observed.get('_handoff_token'),
                                'title':job['title'],'thumbnail':job['thumbnail']}
                        if len(self.cache)>=20:self.cache.pop(next(iter(self.cache)))
                        self.cache[url]=(self.clock(),result)
                        self.jobs.pop(url,None)
                        return dict(result)
                    if depth<3:
                        # Follow only one observed same-page watch-state cover link.
                        pages=observed.get('watch_pages') or []
                        if len(pages)==1 and public_url(pages[0],resolve=True):
                            before,after=urlsplit(final_url),urlsplit(pages[0])
                            if (before.scheme,before.netloc,before.path)==(after.scheme,after.netloc,after.path) and after.query and after.query!=before.query and pages[0] not in job['visited']:
                                job['queue'].append((pages[0],final_url,depth+1))
                        frames=[frame for frame in observed.get('embeds',[]) if isinstance(frame,dict) and public_url(frame.get('url'))]
                        frames.sort(key=lambda frame:float(frame.get('area') or 0),reverse=True)
                        for frame in frames[:3]:
                            child=frame['url']
                            if child not in job['visited'] and child!=target:
                                job['queue'].append((child,final_url,depth+1))
                except BrowserRequired as exc:
                    # Keep this exact frontier for Continue / Check again.
                    job['started']=self.clock()
                    if exc.player_moved and target==url and depth==0 and not job.get('announced_title'):
                        new_page=announced_episode(url,exc.notice)
                        title=' '.join(str(exc.page_title or '').split())
                        if new_page and 5<=len(title)<=500 and public_url(new_page,resolve=True):
                            self.browser.close(exc.token)
                            job['announced_title']=title
                            job['visited'].add(target)
                            # No referrer, old page query, or old media headers.
                            job['queue']=[(new_page,None,0)]
                            continue
                    if automatic and not exc.verification and not exc.player_moved and extension_bridge.available():
                        try:
                            external=(companion(target,job['announced_title']) if job.get('announced_title')
                                      else companion())
                        except ValueError as error:
                            if str(error)=='DOWNLOAD_PAUSED':raise
                            external=None
                        if external:
                            self.browser.close(exc.token)
                            return external
                    elif automatic and not exc.verification and not exc.player_moved:
                        job['awaiting_companion']=True
                    raise
                except ValueError as exc:
                    if isinstance(exc,PlayerUnavailable) and len(job['queue'])==1:
                        self.jobs.pop(url,None)
                        # A migrated episode can expose a different player in
                        # the companion. Keep the original error on a miss.
                        if automatic and depth==0 and job.get('announced_title') and extension_bridge.available():
                            try:
                                external=companion(target,job['announced_title'])
                            except ValueError as error:
                                if str(error)=='DOWNLOAD_PAUSED':raise
                                external=None
                            if external:return external
                        raise
                    if str(exc)=='DOWNLOAD_PAUSED' or 'drm' in str(exc).lower():
                        self.jobs.pop(url,None)
                        raise
                    # The provider permanently redirected the announced host.
                    # A transport reset can prevent receipt of the 301. Try its
                    # known destination once, never after a challenge or denial.
                    if (automatic and depth==0 and isinstance(exc,PageLoadError)
                            and job.get('announced_title') and announced_episode(url,target)==target):
                        canonical=target.replace('.vip/','.live/',1)
                        if canonical not in job['visited'] and public_url(canonical,resolve=True):
                            job['visited'].add(target)
                            job['queue']=[(canonical,None,0)]
                            job['started']=self.clock()
                            continue
                    if (automatic and depth==0 and isinstance(exc,PageLoadError)
                            and extension_bridge.available()):
                        self.jobs.pop(url,None)
                        external=(companion(target,job['announced_title']) if job.get('announced_title')
                                  else companion())
                        if external:return external
                        if job.get('announced_title'):raise EpisodeConnectionError() from exc
                        raise
                    if job.get('announced_title'):
                        self.jobs.pop(url,None)
                        if depth==0 and isinstance(exc,PageLoadError):raise EpisodeConnectionError() from exc
                        raise
                    session=getattr(self.browser,'session',None)
                    if isinstance(session,dict) and session.get('target')==target and session.get('url')==(parent or target):
                        self.browser.close(session['token'])
                    if depth==0 and isinstance(exc,NoPlayerFound):
                        job['redirected']=getattr(exc,'redirected',False)
                    last_error=exc
                job['visited'].add(target)
                job['queue'].pop(0)
            self.jobs.pop(url,None)
            missing=last_error is None or isinstance(last_error,NoPlayerFound)
            if automatic and extension_bridge.available() and (missing or isinstance(last_error,PageLoadError)):
                try:
                    external=companion()
                    if external:return external
                except CompanionTimeout:
                    if not (missing and job.get('redirected')):raise
            if missing and job.get('redirected'):
                from services.diagnostics import NavigationIssue
                raise NavigationIssue('page_redirect')
            error_type=NoPlayerFound if missing and automatic else ValueError
            raise error_type('Sayfada indirilebilir ana video kaynağı bulunamadı. '+str(last_error or 'Oynatıcı erişim veya kullanıcı etkileşimi gerektiriyor olabilir.'))


generic_resolver=GenericResolver()
