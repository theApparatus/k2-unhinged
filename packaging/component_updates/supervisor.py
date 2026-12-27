"""Own the update job outside the touchscreen, including while it restarts."""

import fcntl
import os
from pathlib import Path
import secrets
import stat
import threading
import time
from contextlib import contextmanager

from .activation import TrialRestored
from .feed import ReleaseUnavailable
from .manifest import DIGEST, fields, matches, require
from .watch import Watcher

MAINTENANCE = Path('/run/k2-unlocked/packages')
METHODS = ('components.status', 'components.check', 'components.install', 'components.rollback')


@contextmanager
def maintenance(path=MAINTENANCE):
    """Use the same advisory lock as K2 System package and firmware transactions."""
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
            and not info.st_mode & 0o022, 'Unsafe maintenance directory')
    fd = os.open(path / 'lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.geteuid()
                and not info.st_mode & 0o077, 'Unsafe maintenance lock')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another maintenance operation is active.') from None
        yield
    finally:
        os.close(fd)


def error_text(error):
    # Only present intentional messages. Never forward command output or paths.
    if type(error) in (ValueError, ReleaseUnavailable, TrialRestored):
        return str(error)[:256]
    return 'Component update interrupted. Check the printer and storage.'


class Supervisor:
    def __init__(self, activation, lock=maintenance):
        self.activation = activation
        self.client = activation.client
        self.lock = lock
        self.watcher = Watcher(self.client)
        self.guard = threading.RLock()
        self.job = threading.Lock()
        self.stage = ''
        self.message = ''  # The last job result.
        self.check_error = ''
        self.token = secrets.token_hex(32)
        self.installed = activation.status()
        self.worker = None
        self.screen_connected = threading.Event()

    def progress(self, text):
        with self.guard:
            self.stage = text

    def status(self):
        with self.guard:
            info, offer = self.installed, self.watcher.offer
            ready = not self.stage and info['phase'] == 'idle'
            # A check error is temporary. It never hides a running or blocked job.
            message = self.message if self.stage else self.check_error or self.message
            state = dict(installed_version=info['version'], component_versions=info['component_versions'],
                         message=message, stage=self.stage)
            if ready:
                state['token'] = self.token
                if info['previous']:
                    state.update(rollback_id=info['previous'], rollback_version=info['previous_version'])
                if offer and offer.manifest['issued'] <= time.time() < offer.manifest['expires']:
                    state['offer'] = offer.summary()
            return state

    def check(self, manual=False):
        if not self.job.acquire(blocking=False):
            require(not manual, 'An update or check is already running.')
            return
        try:
            require(self.installed['phase'] == 'idle', 'Recover the interrupted update first.')
            if self.watcher.schedule.due(time.monotonic(), manual):
                self.watcher.poll(manual=manual)
                self.check_error = ''
            if manual:
                self.message = ''
            return self.status()
        except (ValueError, OSError) as error:
            self.check_error = error_text(error)
            raise
        finally:
            self.job.release()

    def scheduled(self, stop):
        while not stop.wait(max(1, self.watcher.schedule.next_check - time.monotonic())):
            try:
                self.check()
            except (ValueError, OSError):
                # The watcher sets the next deadline. Status exposes the reason.
                continue

    def request(self, method, params):
        require(method in METHODS, 'Unknown component action')
        if method in METHODS[:2]:
            fields(params, ())
            if method == 'components.status':
                self.screen_connected.set()
                return self.status()
            return self.check(manual=True)
        fields(params, ('confirmed', 'release_id', 'token'))
        require(params['confirmed'] is True and matches(params['release_id'], DIGEST),
                'Confirm the selected version on the touchscreen.')
        require(self.job.acquire(blocking=False), 'Another update or check is running.')
        try:
            with self.guard:
                return self._begin(method, params)
        except Exception:
            self.job.release()
            raise

    def _begin(self, method, params):
        rollback = method == 'components.rollback'
        state = self.status()
        expected = state.get('rollback_id') if rollback else state.get('offer', {}).get('release_id')
        require(params['release_id'] == expected and params['token'] == self.token,
                'The selection changed. Review the current version.')
        self.token = secrets.token_hex(32)
        self.message = self.check_error = ''
        self.stage = 'Checking printer'
        self.worker = threading.Thread(target=self._change, args=(rollback, expected), daemon=False)
        try:
            self.worker.start()
        except RuntimeError:
            self.stage = ''
            raise
        return self.status()

    def _change(self, rollback, release_id):
        try:
            with self.lock():
                self.activation.runtime.preflight()
                if rollback:
                    self.progress('Verifying previous version')
                    self.activation.rollback(release_id)
                    result = 'Previous version restored.'
                else:
                    self.progress('Downloading components')
                    self.client.stage(release_id)
                    self.progress('Verifying components')
                    self.activation.install(release_id)
                    result = 'Component update installed.'
        except Exception as error:
            result = error_text(error)
        try:
            self._finish(result)
        finally:
            self.job.release()

    def _finish(self, result):
        try:
            installed = self.activation.status()
            require(installed['phase'] == 'idle', 'Incomplete component operation')
        except Exception:
            with self.guard:
                self.installed = dict(self.installed, phase='blocked')
                self.stage = 'Recovery needed'
                self.message = 'Component recovery incomplete. Do not print.'
            return
        with self.guard:
            self.installed = installed
            self.stage = ''
            self.message = result
            self.watcher.offer = None
            self.watcher.schedule.checked(time.monotonic(), None)
