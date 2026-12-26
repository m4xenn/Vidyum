"""Least-privilege policy for the disposable remote media inspection window."""
from services.security_policy import public_link
from functools import lru_cache
from urllib.parse import urlsplit
import json
import threading
import time
from collections import deque

_dns_slots=threading.BoundedSemaphore(64)


@lru_cache(maxsize=1)
def ad_domains():
    from services.companion_setup import extension_source
    return frozenset(json.loads((extension_source()/'ad-domains.json').read_text(encoding='utf-8')))


def is_ad_host(uri):
    try:
        host=(urlsplit(uri).hostname or '').lower().rstrip('.')
    except ValueError:
        return False
    domains=ad_domains()
    while host:
        if host in domains:return True
        host=host.partition('.')[2]
    return False


def navigation_allowed(uri):
    return uri=='about:blank' or (public_link(uri) and not is_ad_host(uri))


def same_player_site(current,target):
    # Only lock the top-level disposable window. Player frames and media
    # often come from other hosts.
    try:
        old,new=urlsplit(current),urlsplit(target)
        def hostname(parsed):
            return (parsed.hostname or '').lower().rstrip('.').removeprefix('www.')
        return (hostname(old)==hostname(new) and new.scheme in ('http','https')
                and not (old.scheme=='https' and new.scheme!='https'))
    except ValueError:
        return False


@lru_cache(maxsize=1)
def inspection_style_script():
    from services.companion_setup import extension_source
    source=(extension_source()/'ad-style.js').read_text(encoding='utf-8')
    return """(()=>{""" + source + """
    if (!['http:','https:'].includes(location.protocol))return;
    const apply=createVidyumAdStyle();
    if(document.documentElement)apply(true);
    else document.addEventListener('DOMContentLoaded',()=>apply(true),{once:true});
    })()"""


def protect_main_window(window):
    """Keep the privileged local UI from navigating to a pasted remote page."""
    from urllib.parse import urlsplit
    from System import Func,Object
    def install():
        if getattr(window,'_vdp_navigation_guard',None):return
        core=window.native.webview.CoreWebView2
        trusted=urlsplit(str(core.Source))
        if trusted.hostname not in ('127.0.0.1','localhost','::1'):
            raise ValueError('Untrusted application origin')
        def navigating(sender,args):
            try:
                target=urlsplit(str(args.Uri))
                if (target.scheme,target.netloc)!=(trusted.scheme,trusted.netloc):args.Cancel=True
            except ValueError:args.Cancel=True
        core.NavigationStarting += navigating
        window._vdp_navigation_guard=navigating
    window.native.webview.Invoke(Func[Object](install))


def install_browser_security(core, control):
    # Keep every delegate alive for the lifetime of the owning NativeFrames.
    from Microsoft.Web.WebView2.Core import CoreWebView2PermissionState
    first_id=None
    first_url=None
    denied_documents=deque(maxlen=32)
    def navigating(sender,args):
        nonlocal first_id,first_url
        uri=str(args.Uri)
        if not navigation_allowed(uri):
            args.Cancel=True
            return
        if first_url is None:
            if uri!='about:blank':
                first_url=uri
                first_id=getattr(args,'NavigationId',None)
            return
        if first_id is not None and getattr(args,'NavigationId',None)==first_id and getattr(args,'IsRedirected',False):
            return
        current=str(getattr(sender,'Source','') or '')
        if not current.startswith(('http://','https://')):current=first_url
        if not same_player_site(current,uri):
            args.Cancel=True
            denied_documents.append((uri.partition('#')[0],time.monotonic()))
    def permission(sender,args):
        args.State=CoreWebView2PermissionState.Deny
        if hasattr(args,'SavesInProfile'):args.SavesInProfile=False
        if hasattr(args,'Handled'):args.Handled=True
    def download(sender,args):
        args.Cancel=True
        args.Handled=True
    def external(sender,args):args.Cancel=True
    def resource(sender,args):
        uri=str(args.Request.Uri)
        if uri.startswith(('data:','blob:')) or uri=='about:blank':return
        def deny():
            args.Response=core.Environment.CreateWebResourceResponse(None,403,'Blocked by application security','Content-Length: 0\r\n')
        if is_ad_host(uri) or not public_link(uri):
            deny();return
        # WebView2 may dispatch the network request in parallel with the
        # NavigationStarting callback. Guard top-level navigations at both points.
        # Document covers iframes too. Match only an explicitly cancelled URL.
        def cancelled():
            if not denied_documents or str(getattr(args,'ResourceContext',''))!='Document':return False
            now=time.monotonic()
            while denied_documents and now-denied_documents[0][1]>5:denied_documents.popleft()
            return any(target==uri.partition('#')[0] for target,_ in denied_documents)
        if cancelled():
            deny();return
        # Get a deferral instead of blocking the browser's UI thread on DNS.
        # Check every resource, including redirects, child frames and workers.
        deferral=args.GetDeferral()
        if not _dns_slots.acquire(blocking=False):
            deny();deferral.Complete();return
        def check():
            allowed=False
            try:allowed=public_link(uri,resolve=True)
            finally:
                _dns_slots.release()
                from System import Action
                def finish():
                    try:
                        if not allowed or cancelled():deny()
                    finally:deferral.Complete()
                try:control.BeginInvoke(Action(finish))
                except Exception:deferral.Complete()
        threading.Thread(target=check,daemon=True).start()
    core.NavigationStarting += navigating
    core.PermissionRequested += permission
    core.DownloadStarting += download
    core.WebResourceRequested += resource
    # Older WebView2 SDKs may omit this event. NavigationStarting still denies
    # custom protocols; no external application is deliberately launched here.
    try:core.LaunchingExternalUriScheme += external
    except AttributeError:pass
    core.Settings.AreHostObjectsAllowed=False
    core.Settings.AreDefaultScriptDialogsEnabled=False
    core.Settings.AreDefaultContextMenusEnabled=False
    core.Settings.AreDevToolsEnabled=False
    core.Settings.AreBrowserAcceleratorKeysEnabled=False
    core.Settings.IsPasswordAutosaveEnabled=False
    core.Settings.IsGeneralAutofillEnabled=False
    return (navigating,permission,download,external,resource)
