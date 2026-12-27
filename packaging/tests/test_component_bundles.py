import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from component_updates import bundles
from prepare_ota import inspect_tree


ARM = b'\x7fELF\x01\x01' + bytes(12) + b'\x28\x00'
LABEL = b'-----BEGIN PRIVATE KEY-----'


class ComponentBundleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.output = self.base / 'release.tar.gz'
        self.source = self.base / 'runtime'
        self.source.mkdir(mode=0o755)

    def file(self, name, data, mode=0o644):
        path = self.source / name
        for directory in reversed(path.relative_to(self.source).parents):
            (self.source / directory).mkdir(mode=0o755, exist_ok=True)
        path.write_bytes(data)
        path.chmod(mode)
        return path

    def build(self, name='camera'):
        bundles.build_bundle(name, self.source, self.output)

    def rejected(self, name='camera'):
        with self.assertRaises(ValueError):
            self.build(name)
        self.assertFalse(self.output.exists())

    def test_deterministic_complete_runtime_ignores_host_metadata(self):
        camera = self.file('k2-camera', ARM, 0o755)
        helper = self.file('k2-camera-snapshot', ARM, 0o755)
        self.file('licenses/library.txt', b'license')
        self.build()
        first = self.output.read_bytes()
        with tarfile.open(self.output) as archive:
            prefix = 'usr/lib/k2-unlocked/camera/'
            self.assertEqual(archive.getnames(), [prefix + f for f in (
                'k2-camera', 'k2-camera-snapshot', 'licenses/library.txt')])
            for item in archive:
                self.assertTrue(item.isfile())
                self.assertEqual((item.uid, item.gid, item.mtime), (0, 0, 0))
                self.assertEqual(item.mode, 0o644 if item.name.endswith('.txt') else 0o755)
        os.utime(camera, (42, 42))
        helper.chmod(0o700)
        self.output.unlink()
        self.build()
        self.assertEqual(self.output.read_bytes(), first)

    def test_output_is_exclusive(self):
        self.file('k2-camera', ARM, 0o755)
        self.output.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertEqual(self.output.read_bytes(), b'existing')
        with self.assertRaises(ValueError):
            bundles.build_bundle('camera', self.source, self.source / 'inside.tar.gz')

    def test_driver_requires_runtime_and_arm_helper(self):
        self.file('klippy/klippy.py', b'python')
        self.file('klippy/.version', b'1')
        self.rejected('klipper')
        self.file('klippy/chelper/c_helper.so', ARM)
        self.file('klippy/extras/display/menu.cfg', b'#*# SAVE_CONFIG\n')
        self.rejected('klipper')
        self.file('klippy/extras/display/menu.cfg', b'[menu]')
        self.build('klipper')

    def test_driver_menu_allows_command_but_no_saved_settings(self):
        self.file('klippy/klippy.py', b'python')
        self.file('klippy/.version', b'1')
        self.file('klippy/chelper/c_helper.so', ARM)
        menu = self.file('klippy/extras/display/menu.cfg', b'gcode: SAVE_CONFIG\n')
        self.build('klipper')
        self.output.unlink()
        menu.write_bytes(b'gcode: SAVE_CONFIG\n#*# <--- SAVE_CONFIG --->\n')
        self.rejected('klipper')
        menu.write_bytes(LABEL + b'\nsynthetic')
        self.rejected('klipper')

    def test_screen_requires_backend_assets_and_unlocked_profile(self):
        self.file('k2-unlocked-screen', ARM, 0o755)
        self.file('launch.py', b'launch')
        self.file('integration.json', b'{"profile":"unlocked"}')
        self.rejected('touchscreen')
        self.file('backend/service.py', b'service')
        self.rejected('touchscreen')
        self.file('assets/display.png', b'image')
        self.rejected('touchscreen')
        self.file('backend/component_client.py', b'client')
        self.file('integration.json', b'{"profile":"unknown"}')
        self.rejected('touchscreen')
        self.file('integration.json', b'{"profile":"unlocked"}')
        self.build('touchscreen')

    def test_native_requires_arm_and_executable_mode(self):
        self.rejected()
        self.file('k2-camera', ARM)
        self.rejected()
        for data in (b'', b'script', ARM[:-1], ARM[:-2] + b'\xb7\x00'):
            with self.subTest(data=data):
                self.file('k2-camera', data, 0o755)
                self.rejected()

    def test_static_labels_only_accepted_in_arm_binaries(self):
        self.file('k2-camera', ARM + LABEL + b'\x00', 0o755)
        self.build()
        with self.assertRaisesRegex(ValueError, 'Private key content'):
            inspect_tree(self.output, {})
        self.output.unlink()
        self.file('k2-camera', ARM + LABEL + b'\nsynthetic', 0o755)
        self.rejected()
        self.file('k2-camera', ARM, 0o755)
        self.file('licenses/library.txt', ARM + LABEL + b'\x00')
        self.rejected()

    def test_protected_and_unexpected_files_are_refused(self):
        self.file('k2-camera', ARM, 0o755)
        for name in ('camera-rtsp.login', 'camera.cfg', 'etc/ssh/config', 'openrc/init',
                     'scripts/install.sh', 'licenses/id_rsa.txt', 'licenses/junk.key.txt',
                     'licenses/hidden\\name.txt', '.env'):
            with self.subTest(name=name):
                path = self.file(name, b'test')
                self.rejected()
                path.unlink()

    def test_permissions_links_and_special_files(self):
        program = self.file('k2-camera', ARM, 0o755)
        # Some macOS temporary filesystems silently clear privileged bits.
        with self.assertRaises(ValueError):
            bundles._check_mode(os.stat_result([0o104755] + [0] * 9))
        for mode in (0o775, 0o757):
            program.chmod(mode)
            self.rejected()
        program.chmod(0o755)
        external = self.base / 'other'
        external.hardlink_to(program)
        self.rejected()
        external.unlink()
        link = self.source / 'k2-camera-snapshot'
        for target in (program, self.source, external):
            link.symlink_to(target)
            self.rejected()
            link.unlink()
        os.mkfifo(link)
        self.rejected()

    def test_symlink_and_writable_source_root_are_refused(self):
        self.file('k2-camera', ARM, 0o755)
        alias = self.base / 'alias'
        alias.symlink_to(self.source)
        with self.assertRaises(ValueError):
            bundles.build_bundle('camera', alias, self.output)
        self.source.chmod(0o777)
        self.rejected()

    def test_size_and_count_limits_apply_before_publication(self):
        self.file('k2-camera', ARM, 0o755)
        for limit in ('MAX_TREE_BYTES', 'MAX_MEMBERS', 'MAX_ASSET_SIZE'):
            with self.subTest(limit=limit), patch.object(bundles, limit, 0):
                self.rejected()
