import sys
import os


def _preload_media():
    # Only imports: no source is opened and no HTTP request is made. Preparing
    # this while WebView initializes avoids moving startup work to the first click.
    try:
        import services.site_resolver
    except ImportError:
        pass  # History/settings stay usable; source inspection reports the error.

# app.py'den Flask uygulamamızı içe aktarıyoruz

def start_window():
    # Claim the desktop instance before importing app (which creates queue/store
    # objects) or starting a browser bridge. A duplicate must not touch that state.
    from services.app_lifecycle import SingleInstance, lifecycle_text, native_notice
    instance = SingleInstance()
    if not instance.acquire():
        native_notice(lifecycle_text()['alreadyRunning'])
        return False
    try:
        return _start_window()
    finally:
        instance.close()


def _start_window():
    import webview
    from concurrent.futures import ThreadPoolExecutor
    from services.notification_service import notification_icon_path
    webview.settings['ALLOW_DOWNLOADS']=False
    webview.settings['IGNORE_SSL_ERRORS']=False
    webview.settings['ALLOW_FILE_URLS']=False

    # Only native window creation runs ahead. Requests, exposed commands and
    # shutdown all wait for the same initialized manager and durable state.
    def dispatch(environ, start_response):
        return ready.result().app(environ, start_response)

    window = webview.create_window(
        'Vidyum', dispatch, width=900, height=750, resizable=True,
        maximized=True, min_size=(600, 500), background_color='#060914'
    )

    def arm_queue_action(action):
        return ready.result().power.arm(action)

    def poll_queue_action(visible):
        desktop = ready.result()
        with desktop.lock:
            return desktop.power.poll(visible is True)

    def on_closing():
        if ready.exception() is not None:
            return True
        return ready.result().shutdown.on_closing()

    def protect_ui():
        from services.browser_security import protect_main_window
        try:
            if ready.exception() is not None:
                window.destroy()
                return
            protect_main_window(window)
        except Exception:
            window.destroy()

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='desktop-start') as startup:
        def prepare_after_window():
            window.events.before_show.wait(2)
            return _prepare_desktop(window)

        ready = startup.submit(prepare_after_window)
        # Retire the one-shot worker as soon as startup finishes.
        startup.shutdown(wait=False)
        window.expose(arm_queue_action, poll_queue_action)
        window.events.closing += on_closing
        window.events.loaded += protect_ui
        try:
            webview.start(icon=str(notification_icon_path()))
        finally:
            shutdown = ready.result().shutdown
            shutdown.manager.close()
            shutdown.cleanup()


def _prepare_desktop(window):
    from app import app, download_manager, ensure_download_state
    from services.site_browser import site_browser
    from services.extension_bridge import extension_bridge
    from services.app_lifecycle import ShutdownController
    from app import media_catalog, operation_lock, app_updater, component_updater
    from services.queue_power import QueuePower
    from services.ui_messages import message
    import threading

    def pending_confirmation():
        return (bool(media_catalog.pending_confirmation() or extension_bridge.jobs or extension_bridge.pending_command)
                or app_updater.snapshot()['status'] == 'installing'
                or component_updater.snapshot()['status'] == 'downloading')

    power = QueuePower(download_manager, pending_confirmation,
                       lambda action:window.create_confirmation_dialog('Vidyum', message('power.'+action)))

    def cleanup():
        site_browser.close_all()
        extension_bridge.close()

    try:
        if getattr(sys, 'frozen', False):
            from services.companion_setup import sync_installed
            sync_installed()
        extension_bridge.start()
    except OSError:
        pass
    site_browser.enabled = True
    ensure_download_state()
    threading.Thread(target=_preload_media, daemon=True, name='media-preload').start()
    from types import SimpleNamespace
    return SimpleNamespace(app=app, power=power, lock=operation_lock,
                           shutdown=ShutdownController(window, download_manager, cleanup))


if __name__ == '__main__':
    # freeze support
    import multiprocessing
    multiprocessing.freeze_support()
    
    if sys.argv[1:] == ['--sync-companion']:
        if getattr(sys, 'frozen', False):
            from services.companion_setup import sync_installed
            sys.exit(int(sync_installed() == 'retry'))
    elif sys.argv[1:] == ['--background-update']:
        plan = os.environ.get('VIDYUM_UPDATE_PLAN')
        if plan and getattr(sys, 'frozen', False):
            from antigravity_config import GITHUB_REPO, CURRENT_VERSION
            from services.app_update_service import AppUpdater
            AppUpdater(GITHUB_REPO, CURRENT_VERSION).prepare_background(plan)
    else:
        start_window()

