"""Linux service controls used only inside an exclusive component transaction."""

import configparser
import json
import os
from pathlib import Path
import pwd
import socket
import stat
import struct
import subprocess
import time

from .manifest import require, unique_object
from .readiness import check_klipper, check_trial_job

SERVICES = ('k2-klipper', 'k2-camera', 'k2-touchscreen-backend', 'k2-touchscreen')
JOBS = 'k2-moonraker'
DATA = Path('/mnt/UDISK/.k2-unlocked/printer_data')
CAMERA = DATA / 'config/k2-unlocked-services/camera.cfg'
SCREEN = Path('/run/k2-unlocked/touchscreen/screen.sock')
PROC = Path('/proc')


class CameraPolicyError(ValueError):
    """A live listener failed its authentication check. Do not wait for readiness."""


def _rc(name, action):
    try:
        result = subprocess.run(['/sbin/rc-service', name, action], timeout=30,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(f'Cannot verify {name} {action}') from None
    return result.returncode


def _ensure(name, running):
    # OpenRC status 3 means stopped. A crashed trial (32) still needs a stop.
    expected, action = (0, 'start') if running else (3, 'stop')
    state = _rc(name, 'status')
    require(state in (0, 3) or (state == 32 and not running), f'Unknown service state for {name}')
    if state != expected:
        require(_rc(name, action) == 0 and _rc(name, 'status') == expected,
                f'Could not {action} {name}')


def _blocked():
    require(_rc(JOBS, 'status') == 3, 'Could not confirm print submissions are blocked')


def _process(account, entry):
    uid = pwd.getpwnam(account).pw_uid
    matches = []
    for proc in PROC.glob('[0-9]*'):
        try:
            if proc.stat().st_uid != uid:
                continue
            if entry.suffix == '.py':
                args = (proc / 'cmdline').read_bytes().split(b'\0')
                script = next((p for p in args[1:] if not p.startswith(b'-')), b'')
                path = Path(os.fsdecode(script))
                if not path.is_absolute() or path.name != entry.name:
                    continue
            else:
                path = proc / 'exe'
            if path.samefile(entry):
                matches.append(proc)
        except (FileNotFoundError, ProcessLookupError):
            continue
    require(len(matches) == 1, f'Cannot confirm the active {entry.name} process')
    return matches[0]


def _camera_endpoint():
    config = configparser.ConfigParser(interpolation=None)
    fd = os.open(CAMERA, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_size <= 8192, 'Invalid camera configuration')
        config.read_string(os.read(fd, 8193).decode())
    finally:
        os.close(fd)
    return config['camera'].get('rtsp_listen', '127.0.0.1:8554')


def _camera_policy(proc, current):
    args = (proc / 'cmdline').read_bytes().split(b'\0')
    require(args[1:3] == [b'-c', bytes(CAMERA)], 'Unexpected camera settings path')
    endpoint = _camera_endpoint()
    if not endpoint:
        return '', None
    # Verify the running service's credential location and permissions, never its contents.
    entries = (proc / 'environ').read_bytes().split(b'\0')
    keys = [item.split(b'=', 1)[1] for item in entries if item.startswith(b'K2_CAMERA_RTSP_PASSWORD_FILE=')]
    require(len(keys) == 1, 'Camera password protection must be configured')
    path = Path(os.fsdecode(keys[0]))
    require(path.is_absolute(), 'Expected an absolute camera password path')
    info = path.lstat()
    account = pwd.getpwnam('camera')
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and not path.resolve().is_relative_to(DATA.resolve())
            and not path.resolve().is_relative_to(current.parent.resolve())
            and info.st_uid in (0, account.pw_uid) and not info.st_mode & 0o027
            and (not info.st_mode & 0o040 or info.st_gid == account.pw_gid),
            'Camera password file must be private and outside shared or updated files')
    return endpoint, (info.st_dev, info.st_ino)


def _require_auth(endpoint):
    if not endpoint:
        return
    host, _, port = endpoint.partition(':')
    require(host in ('0.0.0.0', '127.0.0.1') and port.isdecimal() and 1 <= int(port) <= 65535,
            'Cannot verify this RTSP listener through loopback')
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        client.settimeout(2)
        client.connect(('127.0.0.1', int(port)))
        client.sendall(b'OPTIONS * RTSP/1.0\r\nCSeq: 1\r\n\r\n')
        response = client.recv(1024)
    if not response.startswith(b'RTSP/1.0 401 '):
        raise CameraPolicyError('RTSP must require authentication')


def _runtime(current):
    try:
        _process('klipper', current / 'klipper/klippy/klippy.py')
        _process('touchscreen', current / 'touchscreen/backend/service.py')
        _process('touchscreen', current / 'touchscreen/k2-unlocked-screen')
        require(SCREEN.is_socket(), 'Touchscreen backend is unavailable')
        camera = _process('camera', current / 'camera/k2-camera')
        policy = _camera_policy(camera, current)
        _require_auth(policy[0])
        return policy
    except (OSError, KeyError, configparser.Error, UnicodeError):
        raise ValueError('Could not verify running components and camera protection') from None


def _check_screen_state(state, *, connected):
    require(isinstance(state, dict) and isinstance(state.get('bed_screws'), dict)
            and state['bed_screws'].get('active') is False and state.get('operations') == []
            and state.get('operation', True) is None and state.get('manual_load') is None
            and not state.get('hardware_stage') and not state.get('klipper_restarting')
            and not (state.get('platform') or {}).get('starting_file')
            and not state.get('filament_activity'), 'Finish local operations before updating')
    if connected:
        require(state.get('connected') is True and state.get('stream') is True and not state.get('error'),
                'Wait for touchscreen connection')


def check_screen(*, connected):
    """Read a fresh snapshot. Never send a view change or acquire UI ownership."""
    try:
        with socket.socket(socket.AF_UNIX) as channel:
            channel.settimeout(3)
            channel.connect(str(SCREEN))
            raw = channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
            require(struct.unpack('3i', raw)[1] == pwd.getpwnam('touchscreen').pw_uid,
                    'Unexpected touchscreen peer')
            with channel.makefile('rb') as source:
                line = source.readline(4 * 1024 * 1024)
        require(line.endswith(b'\n'), 'Missing touchscreen status')
        _check_screen_state(json.loads(line, object_pairs_hook=unique_object), connected=connected)
    except (OSError, AttributeError, KeyError, UnicodeError, RecursionError, json.JSONDecodeError):
        raise ValueError('Could not verify local operations') from None


class Printer:
    def __init__(self, current: Path):
        self.current = current
        self.policy = None

    def _check(self):
        for service in SERVICES:
            require(_rc(service, 'status') == 0, f'{service} is unavailable')
        policy = _runtime(self.current)
        check_klipper()
        return policy

    def preflight(self):
        require(_rc(JOBS, 'status') == 0, 'Moonraker is unavailable')
        self.policy = self._check()

    def check_local(self, *, connected):
        check_screen(connected=connected)

    def stop(self):
        require(self.policy is not None, 'Check printer readiness first')
        self.check_local(connected=True)
        _ensure(JOBS, False)
        check_klipper()
        self.check_local(connected=False)
        for service in reversed(SERVICES):
            if service == 'k2-klipper':
                _blocked()
                check_klipper()
            _ensure(service, False)
        _blocked()

    def recover_stop(self):
        """Undo a partial stop before a switch. Never interrupt a running print."""
        for service in SERVICES:
            _ensure(service, True)
        self.resume()

    def stop_failed(self):
        """A failed trial may have no Klipper socket. Jobs must still be blocked."""
        _blocked()
        check_trial_job()
        for service in reversed(SERVICES):
            _ensure(service, False)
        _blocked()

    def start(self):
        _blocked()
        for service in SERVICES:
            _ensure(service, True)
        _blocked()

    def health(self):
        deadline = time.monotonic() + 90
        while True:
            _blocked()
            try:
                policy = self._check()
            except CameraPolicyError:
                _ensure('k2-camera', False)
                raise
            except ValueError as error:
                if time.monotonic() >= deadline:
                    raise ValueError(f'Component startup failed. {error}') from None
                time.sleep(2)
                continue
            require(self.policy is None or policy == self.policy, 'Camera access policy changed')
            _blocked()
            return

    def resume(self):
        _ensure(JOBS, True)
