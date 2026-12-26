"""A session-only, cancellable completion action for the desktop window."""
import os
from pathlib import Path
import subprocess
import time


def perform_action(action):
    if action == 'sleep':
        import ctypes
        if not ctypes.windll.powrprof.SetSuspendState(False, False, False):
            raise OSError('Sleep unavailable')
    elif action == 'shutdown':
        executable = Path(os.environ['SystemRoot']) / 'System32/shutdown.exe'
        subprocess.run([str(executable), '/s', '/t', '0'], check=True, timeout=5,
                       creationflags=subprocess.CREATE_NO_WINDOW)


class QueuePower:
    def __init__(self, manager, pending, confirm, clock=time.monotonic, perform=perform_action):
        self.manager = manager
        self.pending = pending
        self.confirm = confirm
        self.clock = clock
        self.perform = perform
        self.action = None
        self.deadline = None
        self.ids = ()

    def cancel(self):
        self.action = self.deadline = None
        self.ids = ()
        return None

    def eligible(self):
        jobs = self.manager.jobs
        return (jobs and not self.manager.closed.is_set() and not self.manager.storage_error
                and not self.pending() and not any(op['data']['status'] in ('queued','running')
                                                   for op in self.manager.recording_operations.values())
                and all(not j.is_live and 'live_record_minutes' not in j.options
                        and j.status in ('queued','starting','downloading','converting','finished')
                        and not j.retry_count for j in jobs))

    def arm(self, action):
        with self.manager.lock:
            self.cancel()
            if action not in ('sleep','shutdown') or not self.eligible() or not self.manager.busy():
                return False
            ids = frozenset(j.id for j in self.manager.jobs)
        if not self.confirm(action):
            return False
        with self.manager.lock:
            if not self.eligible() or ids != frozenset(j.id for j in self.manager.jobs):
                return False
            self.ids, self.action = ids, action
            return True

    def poll(self, visible):
        with self.manager.lock:
            if not self.action or not self.eligible() or self.ids != frozenset(j.id for j in self.manager.jobs):
                return self.cancel()
            if not all(j.status == 'finished' and j.workflow.get('published') and j.workflow.get('validated')
                       and j.future is None for j in self.manager.jobs):
                return {'action':self.action}
            if not visible:
                return self.cancel()
            if self.deadline is None:
                self.manager._persist(required=True)
                self.deadline = self.clock()+30
            remaining = self.deadline-self.clock()
            if remaining > 0:
                return {'action':self.action,'remaining':min(30,int(remaining)+1)}
            action = self.action
            self.cancel()
            if remaining >= -2:
                self.perform(action)
