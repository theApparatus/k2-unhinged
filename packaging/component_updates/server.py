"""Versioned, local-only update RPC. The supervisor outlives the requesting screen."""

import json
import os
from pathlib import Path
import socket
import socketserver
import stat
import struct
import threading

from .manifest import decode, fields, require
from .supervisor import error_text

SOCKET = Path('/run/k2-unlocked/components.sock')


def dispatch(supervisor, line):
    require(0 < len(line) <= 2048 and line.endswith(b'\n'), 'Invalid update request size')
    request = decode(line)
    require(isinstance(request, dict), 'Invalid update request')
    request.setdefault('params', {})
    fields(request, ('version', 'method', 'params'))
    require(type(request['version']) is int and request['version'] == 1, 'Unsupported protocol')
    return supervisor.request(request['method'], request['params'])


def peer_uid(connection):
    if hasattr(socket, 'SO_PEERCRED'):
        identity = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
        return struct.unpack('3i', identity)[1]
    raise ValueError('Linux peer credentials required')


class Handler(socketserver.StreamRequestHandler):
    timeout = 5

    def handle(self):
        try:
            require(self.server.authorized(self.connection), 'Touchscreen access required')
            response = dict(result=dispatch(self.server.manager, self.rfile.readline(2049)))
        except Exception as error:
            response = dict(error=dict(code='update_failed', message=error_text(error)))
        try:
            self.wfile.write(json.dumps(response, ensure_ascii=False).encode() + b'\n')
        except OSError:
            # The job is independent of the reply. A reconnect must query status.
            pass


class LocalServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def __init__(self, path, manager, user, group):
        self.manager = manager
        self.user = user
        if os.path.lexists(path):
            info = path.lstat()
            require(stat.S_ISSOCK(info.st_mode) and info.st_uid == os.geteuid(), 'Unexpected updater socket')
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(1)
                try:
                    probe.connect(str(path))
                except ConnectionRefusedError:
                    path.unlink()
                else:
                    raise ValueError('Component updater already running')
        super().__init__(str(path), Handler, bind_and_activate=False)
        try:
            self.server_bind()
            os.chown(path, -1, group)
            os.chmod(path, 0o660)
            self.server_activate()
        except Exception:
            self.server_close()
            raise

    def authorized(self, connection):
        return peer_uid(connection) == self.user


def serve(path, manager, user, group):
    stop = threading.Event()
    with LocalServer(path, manager, user, group) as server:
        threading.Thread(target=manager.scheduled, args=(stop,), daemon=True).start()
        try:
            server.serve_forever()
        finally:
            stop.set()
            path.unlink(missing_ok=True)
