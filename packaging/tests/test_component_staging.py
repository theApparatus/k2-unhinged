"""Exercise publication and retry with local streams and disposable storage."""

import hashlib
import io
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from component_updates import staging


class ComponentStaging(unittest.TestCase):
    def setUp(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.root = Path(storage.name)
        self.destination = self.root / 'components'
        self.release_id = 'a' * 64
        self.target = self.destination / self.release_id
        self.assets = {
            'klipper.tar.gz': b'driver' * 50000,
            'touchscreen.tar.gz': b'screen',
            'camera.tar.gz': b'camera',
        }
        self.manifest = {'components': {
            name.removesuffix('.tar.gz'): dict(filename=name, size=len(data), version='1.0',
                                                 sha256=hashlib.sha256(data).hexdigest())
            for name, data in self.assets.items()
        }}

    def download(self, name):
        self.assertFalse(self.target.exists())
        return io.BytesIO(self.assets[name])

    def stage(self, open_asset=None):
        return staging.stage(self.manifest, self.release_id, self.destination, open_asset or self.download)

    def test_publish_private_set_and_reuse_only_after_verification(self):
        result = self.stage()
        self.assertEqual(result, self.target)
        self.assertEqual(stat.S_IMODE(result.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.destination.stat().st_mode), 0o700)
        self.assertEqual({p.name: p.read_bytes() for p in result.iterdir()}, self.assets)
        for path in result.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(self.stage(self.fail), result)
        camera = result / 'camera.tar.gz'
        camera.write_bytes(b'screen')
        with self.assertRaisesRegex(ValueError, 'verification'):
            self.stage(self.fail)
        self.assertEqual(camera.read_bytes(), b'screen')

    def test_reject_incomplete_or_unexpected_cached_inventory(self):
        camera = self.stage() / 'camera.tar.gz'
        camera.unlink()
        with self.assertRaisesRegex(ValueError, 'Unexpected staged files'):
            self.stage(self.fail)
        camera.write_bytes(self.assets[camera.name])
        camera.chmod(0o600)
        (self.target / 'postinstall').touch()
        with self.assertRaisesRegex(ValueError, 'Unexpected staged files'):
            self.stage(self.fail)

    def test_corrupt_truncated_oversized_and_retry(self):
        for data in (b'screen', b'short', b'camera' * 10000):
            with self.subTest(data_size=len(data)), self.assertRaises(ValueError):
                self.stage(lambda name: io.BytesIO(data) if name == 'camera.tar.gz' else self.download(name))
            self.assertEqual(list(self.destination.iterdir()), [])
        self.assertEqual(self.stage(), self.target)

    def test_bad_first_digest_stops_before_downloading_more(self):
        self.manifest['components']['klipper']['sha256'] = '0' * 64
        download = Mock(side_effect=self.download)
        with self.assertRaisesRegex(ValueError, 'verification'):
            self.stage(download)
        download.assert_called_once_with('klipper.tar.gz')
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_readback_detects_change_between_downloads(self):
        def download(name):
            if name == 'camera.tar.gz':
                pending = self.destination / staging.PENDING
                (pending / 'touchscreen.tar.gz').write_bytes(b'camera')
            return self.download(name)

        with self.assertRaisesRegex(ValueError, 'verification'):
            self.stage(download)
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_refuse_destination_that_appears_during_download(self):
        def download(name):
            stream = self.download(name)
            if name == 'camera.tar.gz':
                self.target.mkdir(mode=0o700)
            return stream

        with self.assertRaisesRegex(ValueError, 'destination changed'):
            self.stage(download)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_download_is_streamed_with_at_most_one_excess_byte(self):
        reads = []

        class Stream(io.BytesIO):
            def read(self, n=-1):
                result = super().read(n)
                reads.append((n, len(result)))
                return result

        data = self.assets['klipper.tar.gz']
        with self.assertRaisesRegex(ValueError, 'size'):
            self.stage(lambda name: Stream(data + b'extra') if name == 'klipper.tar.gz' else self.download(name))
        self.assertTrue(all(0 < n <= staging.CHUNK for n, _ in reads))
        self.assertEqual(sum(size for _, size in reads), len(data) + 1)

    def test_interruption_preserves_older_stage(self):
        previous = self.stage()
        self.release_id = 'b' * 64
        self.target = self.destination / self.release_id
        with self.assertRaisesRegex(OSError, 'offline'):
            self.stage(Mock(side_effect=[io.BytesIO(self.assets['klipper.tar.gz']), OSError('offline')]))
        self.assertEqual(list(self.destination.iterdir()), [previous])
        pending = self.destination / staging.PENDING
        pending.mkdir(mode=0o700)
        (pending / 'klipper.tar.gz').touch(mode=0o600)
        self.assertEqual(self.stage(), self.target)
        self.assertFalse(pending.exists())
        self.assertEqual({p.name: p.read_bytes() for p in previous.iterdir()}, self.assets)

    def test_failed_directory_sync_before_rename_discards_pending(self):
        self.destination.mkdir(mode=0o700)
        sync = os.fsync

        def fail_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError('sync failed')
            sync(fd)

        with patch.object(os, 'fsync', fail_directory), self.assertRaisesRegex(OSError, 'sync failed'):
            self.stage()
        self.assertEqual(list(self.destination.iterdir()), [])
        self.assertEqual(self.stage(), self.target)

    def test_space_reserve_enforced_before_download(self):
        space = Mock(f_bavail=staging.RESERVE + sum(map(len, self.assets.values())) - 1, f_frsize=1)
        with patch.object(os, 'fstatvfs', return_value=space), self.assertRaisesRegex(ValueError, 'free space'):
            self.stage(self.fail)
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_reject_linked_directory_at_each_level(self):
        outside = self.root / 'outside'
        outside.mkdir(mode=0o700)
        self.destination.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.stage(self.fail)
        self.destination.unlink()
        self.destination.mkdir(mode=0o700)
        for path in (self.target, self.destination / staging.PENDING):
            path.symlink_to(outside)
            with self.assertRaises(ValueError):
                self.stage(self.fail)
            path.unlink()
        self.assertEqual(list(outside.iterdir()), [])

    def test_reject_linked_files_even_if_hash_matches(self):
        camera = self.stage() / 'camera.tar.gz'
        outside = camera.rename(self.root / 'outside')
        camera.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            self.stage(self.fail)
        camera.unlink()
        camera.hardlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            self.stage(self.fail)
        self.assertEqual(outside.read_bytes(), self.assets[camera.name])

    def test_reject_nonprivate_directory_and_unsafe_names(self):
        self.destination.mkdir()
        self.destination.chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'owner-only'):
            self.stage(self.fail)
        self.destination.chmod(0o700)
        self.release_id = '../outside'
        with self.assertRaisesRegex(ValueError, 'release ID'):
            self.stage(self.fail)
        self.release_id = 'a' * 64
        self.manifest['components']['camera']['filename'] = '../outside'
        with self.assertRaisesRegex(ValueError, 'filename'):
            self.stage(self.fail)
        self.assertFalse((self.root / 'outside').exists())

    def test_concurrent_stage_cannot_disturb_the_download(self):
        def concurrent(name):
            with self.assertRaises(BlockingIOError):
                self.stage(self.fail)
            return self.download(name)

        self.assertEqual(self.stage(concurrent), self.target)
