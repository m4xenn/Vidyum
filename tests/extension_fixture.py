"""Wait for the test native port, not just Chromium's worker-created event."""
import time
from playwright.sync_api import Error


def companion_worker(context,identity,timeout=20):
    prefix=f'chrome-extension://{identity}/'
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        for worker in context.service_workers:
            if worker.url.startswith(prefix):
                try:
                    if worker.evaluate("typeof globalThis.receive==='function'"):
                        return worker
                except Error:
                    if worker in context.service_workers:
                        raise
        context.pages[0].wait_for_timeout(100)
    details=[(w.url,w.evaluate("({runtime:!!globalThis.chrome?.runtime,port:typeof globalThis.receive,poll:typeof poll})")) for w in context.service_workers]
    raise AssertionError(f'No ready test companion at {prefix}: {details}')
