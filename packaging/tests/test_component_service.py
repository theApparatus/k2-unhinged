"""Prepare the startup service without writing outside a temporary image tree."""

import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import assemble_component_service as image
from component_updates import bundles, manifest
from component_updates.activation import Activation
from component_updates.client import Client
import test_component_update as fixtures

ENTRIES = {
    'k2-klipper': 'command="python3"\ncommand_args="$klipper_entry"',
    'k2-camera': ('export K2_CAMERA_KEYFRAME_SOCKET=/run/example\n'
                  'export SNAP="$camera_snapshot_helper $camera_snapshot_hw_helper"\n'
                  'command="$camera_binary"'),
    'k2-touchscreen': 'command="$touchscreen_root/launch.py"',
    'k2-touchscreen-backend': 'command="$touchscreen_root/backend/service.py"',
    'k2-moonraker': 'command="moonraker"',
}


class ComponentService(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.d = Path(area.name)
        self.output = self.d / 'output'
        self.inventory = self.d / 'inventory.json'
        self.init = self.d / 'init'
        self.init.mkdir()
        for service, command in ENTRIES.items():
            (self.init / service).write_text('#!/sbin/openrc-run\n' + command + '\ndepend() {\n    need syslog\n}\n')
        self.source = self.d / 'runtime'
        fixtures.fixtures(self.source)
        for name in ('__init__.py', 'itersolve.c', 'trapq.h'):
            path = self.source / 'klipper/klippy/chelper' / name
            path.write_bytes(b'source')
            path.chmod(0o644)
        hashes = {}
        for name in manifest.COMPONENTS:
            output = self.d / (name + '.tar.gz')
            bundles.build_bundle(name, self.source / name, output)
            hashes[name] = hashlib.sha256(output.read_bytes()).hexdigest()
        self.inventory.write_bytes(manifest.encode(dict(target=fixtures.TARGET, components=hashes, sequence=0)))
        self.key = self.d / 'public.pem'
        secret = self.d / 'private.pem'
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'Ed25519', '-out', secret], check=True)
        subprocess.run(['openssl', 'pkey', '-in', secret, '-pubout', '-out', self.key], check=True)

    def build(self):
        return image.assemble(self.output, self.source, self.inventory, self.init, self.key)

    def test_enrolled_baseline_has_service_dependencies_and_working_rollback_root(self):
        selected = self.build()
        root = self.output / 'udisk' / image.ROOT.relative_to(image.MOUNT)
        fs = self.output / 'rootfs'
        state = root / 'state'
        public = fs / 'etc/k2-unhinged/components.pub'
        self.assertEqual(public.read_bytes(), self.key.read_bytes())
        client = Client(public, state / 'inventory.json', state, None)
        self.assertEqual(Activation(client, root, None).recover(offline=True), selected)
        self.assertTrue((root / 'current/touchscreen/backend/component_client.py').is_file())
        for service in (*ENTRIES, image.BOOT, image.UPDATER):
            script = fs / 'etc/init.d' / service
            subprocess.run(['sh', '-n', script], check=True)
            if service in ENTRIES:
                self.assertIn('need k2-components-boot', script.read_text())
                if service != image.JOBS:
                    self.assertIn(image.CURRENT, script.read_text())
            else:
                self.assertTrue((fs / 'etc/runlevels/default' / service).samefile(script))
        subprocess.run([sys.executable, '-IB', '-c',
                        'import sys; sys.path.insert(0, sys.argv[1]); from component_updates import runtime',
                        fs / 'usr/libexec/k2-unhinged'], check=True)
        with self.assertRaisesRegex(ValueError, 'new offline output'):
            self.build()

    def test_assembled_klipper_never_needs_to_rebuild_helper(self):
        self.build()
        root = self.output / 'udisk' / image.ROOT.relative_to(image.MOUNT)
        helper = root / 'current/klipper/klippy/chelper'
        library = (helper / 'c_helper.so').stat().st_mtime_ns
        for name in ('__init__.py', 'itersolve.c', 'trapq.h'):
            self.assertLessEqual((helper / name).stat().st_mtime_ns, library)

    def test_boot_prepares_runtime_when_web_selection_is_disabled(self):
        from unittest.mock import patch
        from component_updates import runtime
        socket_dir = self.d / 'run'
        with patch.object(runtime.server, 'SOCKET', socket_dir / 'components.sock'), \
                patch.object(runtime.os, 'geteuid', return_value=0), \
                patch.object(runtime, 'verify_storage', side_effect=RuntimeError('storage check')):
            with self.assertRaisesRegex(RuntimeError, 'storage check'):
                runtime.main('boot')
        self.assertTrue(socket_dir.is_dir())
        self.assertFalse(socket_dir.stat().st_mode & 0o022)

    def test_rejects_runtime_drift_no_partial_enrollment(self):
        (self.source / 'klipper/klippy/klippy.py').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.build()
        self.assertFalse(self.output.exists())

    def test_refuses_unrecognized_init_or_old_screen(self):
        (self.init / 'k2-camera').write_text('#!/sbin/openrc-run\n')
        with self.assertRaisesRegex(ValueError, 'dependencies'):
            self.build()
        self.assertFalse(self.output.exists())
        (self.source / 'touchscreen/backend/component_client.py').unlink()
        with self.assertRaisesRegex(ValueError, 'component-aware'):
            self.build()

    def test_trial_requires_new_screen_backend_connection(self):
        from unittest.mock import Mock, patch
        from component_updates.runtime import ManagedPrinter, Printer
        printer = ManagedPrinter(self.d, Mock())
        printer.manager = Mock()
        connected = printer.manager.screen_connected
        with patch.object(Printer, 'start'), patch.object(Printer, 'health'):
            printer.start()
            connected.clear.assert_called_once_with()
            connected.wait.return_value = False
            with self.assertRaisesRegex(ValueError, 'reconnect'):
                printer.health()
            connected.wait.return_value = True
            printer.health()
