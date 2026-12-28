"""Use real flock and isolated files for coordinated install and recovery."""

import fcntl
import hashlib
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_component_activation as support
from component_updates import coordination, runtime
from component_updates.activation import TrialRestored


def fixture(root):
    gate = coordination.MCPGate(root / 'coordinated', root / 'lock',
                                owner=os.geteuid(), group=os.getegid())
    root.mkdir()
    root.chmod(0o755)
    gate.marker.write_bytes(b'1\n')
    gate.marker.chmod(0o644)
    return gate


class FileTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.gate = fixture(Path(d.name) / 'run')
        self.path = self.gate.path
        with self.gate.exclusive(recovery=True) as lease:
            lease.pause()
            self.assertEqual(self.path.read_bytes(), b'')
            lease.ready()

    def test_running_reader_blocks_without_touching_readiness(self):
        with self.path.open('rb') as source:
            fcntl.flock(source, fcntl.LOCK_SH)
            with self.assertRaisesRegex(ValueError, 'in progress'), self.gate.exclusive():
                self.fail('acquired despite reader')
            self.assertEqual(source.read(), b'ready\n')

    def test_crash_fails_closed_and_explicit_recovery_reuses_inode(self):
        inode = self.path.stat().st_ino
        with self.assertRaises(support.PowerLoss), self.gate.exclusive() as lease:
            lease.pause()
            with self.path.open('rb') as source, self.assertRaises(BlockingIOError):
                fcntl.flock(source, fcntl.LOCK_SH | fcntl.LOCK_NB)
            raise support.PowerLoss
        with self.assertRaises(ValueError), self.gate.exclusive():
            self.fail('gate reopened')
        self.assertEqual(self.path.read_bytes(), b'')
        with self.gate.exclusive(recovery=True) as lease:
            lease.ready()
        self.assertEqual(self.path.stat().st_ino, inode)
        self.assertEqual(self.path.read_bytes(), b'ready\n')

    def test_refuse_changed_marker_or_lock(self):
        with self.assertRaises(ValueError), self.gate.exclusive() as lease:
            lease.pause()
            self.gate.marker.write_bytes(b'2\n')
            lease.ready()
        self.assertEqual(self.path.read_bytes(), b'')
        self.gate.marker.write_bytes(b'1\n')
        self.path.write_bytes(b'not-ready')
        with self.assertRaises(ValueError), self.gate.exclusive():
            self.fail('corrupt lock')
        self.path.unlink()
        with self.assertRaises(ValueError), self.gate.exclusive():
            self.fail('absent lock')
        self.path.symlink_to(self.gate.marker)
        with self.assertRaises(OSError), self.gate.exclusive(recovery=True):
            self.fail('followed link')

    def test_refuse_hardlinks_unsafe_permissions_and_inode_replacement(self):
        for p in (self.gate.marker, self.path, self.path.parent):
            original = p.stat().st_mode & 0o777
            p.chmod(0o777)
            with self.assertRaises(ValueError), self.gate.exclusive():
                self.fail('writable file')
            p.chmod(original)
        linked = self.path.parent / 'link'
        os.link(self.path, linked)
        with self.assertRaises(ValueError), self.gate.exclusive():
            self.fail('multiple links')
        linked.unlink()
        with self.assertRaises(ValueError), self.gate.exclusive() as lease:
            lease.pause()
            self.path.rename(linked)
            self.path.touch()
            lease.ready()
        self.assertEqual(self.path.read_bytes(), b'')

    def test_mcp_daemon_hash_and_both_markers_are_required(self):
        parent = self.path.parent
        daemon = parent / 'k2-mcp'
        daemon.write_bytes(b'approved')
        daemon.chmod(0o755)
        pin = parent / 'mcp-binary.sha256'
        pin.write_text(hashlib.sha256(daemon.read_bytes()).hexdigest()+'\n')
        pin.chmod(0o644)
        marker = parent / 'components-require-mcp'
        marker.write_bytes(b'1\n')
        marker.chmod(0o644)
        with patch.object(runtime, 'MCP_PIN', pin), patch.object(runtime, 'MCP', daemon), \
                patch.object(runtime, 'MCP_REQUIRED', marker), patch.object(runtime, '_directory'), \
                patch.object(coordination, 'MCPGate', return_value=self.gate):
            self.assertIs(runtime.installed_gate(), self.gate)
            daemon.write_bytes(b'different')
            with self.assertRaisesRegex(ValueError, 'binary'):
                runtime.installed_gate()
            marker.unlink()
            with self.assertRaisesRegex(ValueError, 'Uncoordinated'):
                runtime.installed_gate()

    def test_protocol_check_does_not_execute_the_module(self):
        base = self.path.parent / 'touchscreen/backend'
        base.mkdir(parents=True)
        for file in ('mcp_pairing.py', 'control_actions.py', 'control_gateway.py'):
            (base / file).write_text('raise RuntimeError()')
            (base / file).chmod(0o644)
        script = base / 'control_gateway.py'
        for code in ('# MCP_GATEWAY_VERSION = 2', 'MCP_GATEWAY_VERSION = 1',
                     'MCP_GATEWAY_VERSION = 2.0', 'MCP_GATEWAY_VERSION = 2\nMCP_GATEWAY_VERSION = 1'):
            script.write_text(code)
            with self.assertRaises(ValueError):
                coordination.compatible(self.path.parent)
        script.write_text('MCP_GATEWAY_VERSION = 2\nraise RuntimeError()')
        coordination.compatible(self.path.parent)

    def test_health_only_authenticated_current_gateway(self):
        with socket.socket(socket.AF_UNIX) as bound:
            endpoint = self.path.parent / 'endpoint'
            bound.bind(str(endpoint))
            endpoint.chmod(0o660)
            with patch.object(socket, 'socket') as make, patch.object(socket, 'SO_PEERCRED', 17, create=True):
                client = make.return_value.__enter__.return_value
                uid = endpoint.stat().st_uid
                client.getsockopt.return_value = coordination.struct.pack('3i', 1, uid, 1)
                reader = client.makefile.return_value.__enter__.return_value.readline
                reader.return_value = b'{"version":2,"state":"ready"}\n'
                coordination.check_gateway(endpoint, uid)
                client.sendall.assert_called_once_with(b'{"version":2,"method":"health"}\n')
                for raw in (b'{"version":1,"state":"ready"}\n', b'{"version":2,"state":"ready","x":1}\n',
                            b'{"version":2,"state":"ready"}', b'{"version":2,"state":"error"}\n'):
                    reader.return_value = raw
                    with self.assertRaises(ValueError):
                        coordination.check_gateway(endpoint, uid)
                client.getsockopt.return_value = coordination.struct.pack('3i', 1, uid+1, 1)
                with self.assertRaisesRegex(ValueError, 'peer'):
                    coordination.check_gateway(endpoint, uid)


class PairedTests(unittest.TestCase):
    def setUp(self):
        support.ActivationTest.setUp(self)
        self.gate = fixture(self.root / 'run')
        self.activation.gate = self.gate
        self.activation.recover(offline=True)
        self.path = self.gate.path

    def closed(self):
        self.assertEqual(self.path.read_bytes(), b'')
        with self.path.open('rb') as file, self.assertRaises(BlockingIOError):
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)

    def test_install_rollback_hold_exclusive_until_resumed(self):
        for method in ('stop', 'start', 'health', 'resume'):
            getattr(self.runtime, method).side_effect = self.closed
        self.activation.install(self.id)
        self.assertEqual(self.path.read_bytes(), b'ready\n')
        self.activation.rollback(self.original)
        self.assertEqual(self.path.read_bytes(), b'ready\n')

    def test_busy_client_does_not_stop_printer(self):
        with self.path.open('rb') as client:
            fcntl.flock(client, fcntl.LOCK_SH)
            with self.assertRaisesRegex(ValueError, 'in progress'):
                self.activation.install(self.id)
        self.runtime.stop.assert_not_called()
        self.assertEqual(self.activation.status()['phase'], 'idle')
        self.assertEqual(self.path.read_bytes(), b'ready\n')

    def test_job_at_final_preflight_keeps_admission_open(self):
        self.runtime.preflight.side_effect = (None, ValueError('busy'))
        with self.assertRaisesRegex(ValueError, 'busy'):
            self.activation.install(self.id)
        self.runtime.stop.assert_not_called()
        self.assertEqual(self.path.read_bytes(), b'ready\n')

    def test_startup_failure_reopens_only_after_restore(self):
        self.runtime.health.side_effect = [ValueError('failed'), None]
        self.runtime.stop_failed.side_effect = self.closed
        self.runtime.resume.side_effect = self.closed
        with self.assertRaises(TrialRestored):
            self.activation.install(self.id)
        self.assertEqual(self.path.read_bytes(), b'ready\n')
        self.assertEqual(self.activation.status()['current'], self.original)

    def test_failed_rollback_remains_closed_across_boot(self):
        self.runtime.health.side_effect = ValueError('bad')
        with self.assertRaisesRegex(ValueError, 'bad'):
            self.activation.install(self.id)
        self.assertEqual(self.path.read_bytes(), b'')
        self.activation.recover(offline=True, allow_ready=False)
        self.assertEqual(self.path.read_bytes(), b'')
        self.assertEqual(self.activation.status()['current'], self.original)
        self.activation.recover()
        self.assertEqual(self.path.read_bytes(), b'ready\n')

    def test_crash_during_resume(self):
        self.runtime.resume.side_effect = support.PowerLoss
        with self.assertRaises(support.PowerLoss):
            self.activation.install(self.id)
        self.assertEqual(self.path.read_bytes(), b'')
        self.runtime.resume.side_effect = ValueError('unavailable')
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            self.activation.recover()
        self.assertEqual(self.path.read_bytes(), b'')
        self.runtime.resume.side_effect = self.closed
        self.activation.recover()
        self.assertEqual(self.path.read_bytes(), b'ready\n')

    def test_old_screen_rejected_on_switch_and_recovery(self):
        self.activation.require_gateway = True
        with self.assertRaises((ValueError, FileNotFoundError)):
            self.activation.install(self.id)
        self.runtime.stop.assert_not_called()
        with self.assertRaises((ValueError, FileNotFoundError)):
            self.activation.recover()
        self.assertEqual(self.path.read_bytes(), b'')
