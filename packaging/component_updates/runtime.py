"""OpenRC entry points installed outside the replaceable component directories."""

import hashlib
import os
from pathlib import Path
import pwd
import re
import stat
import time

from . import bundles, coordination, feed, generations, server
from .activation import Activation
from .client import Client
from .manifest import require
from .printer import Printer, SERVICES, JOBS, _process, _rc
from .supervisor import Supervisor, maintenance

MOUNT = Path('/mnt/UDISK')
DATA_ROOT = MOUNT / '.k2-unlocked/system/unhinged'
ROOT = Path('/usr/lib/k2-unhinged/components')
MCP = Path('/usr/sbin/k2-mcp')
MCP_PIN = Path('/etc/k2-unhinged/mcp-binary.sha256')
MCP_REQUIRED = Path('/etc/k2-unhinged/components-require-mcp')
KEY = Path('/etc/k2-unhinged/components.pub')


def _directory(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and not info.st_uid and not info.st_mode & 0o022,
            'Unsafe updater directory')
    return info


def verify_run():
    for path in (Path('/run'), server.SOCKET.parent):
        _directory(path)
        require(path.resolve() == path, 'Unexpected runtime directory')


def verify_runtime(directory):
    for name in bundles.NATIVE['camera']:
        path = directory / 'camera' / name
        require(path.is_file() and path.stat().st_mode & 0o111,
                'Enrolled camera requires both managed snapshot helpers')


def verify_storage():
    require(os.geteuid() == 0 and os.path.ismount(MOUNT), 'Expected privileged printer storage')
    device = Path('/dev/mmcblk0p14').stat()
    require(stat.S_ISBLK(device.st_mode) and MOUNT.stat().st_dev == device.st_rdev,
            'Unexpected printer storage device')
    verify_run()
    for directory in (MOUNT, MOUNT / '.k2-unlocked', DATA_ROOT.parent, DATA_ROOT, DATA_ROOT / 'state'):
        require(_directory(directory).st_dev == device.st_rdev, 'Unexpected updater data mount')
    require(not os.statvfs(DATA_ROOT).f_flag & os.ST_RDONLY, 'Read-only updater data storage')
    require(not any(os.path.lexists(DATA_ROOT / name) for name in ('current', 'releases', '.managed')),
            'Migrate the previous layout offline before enabling component updates')
    for path in (Path('/usr'), Path('/usr/lib'), ROOT.parent, ROOT, ROOT / 'releases', ROOT / '.managed'):
        require(_directory(path).st_dev == Path('/').stat().st_dev, 'Unexpected runtime mount')
    require(not os.statvfs(ROOT).f_flag & (os.ST_NOEXEC | os.ST_RDONLY), 'Runtime storage unavailable')
    _directory(KEY.parent)
    info = KEY.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_uid
            and info.st_gid == 0 and stat.S_IMODE(info.st_mode) == 0o644, 'Unsafe updater public key')


def _mcp_present():
    evidence = (MCP, MCP_PIN, coordination.MARKER, coordination.LOCK, Path('/etc/init.d/k2-mcp'),
                Path('/run/openrc/started/k2-mcp'), coordination.CONTROL, coordination.LOCK.parent / 'mcp-http')
    if any(os.path.lexists(path) for path in evidence):
        return True
    # Never permit an already-running daemon without coordination, even
    # when the service files were removed after launch.
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            if (proc / 'comm').read_bytes().strip() == b'k2-mcp':
                return True
        except (ProcessLookupError, FileNotFoundError):
            continue
    return False


def installed_gate():
    if not os.path.lexists(MCP_REQUIRED):
        require(not _mcp_present(), 'Uncoordinated MCP installation')
        return None
    gate = coordination.MCPGate()
    gate.validate()
    _directory(MCP.parent)
    for path in (MCP_REQUIRED, MCP_PIN):
        with generations.open_regular(path) as source:
            gate.check_file(source.fileno(), path)
            if path == MCP_REQUIRED:
                require(source.read(3) == b'1\n', 'Incorrect joint enrollment marker')
            else:
                pin = source.read(66)
    with generations.open_regular(MCP) as source:
        info = os.fstat(source.fileno())
        require(info.st_gid == gate.group and stat.S_IMODE(info.st_mode) == 0o755
                and pin == hashlib.file_digest(source, 'sha256').hexdigest().encode() + b'\n',
                'MCP binary does not match enrollment')
    return gate


def verify_platform(client):
    require(not os.path.lexists('/etc/apk/k2-unlocked.repositories')
            and not os.path.lexists('/etc/k2-unlocked/automatic-packages'),
            'Disable upstream feeds and automatic package installation before enrollment.')
    model = Path('/proc/device-tree/compatible').read_bytes().split(b'\0')
    require(b'creality,k2plus' in model, 'Expected a K2 Plus')
    platform = re.findall(r'^K2_PLATFORM_VERSION="?([0-9.]+)"?$', Path('/usr/lib/os-release').read_text(), re.M)
    require(platform == [client._installed()['target']['platform']], 'Installed Platform changed')


class ManagedPrinter(Printer):
    def __init__(self, current, client, *, gate=None):
        super().__init__(current)
        self.client = client
        self.manager = None
        self.gate = gate

    def progress(self, text):
        if self.manager:
            self.manager.progress(text)

    def preflight(self):
        self.progress('Checking printer')
        verify_storage()
        verify_platform(self.client)
        require(bool(installed_gate()) == bool(self.gate), 'MCP enrollment changed')
        self.check_local(connected=True)
        super().preflight()
        self.gateway_ready()

    def gateway_ready(self):
        if not self.gate:
            return
        try:
            require(_rc('k2-mcp', 'status') == 0, 'MCP service unavailable')
            _process('k2-mcp', MCP)
            coordination.check_gateway()
        except (OSError, KeyError, ValueError):
            raise coordination.NotReady('Wait for the local gateway to become ready') from None

    def stop(self):
        self.progress('Pausing services')
        super().stop()

    def start(self):
        self.progress('Starting components')
        if self.manager:
            self.manager.screen_connected.clear()
        super().start()

    def health(self):
        self.progress('Checking components')
        super().health()
        self.gateway_ready()
        # A running renderer alone cannot offer rollback. Require the new backend to reconnect.
        if self.manager:
            require(self.manager.screen_connected.wait(15), 'Touchscreen updater did not reconnect')

    def stop_failed(self):
        self.progress('Restoring previous version')
        super().stop_failed()


def _recover(client, activation, action):
    while True:
        try:
            with maintenance():
                verify_platform(client)
                if action == 'boot':
                    for service in (*SERVICES, JOBS, 'k2-mcp'):
                        require(not os.path.lexists('/run/openrc/started/' + service),
                                'Early recovery requires stopped services')
                    activation.recover(offline=True, allow_ready=False)
                    return
                if activation.gate and activation.status()['phase'] == 'idle':
                    # A live wizard or print may outlast a supervisor restart.
                    # Do not seize the lock or disrupt clients in this case.
                    activation.runtime.gateway_ready()
                activation.recover()
                return
        except coordination.NotReady:
            if action != 'serve' or activation.status()['phase'] != 'idle':
                raise
            # Do not exhaust OpenRC's bounded respawn count. Release the
            # package lock while waiting for an existing operation to finish.
            time.sleep(5)


def main(action):
    require(action in ('boot', 'serve'), 'Expected boot or serve')
    # With web selection disabled, Data Layout can finish before /run/k2-unlocked exists.
    # Only create the missing directory. verify_storage rejects unsafe existing paths.
    if action == 'boot' and os.geteuid() == 0:
        _directory(server.SOCKET.parent.parent)
        server.SOCKET.parent.mkdir(mode=0o755, exist_ok=True)
    verify_storage()
    state = DATA_ROOT / 'state'
    client = Client(KEY, state / 'inventory.json', state, feed.github)
    gate = installed_gate()
    printer = ManagedPrinter(ROOT / 'current', client, gate=gate)
    activation = Activation(client, ROOT, printer, gate=gate, require_gateway=bool(gate),
                            verify_runtime=verify_runtime)
    _recover(client, activation, action)
    if action == 'boot':
        return
    manager = Supervisor(activation)
    printer.manager = manager
    user = pwd.getpwnam('touchscreen')
    server.serve(server.SOCKET, manager, user.pw_uid, user.pw_gid)
