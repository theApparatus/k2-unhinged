"""Coordinate MCP admission with the system-owned runtime switch, including crash recovery."""

import ast
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import pwd
import socket
import stat
import struct

from .generations import open_regular
from .manifest import decode, require

MARKER = Path('/etc/k2-unhinged/mcp-coordinated')
LOCK = Path('/run/k2-unlocked/mcp-maintenance.lock')
CONTROL = LOCK.parent / 'mcp-control/control.sock'
READY = b'ready\n'


class NotReady(ValueError):
    """A temporary local operation or outstanding gateway request."""


def compatible(directory):
    """Check the declared protocol on a verified, inactive tree. Never import a candidate."""
    backend = directory / 'touchscreen/backend'
    for name in ('control_actions.py', 'mcp_pairing.py', 'control_gateway.py'):
        require((backend / name).is_file(), 'Missing MCP gateway module')
        with open_regular(backend / name) as stream:
            data = stream.read((1 << 20) + 1)
            require(0 < len(data) <= 1 << 20, 'Missing or oversized MCP gateway module')
    try:
        program = ast.parse(data)
    except (SyntaxError, ValueError, RecursionError):
        raise ValueError('Invalid MCP gateway module') from None
    versions = [s.value.value for s in program.body if isinstance(s, ast.Assign)
                and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name)
                and s.targets[0].id == 'MCP_GATEWAY_VERSION' and isinstance(s.value, ast.Constant)]
    require(versions == [2] and type(versions[0]) is int, 'Expected MCP gateway version 2')


def check_gateway(path=CONTROL, uid=None):
    """A health query can never submit an action. Authenticate the server by Linux peer UID."""
    try:
        if uid is None:
            uid = pwd.getpwnam('touchscreen').pw_uid
        info = path.lstat()
        require(stat.S_ISSOCK(info.st_mode) and info.st_uid == uid and not info.st_mode & 0o007,
                'Unexpected MCP control socket')
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
            channel.settimeout(2)
            channel.connect(str(path))
            raw = channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
            require(struct.unpack('3i', raw)[1] == uid, 'Unexpected MCP gateway peer')
            channel.sendall(b'{"version":2,"method":"health"}\n')
            with channel.makefile('rb') as incoming:
                line = incoming.readline(513)
        require(len(line) <= 512 and line.endswith(b'\n'), 'Incomplete MCP health response')
        reply = decode(line)
        require(reply == {'version': 2, 'state': 'ready'} and type(reply['version']) is int,
                'MCP gateway is not ready')
    except (OSError, KeyError, AttributeError):
        raise ValueError('MCP gateway unavailable') from None


def _private_parent(path, owner, group):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == owner and info.st_gid == group
            and stat.S_IMODE(info.st_mode) in (0o755, 0o711), 'Unsafe MCP maintenance directory')


class Lease:
    """Never replace the inode. The empty file outlives a crash and continues to deny requests."""
    def __init__(self, gate, fd):
        self.gate, self.fd = gate, fd

    def pause(self):
        self.gate.check_file(self.fd, self.gate.path)
        os.ftruncate(self.fd, 0)
        os.fsync(self.fd)

    def ready(self):
        self.gate.validate()
        self.pause()
        try:
            require(os.pwrite(self.fd, READY, 0) == len(READY), 'Incomplete MCP readiness write')
            os.fsync(self.fd)
        except BaseException:
            self.pause()
            raise


class MCPGate:
    def __init__(self, marker=MARKER, path=LOCK, *, owner=0, group=0):
        self.marker, self.path = Path(marker), Path(path)
        self.owner, self.group = owner, group

    def check_file(self, fd, path):
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == self.owner
                and info.st_gid == self.group and stat.S_IMODE(info.st_mode) == 0o644
                and os.path.samestat(info, path.lstat()), 'Unsafe MCP maintenance file')

    def validate(self):
        _private_parent(self.path.parent, self.owner, self.group)
        _private_parent(self.marker.parent, self.owner, self.group)
        fd = os.open(self.marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            self.check_file(fd, self.marker)
            require(os.read(fd, 3) == b'1\n', 'Unknown MCP maintenance protocol')
        finally:
            os.close(fd)

    def _open(self, recovery):
        flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        try:
            return os.open(self.path, flags)
        except FileNotFoundError:
            require(recovery, 'Missing MCP maintenance lock')
        fd = os.open(self.path, flags | os.O_EXCL | os.O_CREAT, 0o644)
        try:
            os.fchmod(fd, 0o644)
            return fd
        except BaseException:
            os.close(fd)
            raise

    @contextmanager
    def exclusive(self, recovery=False):
        self.validate()
        fd = self._open(recovery)
        try:
            self.check_file(fd, self.path)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise NotReady('MCP request in progress. Try the update again.') from None
            self.check_file(fd, self.path)
            if not recovery:
                require(os.pread(fd, len(READY)+1, 0) == READY, 'MCP recovery required')
            yield Lease(self, fd)
        finally:
            os.close(fd)
