import sys
import os
import re

# Kök dizini sys.path'e ekle (antigravity_config importu için)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    from antigravity_config import (
        CURRENT_VERSION, GITHUB_REPO,
        CONCURRENT_FRAGMENT_DOWNLOADS, AUDIO_PREFERRED_QUALITY,
        DEFAULT_CONCURRENT_DOWNLOADS
    )
except ImportError:
    CURRENT_VERSION = "v1.0.0"
    GITHUB_REPO = "m4xenn/Vidyum"
    CONCURRENT_FRAGMENT_DOWNLOADS = 5
    AUDIO_PREFERRED_QUALITY = "192"
    DEFAULT_CONCURRENT_DOWNLOADS = 3

# Activate a verified Python engine before any yt_dlp import.
from services.component_runtime import activate_engine, BIN_DIR as COMPONENT_BIN_DIR
activate_engine()
BIN_DIR = str(COMPONENT_BIN_DIR)

from flask import Flask, render_template, request, jsonify
from services.ui_messages import catalog as message_catalog, aliases as message_aliases, identify as identify_message, message as ui_message
import threading
import subprocess
import platform
import time
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
import uuid
import webview

from state.app_state import state, state_actions
from core.format_resolver import get_ydl_opts
from services.notification_service import show_notification
from services.folder_service import open_folder_dialog, FolderDialogError
from services.updater_service import check_app_update as check_app_update_logic
from services.component_updater import ComponentUpdater, component_status
from core.queue_manager import DownloadManager
from utils.download_settings import THEME_MODES, normalize_settings, bytes_per_second
from services.app_update_service import AppUpdater, installed_scope
from services.download_store import DownloadStore
from services.media_catalog import MediaCatalog
from services.language_service import SUPPORTED_LANGUAGES, system_language
from services.site_browser import site_browser, BrowserRequired, NoPlayerFound
from services.diagnostics import diagnostics, DiagnosticLogger, diagnostic_method, diagnostic_operation
from services.source_operation import source_operation,source_progress
# --- FAZ 1: Utils modülleri ---
from utils.i18n import py_i18n, get_i18n
from utils.file_helpers import (
    load_settings, save_settings_to_file
)
from utils.formatters import clean_ansi
# ------------------------------
app_updater = AppUpdater(GITHUB_REPO, CURRENT_VERSION)
component_updater = ComponentUpdater()
operation_lock = threading.RLock()
download_store = DownloadStore()
media_catalog = MediaCatalog()
download_manager = DownloadManager(store=download_store)


def extract_media_info(*args, **kwargs):
    # Source discovery (and requests) is needed when inspecting media, not to
    # display the window, history or settings. Keep this patchable route seam.
    from services.site_resolver import extract_media_info as extract
    return extract(*args, **kwargs)


def ensure_download_state():
    with operation_lock:
        if not download_manager.restored:
            try:
                download_manager.restore()
                settings = load_settings()
                download_manager.configure(settings['concurrency_mode'], settings['concurrent_downloads'], bytes_per_second(settings))
            except Exception as exc:
                download_manager.restored = True
                download_manager.storage_error = 'Kuyruk kaydı okunamadı: ' + str(exc)
                download_store.read_error = download_manager.storage_error


def media_download_active():
    return download_manager.busy()

if getattr(sys, 'frozen', False):
    template_folder = os.path.join(sys._MEIPASS, 'templates')
    # If static folder exists in the future, it can be passed here as well
    # static_folder = os.path.join(sys._MEIPASS, 'static')
    app = Flask(__name__, template_folder=template_folder, static_folder=os.path.join(sys._MEIPASS, 'static'))
else:
    app = Flask(__name__)


# --- AUTO UPDATE AYARLARI ---
app.config['MAX_CONTENT_LENGTH']=2*1024*1024

@app.route('/safe-thumbnails/<identity>.jpg')
def safe_thumbnail(identity):
    import re
    from flask import Response,send_from_directory
    from services.safe_thumbnails import render
    image=render(identity) if re.fullmatch(r'[a-f0-9]{32}',identity) else None
    if image is None:return send_from_directory(app.static_folder,'media-placeholder.svg')
    return Response(image,mimetype='image/jpeg',headers={'Cache-Control':'private, max-age=300'})

@app.before_request
def protect_local_api():
    from services.security_policy import local_request_allowed
    if not local_request_allowed(request):
        return jsonify(status='error',code='invalid_origin',message='Geçersiz istek kaynağı.'),403
    if request.content_length is not None and request.content_length > 2*1024*1024:
        return jsonify(status='error',message='Geçersiz istek.'),413
    if request.method=='POST' and request.path in ('/get-info','/download','/playlist/preview','/playlists/preview','/queue/drafts'):
        from services.security_policy import public_link
        data=request.get_json(silent=True)
        if isinstance(data,dict):
            links=[]
            if 'url' in data:links.append(data['url'])
            if isinstance(data.get('urls'),list):links.extend(data['urls'])
            if isinstance(data.get('items'),list):links.extend(item.get('url') for item in data['items'] if isinstance(item,dict))
            if any(not public_link(link) for link in links):
                return jsonify(status='error',message='Unsafe link or network destination.',error_code='unsafe_link'),400

@app.after_request
def security_headers(response):
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Permissions-Policy']='camera=(), microphone=(), geolocation=(), payment=(), usb=()'
    if request.endpoint=='home':
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    return response

@app.after_request
def localize_response_message(response):
    if response.is_json and not response.direct_passthrough and request.endpoint != 'static':
        data = response.get_json(silent=True)
        from services.safe_thumbnails import sanitize
        if sanitize(data):response.set_data(app.json.dumps(data))
        if isinstance(data, dict) and isinstance(data.get('message'), str) and data['message']:
            key, values = identify_message(data['message'], code=data.get('error_code'), path=request.path,
                                           status=data.get('status', 'error'), percent=data.get('percent', 0),
                                           restart_required=data.get('restart_required', False))
            data.update(message=ui_message(key, **values), message_key=key, message_params=values)
            response.set_data(app.json.dumps(data))
    return response

# CURRENT_VERSION ve GITHUB_REPO artık antigravity_config.py'den geliyor
# ----------------------------

# load_settings, save_settings_to_file, load_history, save_history,
# add_to_history → utils/file_helpers.py (FAZ 1)
# py_i18n, get_i18n → utils/i18n.py (FAZ 1)


@app.post('/profiles/save')
def save_profile():
    if not update_request_allowed():
        return jsonify(status='error'),403
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('name'),str):
        return jsonify(status='error'),400
    name = data['name'].strip()
    destination = state.get('current_download_path')
    if not name or len(name)>48 or not destination:
        return jsonify(status='error',message_key='folder_missing'),400
    from services.track_selection import normalize_tracks
    from services.media_quality import container_option
    from services.source_quality import parse_source_quality
    kind, quality = data.get('format'), data.get('quality')
    if not ((kind=='audio' and quality in ('mp3','m4a','wav','opus')) or
            (kind=='video' and (quality in ('max','8k','4k','1080p','720p') or parse_source_quality(quality)))):
        return jsonify(status='error'),400
    try:
        profile = dict(name=name,path=str(destination),format=kind,quality=quality,
                       embed_subs=data.get('embed_subs') is True,video_container=container_option(data),
                       **normalize_tracks(data))
        with operation_lock:
            settings = load_settings()
            profiles = [p for p in settings.get('profiles',[]) if p.get('name') != name]
            if len(profiles)>=32:
                return jsonify(status='error'),409
            settings['profiles'] = [*profiles,profile]
            save_settings_to_file(settings)
        return jsonify(status='success',profile=profile)
    except (OSError,ValueError,TypeError):
        return jsonify(status='error',message_key='settings_failed'),400


@app.post('/companion/command')
def companion_command():
    if not update_request_allowed():
        return jsonify(status='error'),403
    from services.extension_bridge import extension_bridge
    return jsonify(command=extension_bridge.take_command())


def remember_destination(settings,path):
    if settings.get('remember_folder',True):
        settings['recent_folders'] = [path]+[p for p in settings.get('recent_folders',[]) if p!=path][:4]


@app.post('/recent-folder')
def recent_folder():
    if not update_request_allowed():
        return jsonify(status='error'),403
    data=request.get_json(silent=True)
    path=data.get('path') if isinstance(data,dict) else None
    with operation_lock:
        settings=load_settings()
        if path not in settings.get('recent_folders',[]) or not os.path.isdir(path) or not os.access(path,os.W_OK):
            return jsonify(status='error',message_key='folder_missing'),409
        remember_destination(settings,path)
        save_settings_to_file(settings)
        state['current_download_path']=path
        return jsonify(status='success',path=path,folders=settings['recent_folders'])


@app.route('/get-settings')
def get_settings_route():
    return jsonify(load_settings())


@app.post('/methods/clear')
def clear_methods():
    if not update_request_allowed():
        return jsonify(status='error'), 403
    from services.method_memory import preference
    if preference(action='clear'):
        return jsonify(status='success')
    return jsonify(status='error'), 503

@app.route('/onboarding/complete', methods=['POST'])
def complete_onboarding():
    if not update_request_allowed():
        return jsonify(status='error', message='Invalid onboarding request.'), 403
    try:
        with operation_lock:
            settings = load_settings()
            settings['welcome_seen'] = True
            save_settings_to_file(settings)
        return jsonify(status='success')
    except OSError:
        return jsonify(status='error', message='Could not save welcome preference.'), 500

@app.route('/save-settings', methods=['POST'])
def save_settings_route():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or 'profiles' in data or 'recent_folders' in data:
        return jsonify(status='error', message='Geçersiz ayarlar.'), 400
    try:
        with operation_lock:
            existing = load_settings()
            rate = str(data.get('speed_limit_mbps', existing.get('speed_limit_mbps', '0')))
            if rate != existing.get('speed_limit_mbps') and not re.fullmatch(r'[0-9]+', rate):
                raise ValueError('Geçersiz toplam hız sınırı.')
            settings = normalize_settings(dict(existing, **data))
            if settings.get('remember_folder',True) and state.get('current_download_path'):
                remember_destination(settings,state['current_download_path'])
            download_manager.check_configuration(settings['concurrency_mode'], settings['concurrent_downloads'], bytes_per_second(settings))
            save_settings_to_file(settings)
            download_manager.configure(settings['concurrency_mode'], settings['concurrent_downloads'], bytes_per_second(settings))
        return jsonify(status='success')
    except ValueError as exc:
        return jsonify(status='error', message=str(exc)), 400
    except OSError:
        return jsonify(status='error', message='Ayarlar kaydedilemedi.'), 500


def queue_action(action):
    ensure_download_state()
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('url'), str):
        return jsonify(status='error', message='Geçersiz kuyruk öğesi.'), 400
    try:
        with operation_lock:
            if action == 'resume' and (app_updater.snapshot()['status'] == 'installing' or component_updater.snapshot()['status'] == 'downloading'):
                raise ValueError('Güncelleme bitene kadar bekleyin.')
            getattr(download_manager, action)(data['url'])
        return jsonify(status='success')
    except ValueError as exc:
        return jsonify(status='error', message=str(exc)), 409


@app.post('/queue/clear')
def clear_selected():
    if not update_request_allowed():return jsonify(status='error'),403
    data=request.get_json(silent=True)
    if not isinstance(data,dict) or any(not isinstance(data.get(k),list) or not all(isinstance(i,str) for i in data[k]) for k in ('ids','drafts')):
        return jsonify(status='error'),400
    ensure_download_state()
    with operation_lock:
        return jsonify(count=download_manager.clear_selected(set(data['ids']),set(data['drafts'])))


@app.post('/queue/retry-failed')
def retry_failed():
    if not update_request_allowed():
        return jsonify(status='error'),403
    data = request.get_json(silent=True)
    ids = data.get('ids') if isinstance(data,dict) else None
    if not isinstance(ids,list) or not all(isinstance(i,str) for i in ids):
        return jsonify(status='error'),400
    ensure_download_state()
    with operation_lock:
        return jsonify(count=download_manager.retry_failed(set(ids)))


@app.post('/queue/reorder')
def queue_reorder():
    if not update_request_allowed():
        return jsonify(status='error'),403
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(status='error'),400
    ensure_download_state()
    try:
        download_manager.reorder(data.get('id'),data.get('action'),data.get('before'))
        return jsonify(status='success')
    except ValueError:
        return jsonify(status='error'),409


@app.route('/pause', methods=['POST'])
def pause_route():
    return queue_action('pause')


@app.route('/recording/finish',methods=['POST'])
def finish_live_route():
    if not update_request_allowed():return jsonify(status='error',code='invalid_origin'),403
    return queue_action('finish_recording')


@app.route('/resume', methods=['POST'])
def resume_route():
    return queue_action('resume')


@app.route('/queue/remove', methods=['POST'])
def remove_queue_item():
    return queue_action('remove')

import urllib.parse
@app.route('/open-folder', methods=['POST'])
def open_folder_endpoint():
    data = request.get_json(silent=True) or {}
    path = data.get('path') if isinstance(data, dict) else None
    if not isinstance(path, str) or not path:
        return jsonify(status='error', message='Geçersiz klasör yolu.'), 400
    # JSON paths are already decoded. Literal %xx is a valid filename.
    try:
        if not os.path.exists(path):
            return jsonify(status='error', message=ui_message('error.local_file_missing')), 409
        folder = path if os.path.isdir(path) else os.path.dirname(os.path.abspath(path))
        if platform.system() == "Windows":
            os.startfile(folder)
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", folder])
        else:
            subprocess.Popen(['xdg-open', folder])
    except (OSError, ValueError):
        return jsonify(status='error', message=ui_message('error.file_access_denied')), 409
    return jsonify({"status": "success"})

@app.route('/set-lang', methods=['POST'])
def set_lang():
    data = request.get_json(silent=True)
    lang = data.get('lang') if isinstance(data, dict) else None
    if not isinstance(lang, str) or lang not in SUPPORTED_LANGUAGES:
        return jsonify(status='error', message='Unsupported language.'), 400
    try:
        with operation_lock:
            if data.get('persist', True):
                settings = load_settings()
                if settings.get('language') != lang:
                    settings['language'] = lang
                    save_settings_to_file(settings)
            state['current_lang'] = lang
            state['ui_language_selected'] = True
        return jsonify(status='success')
    except OSError:
        return jsonify(status='error', message='Language preference could not be saved.'), 500


@app.route('/toggle-fullscreen', methods=['POST'])
def toggle_fullscreen():
    if webview.windows:
        webview.windows[0].toggle_fullscreen()
    return jsonify({"status": "success"})

@app.route('/set-theme', methods=['POST'])
def set_theme():
    data = request.get_json(silent=True)
    theme = data.get('theme') if isinstance(data, dict) else None
    if theme not in THEME_MODES:
        return jsonify(status='error', message_key='invalid_settings'), 400
    try:
        with operation_lock:
            settings = load_settings()
            settings['theme'] = theme
            save_settings_to_file(settings)
    except OSError:
        return jsonify(status='error', message_key='settings_failed'), 500
    return jsonify(status='success')

@app.route('/')
def home():
    ensure_download_state()
    settings = load_settings()
    if not state.get('current_download_path') and settings.get('remember_folder',True) and settings.get('recent_folders'):
        path=settings['recent_folders'][0]
        if os.path.isdir(path) and os.access(path,os.W_OK):
            state['current_download_path']=path
    from services.diagnostics import ORIGINS
    return render_template('index.html', diagnosis_origins=ORIGINS, message_locales=message_catalog(), message_aliases=message_aliases(), default_path=state.get('current_download_path') or "Lütfen Klasör Seçiniz...", current_version=CURRENT_VERSION, system_language=system_language(), saved_language=settings.get('language'), saved_theme=settings.get('theme'), welcome_seen=settings.get('welcome_seen') is True,
                           installed_update=app_updater.installed_notes(), user_install=installed_scope() == 'user',
                           background_updates=not app_updater.disabled_path.exists())

@app.route('/select-folder', methods=['POST'])
def select_folder():
    try:
        path = open_folder_dialog()
    except FolderDialogError as error:
        return jsonify(status='error', message=ui_message(error.key)), 409 if error.key=='folder_dialog_busy' else 503
    if path:
        with operation_lock:
            settings=load_settings()
            if settings.get('remember_folder',True):
                remember_destination(settings,path)
                save_settings_to_file(settings)
            state["current_download_path"] = path
        return jsonify(status='success',path=path,folders=settings.get('recent_folders',[]))
    return jsonify({"status": "cancel", "path": state["current_download_path"] if state["current_download_path"] else "Lütfen Klasör Seçiniz..."})

@app.route('/progress')
def get_progress():
    ensure_download_state()
    return jsonify(download_manager.snapshot())

@app.route('/get-info', methods=['POST'])
def get_info():
    data = request.get_json(silent=True)
    url = data.get('url') if isinstance(data, dict) else None
    from urllib.parse import urlsplit
    try:
        if not isinstance(url, str) or len(url) > 8192 or urlsplit(url).scheme not in ('http', 'https') or not urlsplit(url).hostname:
            return jsonify(status='error', message='Geçerli bir video bağlantısı girin.'), 400
    except ValueError:
        return jsonify(status='error', message='Geçerli bir video bağlantısı girin.'), 400

    if 'inspection_id' in data:
        token=data['inspection_id']
        if not isinstance(token,str) or len(token)!=32:
            return jsonify(status='closed'),400
        progress=site_browser.inspection_state(token,url)
        if progress!='ready':return jsonify(status=progress)

    with diagnostic_operation('desktop'):
        return inspect_media_url(url)


def inspect_media_url(url):
    try:
        from yt_dlp import YoutubeDL
        import os
        BIN_DIR = os.path.join(os.environ.get('APPDATA', ''), 'YoutubePro', 'bin')
        ffmpeg_dir = BIN_DIR # Just in case it's needed
        diagnostics.record('metadata', url, 'started')
        ydl_opts = {
            'logger': DiagnosticLogger('metadata', url,lambda code:source_progress.set(url,code)),
            'quiet': True,
            'no_warnings': True,
            'extract_flat': 'in_playlist',
            'skip_download': True,
            'ffmpeg_location': ffmpeg_dir,
            'socket_timeout': 15,
            'extractor_retries': 2
        }
        with YoutubeDL(ydl_opts) as ydl:
            from services.secure_transport import attach_network_guard
            attach_network_guard(ydl)
            source_progress.set(url,'finding_player')
            with source_operation(lambda code:source_progress.set(url,code),retain='preview',url=url):
                info = extract_media_info(ydl, url)
            diagnostic_method(info)
            source_progress.set(url,'ready')
            media_catalog.remember(url, info)
            title = info.get('title', 'Bilinmeyen Video')
            thumbnail = info.get('thumbnail', '')
            diagnostics.record('metadata', url, 'resolved')
            return jsonify({
                "status": "success",
                "url": url,
                "title": title,
                "thumbnail": thumbnail,
                "total_bytes": media_catalog.lookup(url).get("total_bytes"),
                "duration": info.get("duration"),
                "content_scope": info.get("content_scope", "unknown"),
                "source_status": info.get("source_status", "unknown"),
                "source_available_bytes":info.get("source_available_bytes"),
                "source_declared_bytes":info.get("source_declared_bytes"),
                "is_live":bool(info.get("is_live")),
                "is_playlist": media_catalog.lookup(url).get('is_playlist', False),
                "audio_languages": media_catalog.lookup(url).get("audio_languages", []),
                "subtitle_languages": media_catalog.lookup(url).get("subtitle_languages", []),
                "video_qualities": media_catalog.lookup(url).get('video_qualities', [])
            })
    except BrowserRequired as exc:
        source_progress.set(url,'waiting_server')
        site_browser.bind_inspection(exc.token,url)
        diagnostics.record('browser', url, 'verification_required' if exc.verification else 'interaction_required')
        message=ui_message('player_moved') if exc.player_moved else str(exc)
        if exc.verification:message=ui_message('browser_verification')
        return jsonify(status='interaction_required', inspection_id=exc.token,
                       companion_candidate=not (exc.verification or exc.player_moved),
                       watch_verification=exc.verification, message=message)
    except Exception as e:
        source_progress.set(url,'error')
        diagnostics.record('metadata', url, error=e)
        from services.diagnostics import ORIGINS, error_code
        code=error_code(e)
        key='error.'+code
        if key not in message_catalog()['en']:key='media_info'
        return jsonify(status='error',message=ui_message(key),error_code=code,
                       companion_candidate=isinstance(e,NoPlayerFound) and code=='unsupported',
                       diagnosis=ORIGINS.get(code,'unknown'))


@app.post('/source/open')
def open_source_page():
    # Only an explicit click in the local UI can open the original public link.
    if not update_request_allowed() or request.headers.get('Origin')!=request.host_url.rstrip('/'):
        return jsonify(status='error',message_key='invalid_request'),403
    data=request.get_json(silent=True)
    url=data.get('url') if isinstance(data,dict) else None
    from services.security_policy import public_link
    if not public_link(url,resolve=True):
        return jsonify(status='error',message_key='error.unsafe_link'),400
    import webbrowser
    try:
        if webbrowser.open_new_tab(url):return jsonify(status='success')
    except (OSError,webbrowser.Error):
        pass
    return jsonify(status='error',message_key='diagnosis.open_failed'),409


@app.route('/diagnostics', methods=['POST'])
def diagnostics_report():
    origin = request.headers.get('Origin')
    if origin and origin.rstrip('/') != request.host_url.rstrip('/'):
        return jsonify(status='error', message='Geçersiz istek kaynağı.'), 403
    data=request.get_json(silent=True) or {}
    url=data.get('url') if isinstance(data,dict) else None
    if url is not None and (not isinstance(url,str) or len(url)>8192):return jsonify(status='error'),400
    return jsonify(status='success', **diagnostics.report(url))


@app.route('/browser-companion/focus',methods=['POST'])
def focus_companion():
    if not update_request_allowed():return jsonify(status='error',code='invalid_origin'),403
    from services.extension_bridge import extension_bridge
    data=request.get_json(silent=True)
    try:
        if not isinstance(data,dict) or not isinstance(data.get('url'),str):raise ValueError('Invalid link.')
        extension_bridge.request_focus(data['url'])
        return jsonify(status='success')
    except ValueError as exc:return jsonify(status='error',message=str(exc)),409


@app.route('/source-progress',methods=['POST'])
def source_progress_route():
    origin=request.headers.get('Origin')
    if origin and origin.rstrip('/')!=request.host_url.rstrip('/'):return jsonify(status='error'),403
    data=request.get_json(silent=True) or {}
    url=data.get('url') if isinstance(data,dict) else None
    if not isinstance(url,str) or len(url)>8192:return jsonify(status='error'),400
    return jsonify(status='success',phase=source_progress.get(url))


@app.route('/site-inspection/<action>', methods=['POST'])
def site_inspection_action(action):
    origin = request.headers.get('Origin')
    if origin and origin.rstrip('/') != request.host_url.rstrip('/'):
        return jsonify(status='error', message='Geçersiz istek kaynağı.'), 403
    data = request.get_json(silent=True)
    token = data.get('inspection_id') if isinstance(data, dict) else None
    if not isinstance(token, str) or len(token) != 32 or action not in ('show','cancel'):
        return jsonify(status='error', message='Geçersiz inceleme.'), 400
    try:
        if action == 'show': site_browser.show(token)
        else: site_browser.close(token)
        return jsonify(status='success')
    except ValueError as exc:
        return jsonify(status='error', message=str(exc)), 400


@app.route('/previews/<name>')
def media_preview(name):
    import re
    from flask import abort, send_from_directory
    if not re.fullmatch(r'[a-f0-9]{32}\.jpg',name):
        abort(404)
    return send_from_directory(download_store.path.parent/'previews',name,max_age=86400)

@app.route('/download', methods=['POST'])
def download():
    ensure_download_state()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(status='error', message='Geçersiz indirme isteği.'), 400
    urls = data.get('urls')
    destination = state['current_download_path']
    if 'profile_name' in data:
        profile = next((p for p in load_settings().get('profiles',[]) if p.get('name')==data['profile_name']),None)
        if not profile or data.get('is_playlist') or not isinstance(urls,list) or len(urls)!=1:
            return jsonify(status='error',message_key='invalid_settings'),400
        destination = profile['path']
        if not os.path.isdir(destination):
            return jsonify(status='error',message_key='folder_missing'),409
        data = dict(data, **profile)
    if destination and destination in load_settings().get('recent_folders',[]) and (not os.path.isdir(destination) or not os.access(destination,os.W_OK)):
        return jsonify(status='error',message_key='folder_missing'),409
    if not destination:
        return jsonify(status='error', message=get_i18n('err_folder', state['current_lang'])), 400
    if not isinstance(urls, list) or not urls or len(urls) > 500:
        return jsonify(status='error', message='1–500 bağlantıdan oluşan bir liste gönderin.'), 400
    from urllib.parse import urlsplit
    if any(not isinstance(url, str) or urlsplit(url).scheme not in ('http', 'https') or not urlsplit(url).hostname for url in urls):
        return jsonify(status='error', message='Yalnız geçerli http/https bağlantıları desteklenir.'), 400
    kind, quality = data.get('format'), data.get('quality')
    allowed = ('mp3', 'm4a', 'wav', 'opus') if kind == 'audio' else ('max', '8k', '4k', '1080p', '720p')
    from services.source_quality import parse_source_quality
    source = parse_source_quality(quality) if kind == 'video' else None
    if kind not in ('audio', 'video') or (quality not in allowed and not source):
        return jsonify(status='error', message='Geçersiz format veya kalite.'), 400
    if source:
        video_choices = media_catalog.lookup(urls[0]).get('video_qualities', [])
        if len(urls) != 1 or data.get('is_playlist') or quality not in [choice['value'] for choice in video_choices]:
            return jsonify(status='error', message='Bu kalite yalnız incelenen tek video için kullanılabilir. Kalite listesini yenileyin.'), 400
    if not isinstance(data.get('is_playlist', False), bool) or not isinstance(data.get('embed_subs', False), bool):
        return jsonify(status='error', message='Geçersiz indirme seçenekleri.'), 400
    if 'speed_limit' in data:
        return jsonify(status='error', message='Toplam hız sınırını Ayarlar üzerinden kaydedin.'), 400
    options = {'format': kind, 'quality': quality, 'embed_subs': data.get('embed_subs', False)}
    if 'command_id' in data:
        if not isinstance(data['command_id'],str) or not re.fullmatch('[a-f0-9]{32}', data['command_id']):
            return jsonify(status='error'),400
        options['command_id'] = data['command_id']
    if 'profile_name' in data:
        options['profile_name'] = data['profile_name']
    if 'scheduled_at' in data:
        timestamp = data['scheduled_at']
        if (type(timestamp) is not int or not time.time() < timestamp <= time.time()+366*86400
                or 'live_record_minutes' in data or type(data.get('run_late',False)) is not bool):
            return jsonify(status='error',message_key='invalid_settings'),400
        options.update(scheduled_at=timestamp,run_late=data.get('run_late',False))
    try:
        from services.track_selection import normalize_tracks
        from services.media_quality import container_option
        container=container_option(dict(data,format=kind))
        if container!='mp4':options['video_container']=container
        tracks = normalize_tracks(dict(data, format=kind))
        cached = media_catalog.lookup(urls[0])
        for field, default, choices in [('audio_language', 'auto', 'audio_languages'), ('subtitle_language', 'all', 'subtitle_languages')]:
            if tracks[field] != default and (len(urls) != 1 or data.get('is_playlist') or tracks[field] not in cached.get(choices, [])):
                raise ValueError('Dil seçimi yalnız incelenen tek videonun sunduğu diller için kullanılabilir. / Refresh the single video before selecting a language.')
        options.update(tracks)
        if cached.get('is_live') or 'live_record_minutes' in data or data.get('live_record_until') is not None:
            from services.live_recording import live_options
            if len(urls)!=1 or data.get('is_playlist') or not cached.get('is_live') or kind!='video' or container!='mp4':
                raise ValueError('Live recording requires one inspected live video and MP4 output.')
            if data.get('embed_subs'):raise ValueError('Live recording currently supports video and audio; subtitles are available for VOD downloads.')
            options.update(live_options(data))
        selected = data.get('playlist_selection')
        if data.get('is_playlist'):
            if not isinstance(selected, dict):
                raise ValueError('Önce listeden indirilecek videoları seçin.')
            entries = media_catalog.selected(selected.get('token'), selected.get('ids'), urls)
            specs = []
            seen = set()
            for entry in entries:
                if entry['url'] in seen:
                    continue
                seen.add(entry['url'])
                group = safe_playlist_name(entry.get('group'))
                specs.append(dict(entry, path=str(os.path.join(state['current_download_path'], group)) if group else state['current_download_path']))
        else:
            target = os.path.join(destination, 'Toplu_Indirmeler') if len(urls) > 1 else destination
            specs = [dict(media_catalog.lookup(url), path=target) for url in urls]
            if source:
                choice = next(item for item in video_choices if item['value'] == quality)
                sound = choice.get('language_sizes', {}).get(tracks['audio_language'])
                specs[0]['total_bytes'] = (sound or choice).get('total_bytes')
        from core.output_paths import organized_folder, output_name
        names=data.get('names',{})
        if not isinstance(names,dict) or not set(names).issubset(urls):
            raise ValueError('Geçersiz dosya adları.')
        for entry in specs:
            if entry['url'] in names and not data.get('is_playlist'):
                entry['custom_name']=output_name(names[entry['url']])
        layout = load_settings().get('folder_layout','default')
        for entry in specs:
            entry['path'] = organized_folder(entry['path'],layout,entry.get('organization',{}))
        return prepare_download(specs, options, urls)
    except (ValueError, TypeError) as exc:
        return jsonify(status='error', message=str(exc)), 400


def safe_playlist_name(title):
    import re
    if not title:
        return ''
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', title).rstrip('. ')[:120] or 'Playlist'
    if title.upper().split('.')[0] in {'CON','PRN','AUX','NUL', *('COM'+str(i) for i in range(1,10)), *('LPT'+str(i) for i in range(1,10))}:
        title = '_' + title
    return title


def start_specs(specs, options, source_urls):
    with operation_lock:
        if options.get('command_id') and download_store.accepted_command(options['command_id']):
            return jsonify(status='success'),202
        if app_updater.snapshot()['status'] == 'installing' or component_updater.snapshot()['status'] == 'downloading':
            return jsonify(status='error', message='Güncellemenin bitmesini bekleyin.'), 409
        settings = load_settings()
        download_manager.configure(settings['concurrency_mode'], settings['concurrent_downloads'], bytes_per_second(settings))
        download_manager.submit_specs(specs, options, BIN_DIR, source_urls)
    return jsonify(status='success'), 202


def prepare_download(specs, options, source_urls=()):
    duplicate_rows = []
    pairs=[(entry.get('media_key') or entry['url'],entry['url']) for entry in specs]
    matches=download_store.match_many(pairs,options)
    for entry in specs:
        match=matches.get(entry['url'])
        entry['_duplicate'] = bool(match)
        if match:
            duplicate_rows.append({key: match[key] for key in ('id','title','format','quality','path','completed_at')})
    if duplicate_rows:
        token = media_catalog.plan(specs, options, source_urls)
        return jsonify(status='duplicate', confirmation_token=token, duplicates=duplicate_rows,
                       message='Aynı format ve kalitede indirilmiş dosyalar bulundu.'), 409
    return start_specs(specs, options, source_urls)


@app.route('/download/confirm', methods=['POST'])
def confirm_download():
    ensure_download_state()
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    try:
        if data.get('action') not in ('skip', 'again', 'cancel'):
            raise ValueError('Geçersiz onay.')
        plan = media_catalog.consume_plan(data.get('token'))
        specs = plan['specs']
        if data['action'] == 'cancel':
            return jsonify(status='cancelled')
        if data['action'] == 'skip':
            specs = [entry for entry in specs if not entry.get('_duplicate')]
        if not specs:
            drafts = [entry for entry in download_store.load_drafts() if entry['url'] not in plan['source_urls']]
            download_store.save_drafts(drafts)
            return jsonify(status='skipped', message='Tüm seçilen dosyalar zaten mevcut.')
        return start_specs(specs, plan['options'], plan['source_urls'])
    except (ValueError, TypeError) as exc:
        return jsonify(status='error', message=str(exc)), 409


@app.route('/queue/resume-all', methods=['POST'])
def resume_restored_queue():
    ensure_download_state()
    try:
        with operation_lock:
            if app_updater.snapshot()['status'] == 'installing' or component_updater.snapshot()['status'] == 'downloading':
                raise ValueError('Güncellemenin bitmesini bekleyin.')
            download_manager.resume_restored()
        return jsonify(status='success')
    except ValueError as exc:
        return jsonify(status='error', message=str(exc)), 409


@app.route('/queue/recover', methods=['POST'])
def recover_queue_item():
    if not update_request_allowed():
        return jsonify(status='error', message='Geçersiz istek kaynağı.'), 403
    ensure_download_state()
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('url'), str) or data.get('action') not in ('resume', 'refresh','finalize','mkv','folder','max_quality'):
        return jsonify(status='error', message='Geçersiz kurtarma isteği.'), 400
    try:
        with operation_lock:
            if app_updater.snapshot()['status'] == 'installing' or component_updater.snapshot()['status'] == 'downloading':
                raise ValueError('Güncellemenin bitmesini bekleyin.')
            if data['action'] in ('resume','refresh'):
                download_manager.recover(data['url'], refresh=data['action'] == 'refresh')
            else:
                download_manager.recover(data['url'],action=data['action'],destination=state.get('current_download_path') if data['action']=='folder' else None)
        return jsonify(status='success')
    except ValueError as exc:
        return jsonify(status='error', message=str(exc)), 409


@app.route('/recordings/recover',methods=['POST'])
def recover_recording_parts():
    ensure_download_state()
    data=request.get_json(silent=True)
    if not isinstance(data,dict):return jsonify(status='error',message='Invalid recording recovery action.'),400
    try:
        if not isinstance(data.get('id'),str) or not re.fullmatch('[a-f0-9]{32}',data['id']):raise ValueError('Invalid recording recovery action.')
        if data.get('action')=='cancel':
            download_manager.cancel_recording_recovery(data.get('id'));return jsonify(status='success')
        if data.get('action') not in ('export','join') or not isinstance(data.get('id'),str) or not re.fullmatch('[a-f0-9]{32}',data['id']):raise ValueError('Invalid recording recovery action.')
        if not isinstance(data.get('history',False),bool) or not isinstance(data.get('acknowledge_gaps',False),bool) or not isinstance(data.get('use_selected_folder',False),bool):raise ValueError('Invalid recording recovery action.')
        with operation_lock:
            if app_updater.snapshot()['status']=='installing' or component_updater.snapshot()['status']=='downloading':raise ValueError('Güncellemenin bitmesini bekleyin.')
            token=download_manager.recover_recording(data['id'],data['action'],BIN_DIR,data.get('acknowledge_gaps',False),data.get('history',False),state.get('current_download_path') if data.get('use_selected_folder') else None)
        return jsonify(status='success',id=token),202
    except (ValueError,OSError) as error:return jsonify(status='error',message=str(error)),409


@app.route('/queue/drafts', methods=['GET','POST'])
def draft_queue():
    ensure_download_state()
    try:
        if request.method == 'GET':
            entries = download_store.load_drafts()
            managed = {job.url for job in download_manager.jobs}
            return jsonify(items=[entry for entry in entries if entry['url'] not in managed])
        data = request.get_json(silent=True)
        data = data if isinstance(data, dict) else {}
        entries = data.get('items')
        if not isinstance(entries, list) or len(entries) > 500:
            raise ValueError('Geçersiz bağlantı kuyruğu.')
        from urllib.parse import urlsplit
        clean = []
        for entry in entries:
            url = entry.get('url') if isinstance(entry, dict) else None
            if not isinstance(url, str) or urlsplit(url).scheme not in ('http','https') or not urlsplit(url).hostname:
                raise ValueError('Geçersiz bağlantı.')
            clean.append({'url': url, 'title': str(entry.get('title') or 'Video')[:1000],
                          'thumbnail': str(entry.get('thumbnail') or '')[:4000]})
            if entry.get('custom_name'):
                from core.output_paths import output_name
                clean[-1]['custom_name']=output_name(entry['custom_name'])
        download_store.save_drafts(clean)
        return jsonify(status='success')
    except Exception as exc:
        return jsonify(status='error', message=str(exc)), 400


@app.route('/playlist/preview', methods=['POST'])
def preview_playlist():
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    urls = data.get('urls')
    from urllib.parse import urlsplit
    if not isinstance(urls, list) or not 1 <= len(urls) <= 20 or any(not isinstance(url,str) or urlsplit(url).scheme not in ('http','https') or not urlsplit(url).hostname for url in urls):
        return jsonify(status='error', message='1–20 geçerli liste bağlantısı gönderin.'), 400
    try:
        token = media_catalog.preview(urls)
        return jsonify(status='checking', token=token), 202
    except ValueError as exc:
        return jsonify(status='error', message=str(exc)), 409


@app.route('/playlist/preview/<token>')
def playlist_preview_status(token):
    try:
        return jsonify(media_catalog.preview_status(token))
    except ValueError as exc:
        return jsonify(status='error', message=str(exc)), 404


@app.route('/history')
def history():
    try:
        offset = max(0, int(request.args.get('offset', 0)))
        return jsonify(download_store.history(request.args.get('q','')[:200],offset,
            kind=request.args.get('kind',''),days=int(request.args.get('days') or 0)))
    except Exception as exc:
        return jsonify(status='error', message='Geçmiş okunamadı: ' + str(exc)), 500


@app.post('/history/existing')
def existing_copies():
    if not update_request_allowed():return jsonify(status='error'),403
    data=request.get_json(silent=True)
    urls=data.get('urls') if isinstance(data,dict) else None
    if not isinstance(urls,list) or len(urls)>500 or not all(isinstance(url,str) for url in urls):
        return jsonify(status='error'),400
    from services.download_store import media_key
    pairs=[]
    for url in urls:
        try:pairs.append((media_catalog.lookup(url).get('media_key') or media_key(url),url))
        except ValueError:continue
    return jsonify(copies=download_store.match_many(pairs))


@app.post('/history/records')
def history_records():
    from datetime import datetime,timezone
    if not update_request_allowed():return jsonify(status='error'),403
    data=request.get_json(silent=True)
    if not isinstance(data,dict):return jsonify(status='error'),400
    with operation_lock:
        action=data.get('action')
        if action=='count':
            until=datetime.now(timezone.utc).isoformat()
            return jsonify(count=download_store.history(limit=0)['total'],until=until)
        if action=='clear' and isinstance(data.get('until'),str):
            return jsonify(download_store.remove_history(until=data['until']))
        ids=data.get('ids')
        if action=='remove' and isinstance(ids,list) and ids and all(isinstance(i,str) for i in ids):
            return jsonify(download_store.remove_history(set(ids)))
        if action=='undo':
            try:return jsonify(count=download_store.undo_history(data.get('token')))
            except ValueError:return jsonify(status='error'),409
    return jsonify(status='error'),400


@app.route('/history/<identity>/media')
def history_media(identity):
    from flask import abort, send_file
    record = download_store.get_history(identity)
    if record and record.get('recording_archive'):return '',404
    if not record or not record['file_exists']:
        abort(404)
    path = record['path']
    if os.path.splitext(path)[1].lower() not in ('.mp4', '.mp3', '.m4a', '.wav', '.opus', '.webm', '.mkv'):
        abort(415)
    response = send_file(path, conditional=True)
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.route('/history/action', methods=['POST'])
def history_action():
    ensure_download_state()
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    try:
        record = download_store.get_history(data.get('id'))
        if not record:
            raise ValueError('Geçmiş kaydı bulunamadı.')
        action = data.get('action')
        if record.get('recording_archive') and action=='open':raise ValueError('Invalid recording recovery action.')
        if action == 'repeat':
            options = {key: record[key] for key in ('format','quality','embed_subs','audio_language','subtitle_language')}
            if record.get('video_container','mp4')!='mp4':options['video_container']=record['video_container']
            if record.get('live_record_minutes'):options['live_record_minutes']=record['live_record_minutes']
            entry = {key: record[key] for key in ('url','title','thumbnail','media_key')}
            entry['path'] = os.path.dirname(record['path'])
            return prepare_download([entry], options)
        path = record['path']
        if not os.path.isfile(path):
            raise ValueError('Dosya taşınmış veya silinmiş. Tekrar indirebilirsiniz.')
        if action not in ('open', 'folder'):
            raise ValueError('Geçersiz geçmiş işlemi.')
        if action == 'open' and os.path.splitext(path)[1].lower() not in ('.mp4','.mp3','.m4a','.wav','.opus','.webm','.mkv'):
            raise ValueError('Bu dosya türü açılamaz.')
        if action == 'open':
            from services.media_gate import check_media_header
            check_media_header(path)
        if platform.system() == 'Windows':
            os.startfile(path if action == 'open' else os.path.dirname(path))
        else:
            subprocess.Popen(['open' if platform.system() == 'Darwin' else 'xdg-open', path if action == 'open' else os.path.dirname(path)])
        return jsonify(status='success')
    except Exception as exc:
        return jsonify(status='error', message=str(exc)), 409


@app.route('/check-components')
def get_check_components():
    return jsonify(component_status())


@app.route('/components/status')
def get_component_status():
    return jsonify(component_updater.snapshot())


@app.route('/components/check', methods=['POST'])
def check_component_updates():
    if not update_request_allowed():
        return jsonify(status='error', message='Geçersiz bileşen isteği.'), 403
    try:
        component_updater.start_check()
        return jsonify(status='success'), 202
    except ValueError as exc:
        return jsonify(status='error', message=str(exc)), 409


@app.route('/update-components', methods=['POST'])
def post_update_components():
    if not update_request_allowed():
        return jsonify(status='error', message='Geçersiz bileşen isteği.'), 403
    with operation_lock:
        if media_download_active() or app_updater.snapshot()['status'] == 'installing':
            return jsonify(status='error', message='Önce aktif indirme veya kurulum işleminin bitmesini bekleyin.'), 409
        try:
            component_updater.start_download()
            return jsonify(status='success'), 202
        except ValueError as exc:
            return jsonify(status='error', message=str(exc)), 409


@app.route('/check-app-update')
def check_app_update():
    result = check_app_update_logic(GITHUB_REPO, CURRENT_VERSION)
    return jsonify(result)


@app.route('/app-update/status')
def app_update_status():
    return jsonify(app_updater.snapshot())


@app.post('/app-update/acknowledge')
def acknowledge_app_update():
    if not update_request_allowed():
        return jsonify(status='error'), 403
    try:
        app_updater.acknowledge_notes()
    except OSError:
        return jsonify(status='error'), 500
    return jsonify(status='success')


@app.post('/app-update/background-setting')
def set_background_app_update():
    if not update_request_allowed() or installed_scope() != 'user':
        return jsonify(status='error'), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or type(data.get('enabled')) is not bool:
        return jsonify(status='error'), 400
    try:
        app_updater.set_background_enabled(data['enabled'])
    except OSError:
        return jsonify(status='error'), 500
    return jsonify(status='success')


@app.route('/app-update/download', methods=['POST'])
def download_app_update():
    if not update_request_allowed():
        return jsonify(status='error', message='Geçersiz güncelleme isteği.'), 403
    try:
        app_updater.start_download()
        return jsonify(status='success'), 202
    except ValueError as exc:
        return jsonify(status='error', message=str(exc)), 409


@app.route('/app-update/install', methods=['POST'])
def install_app_update():
    if not update_request_allowed():
        return jsonify(status='error', message='Geçersiz güncelleme isteği.'), 403
    # Require a real desktop window before executing anything; browser mode is for debugging.
    with operation_lock:
        if media_download_active() or component_updater.snapshot()['status'] == 'downloading':
            return jsonify(status='error', message='Önce aktif video indirmelerinin tamamlanmasını bekleyin.'), 409
        if not webview.windows:
            return jsonify(status='error', message='Kurulum için masaüstü uygulamasını kullanın.'), 409
        try:
            app_updater.launch()
        except (ValueError, OSError) as exc:
            return jsonify(status='error', message=str(exc)), 409
        timer = threading.Timer(1.0, webview.windows[0].destroy)
        timer.daemon = True
        timer.start()
        return jsonify(status='success')


def update_request_allowed():
    # Reject cross-site form posts to endpoints that download or execute installers.
    origin = request.headers.get('Origin')
    return (request.is_json and request.headers.get('Sec-Fetch-Site') != 'cross-site'
            and (not origin or origin == request.host_url.rstrip('/')))

@app.route('/browser-companion/status',methods=['POST'])
def browser_companion_status():
    if not update_request_allowed():return jsonify(status='error',code='invalid_origin'),403
    from services.companion_setup import status
    try:return jsonify(status='success',**status())
    except (OSError,ValueError,KeyError):return jsonify(status='error',code='package_incomplete'),503

@app.route('/browser-companion/action',methods=['POST'])
def browser_companion_action():
    if not update_request_allowed():return jsonify(status='error',code='invalid_origin'),403
    from services import companion_setup
    data=request.get_json(silent=True) or {}
    if not isinstance(data,dict):return jsonify(status='error',code='invalid_request'),400
    try:
        action=data.get('action');browser=data.get('browser')
        if action=='prepare':result=companion_setup.prepare(browser,data.get('consent'))
        elif action=='repair':
            with operation_lock:
                if media_download_active():return jsonify(status='error',code='busy'),409
                result=companion_setup.repair()
        elif action=='browser':companion_setup.open_browser(browser);result=companion_setup.status()
        elif action=='folder':companion_setup.open_folder();result=companion_setup.status()
        else:raise ValueError('invalid_action')
        return jsonify(status='success',**result)
    except ValueError as error:
        return jsonify(status='error',code=str(error) if str(error) in {'invalid_browser','consent_required','browser_missing','package_incomplete','manifest_conflict','prepare_first','invalid_action','busy','manual_setup','repair_failed'} else 'setup_failed'),400
    except (OSError,ImportError):return jsonify(status='error',code='setup_failed'),500

if __name__ == '__main__':
    app.run(host='127.0.0.1', debug=False, use_reloader=False)
