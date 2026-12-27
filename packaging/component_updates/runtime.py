"""OpenRC entry points installed outside the replaceable component directories."""

import os
from pathlib import Path
import pwd
import re
import stat

from . import feed, server
from .activation import Activation
from .client import Client
from .manifest import require
from .printer import Printer, SERVICES, JOBS
from .supervisor import Supervisor, maintenance

MOUNT = Path('/mnt/UDISK')
ROOT = MOUNT / '.k2-unlocked/system/unhinged'
KEY = Path('/etc/k2-unhinged/components.pub')


def verify_storage():
    require(os.geteuid() == 0 and os.path.ismount(MOUNT), 'Expected privileged printer storage')
    device = Path('/dev/mmcblk0p14').stat()
    require(stat.S_ISBLK(device.st_mode) and MOUNT.stat().st_dev == device.st_rdev,
            'Unexpected printer storage device')
    require(not os.statvfs(ROOT).f_flag & (os.ST_NOEXEC | os.ST_RDONLY), 'Runtime storage unavailable')
    for directory in (MOUNT / '.k2-unlocked', ROOT.parent, ROOT, ROOT / 'state', KEY.parent, server.SOCKET.parent):
        info = directory.lstat()
        require(stat.S_ISDIR(info.st_mode) and not info.st_uid and not info.st_mode & 0o022,
                'Unsafe updater directory')
    info = KEY.lstat()
    require(stat.S_ISREG(info.st_mode) and not info.st_uid and not info.st_mode & 0o022,
            'Unsafe updater public key')


def verify_platform(client):
    require(not os.path.lexists('/etc/apk/k2-unlocked.repositories')
            and not os.path.lexists('/etc/k2-unlocked/automatic-packages'),
            'Disable upstream feeds and automatic package installation before enrollment.')
    model = Path('/proc/device-tree/compatible').read_bytes().split(b'\0')
    require(b'creality,k2plus' in model, 'Expected a K2 Plus')
    platform = re.findall(r'^K2_PLATFORM_VERSION="?([0-9.]+)"?$', Path('/usr/lib/os-release').read_text(), re.M)
    require(platform == [client._installed()['target']['platform']], 'Installed Platform changed')


class ManagedPrinter(Printer):
    def __init__(self, current, client):
        super().__init__(current)
        self.client = client
        self.manager = None

    def progress(self, text):
        if self.manager:
            self.manager.progress(text)

    def preflight(self):
        self.progress('Checking printer')
        verify_storage()
        verify_platform(self.client)
        super().preflight()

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
        # A running renderer alone cannot offer rollback. Require the new backend to reconnect.
        if self.manager:
            require(self.manager.screen_connected.wait(15), 'Touchscreen updater did not reconnect')

    def stop_failed(self):
        self.progress('Restoring previous version')
        super().stop_failed()


def main(action):
    require(action in ('boot', 'serve'), 'Expected boot or serve')
    # With web selection disabled, Data Layout can finish before /run/k2-unlocked exists.
    # Only create the missing directory. verify_storage rejects unsafe existing paths.
    if action == 'boot' and os.geteuid() == 0:
        server.SOCKET.parent.mkdir(mode=0o755, exist_ok=True)
    verify_storage()
    state = ROOT / 'state'
    client = Client(KEY, state / 'inventory.json', state, feed.github)
    printer = ManagedPrinter(ROOT / 'current', client)
    activation = Activation(client, ROOT, printer)
    with maintenance():
        if action == 'boot':
            for service in (*SERVICES, JOBS):
                require(not os.path.lexists('/run/openrc/started/' + service),
                        'Early recovery requires stopped services')
            activation.recover(offline=True)
            return
        activation.recover()
        verify_platform(client)
    manager = Supervisor(activation)
    printer.manager = manager
    user = pwd.getpwnam('touchscreen')
    server.serve(server.SOCKET, manager, user.pw_uid, user.pw_gid)
