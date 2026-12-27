"""Exercise complete activation, failure recovery and rollback without printer services."""

import hashlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_component_update as support
from component_updates import activation, bundles, feed, generations, manifest, publish
from component_updates.state import read_state


# The compile inputs of klippy/chelper/__init__.py, by their real names.
HELPER_INPUTS = ('__init__.py', *(name + '.c' for name in (
    'pyhelper', 'serialqueue', 'stepcompress', 'steppersync', 'itersolve', 'trapq', 'pollreactor',
    'msgblock', 'trdispatch', 'kin_cartesian', 'kin_corexy', 'kin_corexz', 'kin_delta', 'kin_deltesian',
    'kin_polar', 'kin_rotary_delta', 'kin_winch', 'kin_extruder', 'kin_shaper', 'kin_idex', 'kin_generic')),
    *(name + '.h' for name in ('list', 'serialqueue', 'stepcompress', 'steppersync', 'itersolve',
                               'pyhelper', 'trapq', 'pollreactor', 'msgblock')))


def newer_helper_inputs(runtime):
    """Klipper compiles its C helper at startup when any of these is newer than the library."""
    helper = runtime / 'klipper/klippy/chelper'
    built = (helper / 'c_helper.so').stat().st_mtime
    return [name for name in HELPER_INPUTS if (helper / name).stat().st_mtime > built]


class PowerLoss(BaseException):
    """Skip exception recovery to simulate a process that cannot perform cleanup."""


class ActivationTest(unittest.TestCase):
    def setUp(self):
        support.ReleaseTest.setUp(self)
        self.runtime = Mock()
        self.base = self.root / 'runtime'
        self.current = self.base / 'current'
        self.activation = activation.Activation(self.client, self.base, self.runtime)
        self.stage = self.state / 'staged' / self.id
        self.client.check()
        self.client.stage(self.id)
        (self.source / 'klipper/klippy/klippy.py').write_bytes(b'original')
        for name in manifest.COMPONENTS:
            archive = self.root / (name + '.tar.gz')
            bundles.build_bundle(name, self.source / name, archive)
            self.installed['components'][name] = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.inventory.write_bytes(manifest.encode(self.installed))
        self.inventory.chmod(0o600)
        self.original = self.activation.enroll(self.source)

    def assert_original(self):
        self.assertEqual(os.readlink(self.current), 'releases/' + self.original)
        self.assertEqual((self.current / 'klipper/klippy/klippy.py').read_bytes(), b'original')
        self.assertEqual(self.client._installed(), self.installed)
        self.assertEqual(self.activation.status()['phase'], 'idle')

    def test_install_then_one_step_rollback_preserves_sequence(self):
        self.assertEqual(self.activation.install(self.id), self.id)
        self.assertEqual(self.runtime.method_calls, [
            call.preflight(), call.stop(), call.start(), call.health(), call.resume()])
        self.assertEqual(os.readlink(self.current), 'releases/' + self.id)
        self.assertEqual((self.current / 'klipper/klippy/klippy.py').read_bytes(), b'driver')
        self.assertEqual(set(os.listdir(self.current)), set(manifest.COMPONENTS))
        self.assertEqual(self.client._installed()['sequence'], support.PLAN['sequence'])
        self.assertIsNone(self.client.check())
        self.assertEqual(self.activation.status()['previous'], self.original)
        with self.assertRaisesRegex(ValueError, 'Confirm'):
            self.activation.rollback(self.id)
        self.assertEqual(self.activation.rollback(self.original), self.original)
        self.assert_original()
        self.assertEqual(read_state(self.state / 'state.json')['sequence'], support.PLAN['sequence'])
        with self.assertRaisesRegex(ValueError, 'Confirm'):
            self.activation.rollback(self.id)

    def test_repeat_install_rollback_cycles_keep_only_retained_sets(self):
        for _ in range(2):
            offer = self.client.check()
            self.client.stage(offer.release_id)
            self.activation.install(offer.release_id)
            self.assertEqual(set(os.listdir(self.base / 'releases')), {self.id, self.original})
            self.activation.rollback(self.original)
            self.assert_original()
            self.assertEqual(os.listdir(self.base / 'releases'), [self.original])

    def test_second_update_retains_only_immediate_predecessor(self):
        self.activation.install(self.id)
        newer = self.root / 'next'
        (self.source / 'klipper/klippy/klippy.py').write_bytes(b'new driver')
        plan = dict(support.PLAN, sequence=6, version='1.2.4')
        next_id = publish.prepare(plan, self.source, newer, self.key, self.public)
        self.client.open_asset = feed.offline(newer)
        self.client.check()
        self.client.stage(next_id)
        self.activation.install(next_id)
        self.assertEqual(set(os.listdir(self.base / 'releases')), {self.id, next_id})
        self.assertEqual(self.activation.status()['previous_version'], '1.2.3')
        self.assertEqual(self.activation.rollback(self.id), self.id)
        self.assertEqual(self.activation.status()['version'], '1.2.3')
        self.assertEqual(read_state(self.state / 'state.json')['sequence'], 6)

    def test_failed_rollback_keeps_newer_active_and_older_retained(self):
        self.activation.install(self.id)
        self.runtime.health.side_effect = [ValueError('trial failed'), None]
        with self.assertRaises(activation.TrialRestored):
            self.activation.rollback(self.original)
        self.assertEqual(self.activation.status()['current'], self.id)
        self.assertEqual(self.activation.status()['previous'], self.original)
        self.assertEqual(set(os.listdir(self.base / 'releases')), {self.id, self.original})
        self.assertEqual(self.client._installed()['sequence'], support.PLAN['sequence'])

    def test_boot_reclaims_orphans_but_preserves_unrecognized_files(self):
        release = self.base / 'releases'
        self.activation._candidate(self.client.check())
        self.assertTrue((release / self.id).is_dir())
        other = release / ('e' * 64)
        other.mkdir(mode=0o755)
        scratch = Path(tempfile.mkdtemp(dir=self.base / '.managed', prefix='scratch-'))
        (scratch / 'interrupted').touch()
        self.activation.recover(offline=True)
        self.assertFalse(scratch.exists())
        self.assertFalse((release / self.id).exists())
        self.assertTrue(other.exists())
        self.assert_original()

    def test_cleanup_preserves_changed_unselected_set(self):
        self.activation._candidate(self.client.check())
        file = self.base / 'releases' / self.id / 'klipper/klippy/klippy.py'
        file.write_bytes(b'changed')
        self.activation.recover(offline=True)
        self.assertEqual(file.read_bytes(), b'changed')
        self.assert_original()

    def test_enrollment_requires_reviewed_baseline_and_refuses_replacement(self):
        with self.assertRaisesRegex(ValueError, 'already exists'):
            self.activation.enroll(self.source)
        other = self.root / 'other'
        self.client.state = other
        (self.source / 'camera/k2-camera').write_bytes(support.ARM + b'change')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            activation.Activation(self.client, self.root / 'copy', self.runtime).enroll(self.source)
        self.assertFalse((other / 'activation.json').exists())

    def test_install_rechecks_confirmation_and_expiry(self):
        with self.assertRaisesRegex(ValueError, 'Confirm'):
            self.activation.install('f' * 64)
        with patch('component_updates.client.time.time', return_value=self.data['expires']):
            with self.assertRaisesRegex(ValueError, 'Expired'):
                self.activation.install(self.id)
        self.assertFalse(self.runtime.method_calls)
        self.assert_original()

    def test_install_rechecks_signature_and_staged_archives(self):
        for path in (self.stage.with_suffix('.json.sig'), self.stage / 'touchscreen.tar.gz'):
            before = path.read_bytes()
            path.write_bytes(b'X' * len(before))
            with self.assertRaises(ValueError):
                self.activation.install(self.id)
            path.write_bytes(before)
        self.assertFalse(self.runtime.method_calls)
        self.assert_original()

    def test_install_rejects_active_drift(self):
        (self.current / 'klipper/klippy/klippy.py').write_bytes(b'modified')
        with self.assertRaisesRegex(ValueError, 'runtime changed'):
            self.activation.install(self.id)
        self.assertFalse(self.runtime.method_calls)

    def test_rollback_refuses_unsafe_or_altered_previous_set(self):
        self.activation.install(self.id)
        old = self.base / 'releases' / self.original / 'camera/k2-camera'
        self.runtime.reset_mock()
        old.chmod(0o777)
        with self.assertRaises(ValueError):
            self.activation.rollback(self.original)
        old.unlink()
        old.symlink_to(self.current / 'camera/k2-camera')
        with self.assertRaises(ValueError):
            self.activation.rollback(self.original)
        self.assertFalse(self.runtime.method_calls)

    def test_wrong_current_link_refuses_all_switches(self):
        self.current.unlink()
        self.current.symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, 'link'):
            self.activation.install(self.id)
        self.assertFalse(self.runtime.method_calls)

    def test_preflight_failure_leaves_no_transaction(self):
        self.runtime.preflight.side_effect = ValueError('busy')
        with self.assertRaisesRegex(ValueError, 'busy'):
            self.activation.install(self.id)
        self.assert_original()
        self.assertEqual(self.runtime.method_calls, [call.preflight()])

    def test_interrupted_stop_only_recovers_paused_services(self):
        self.runtime.stop.side_effect = PowerLoss
        with self.assertRaises(PowerLoss):
            self.activation.install(self.id)
        self.assertEqual(self.activation.status()['phase'], 'stopping')
        self.runtime.reset_mock()
        self.assertEqual(self.activation.recover(), self.original)
        self.assertEqual(self.runtime.method_calls, [call.recover_stop()])
        self.assert_original()

    def test_busy_on_recheck_does_not_report_a_trial(self):
        self.runtime.stop.side_effect = ValueError('busy')
        with self.assertRaisesRegex(ValueError, 'busy'):
            self.activation.install(self.id)
        self.assertEqual(self.runtime.method_calls, [call.preflight(), call.stop(), call.recover_stop()])
        self.assert_original()

    def test_bad_trial_restores_previous_before_enabling_prints(self):
        self.runtime.health.side_effect = [ValueError('unhealthy'), None]
        with self.assertRaises(activation.TrialRestored):
            self.activation.install(self.id)
        self.assertEqual(self.runtime.method_calls, [
            call.preflight(), call.stop(), call.start(), call.health(),
            call.stop_failed(), call.start(), call.health(), call.resume()])
        self.assert_original()
        self.runtime.health.side_effect = None
        self.assertEqual(self.activation.install(self.id), self.id)

    def test_failed_recovery_never_resumes_submissions(self):
        self.runtime.health.side_effect = ValueError('unhealthy')
        with self.assertRaisesRegex(ValueError, 'unhealthy'):
            self.activation.install(self.id)
        self.runtime.resume.assert_not_called()
        self.assertEqual(self.activation.status()['phase'], 'trial')
        self.runtime.health.side_effect = None
        self.assertEqual(self.activation.recover(), self.original)
        self.assert_original()

    def test_offline_boot_recovers_failed_trial_without_callbacks(self):
        self.runtime.start.side_effect = PowerLoss
        with self.assertRaises(PowerLoss):
            self.activation.install(self.id)
        self.assertEqual(os.readlink(self.current), 'releases/' + self.id)
        self.assertEqual(self.activation.status()['pending'], self.id)
        self.runtime.reset_mock()
        reboot = activation.Activation(self.client, self.base, self.runtime)
        self.assertEqual(reboot.recover(offline=True), self.original)
        self.assertEqual(reboot.recover(), self.original)
        self.assertFalse(self.runtime.method_calls)
        self.assert_original()

    def test_interrupted_inventory_commit_recovers_original(self):
        save = activation._save

        def interrupt(path, value):
            save(path, value)
            if path == self.inventory:
                raise PowerLoss

        with patch.object(activation, '_save', interrupt), self.assertRaises(PowerLoss):
            self.activation.install(self.id)
        self.assertEqual(self.client._installed()['sequence'], support.PLAN['sequence'])
        self.activation.recover()
        self.assert_original()

    def test_interrupted_resume_does_not_stop_printer_after_commit(self):
        self.runtime.resume.side_effect = [PowerLoss, None]
        with self.assertRaises(PowerLoss):
            self.activation.install(self.id)
        self.assertEqual(self.activation.status()['phase'], 'resuming')
        self.runtime.reset_mock()
        self.assertEqual(self.activation.recover(), self.id)
        self.assertEqual(self.runtime.method_calls, [call.resume()])


class HelperTimesTest(unittest.TestCase):
    """Klipper must never find a reason to compile on the printer."""

    def setUp(self):
        with patch.object(support, 'fixtures', self.fixtures):
            ActivationTest.setUp(self)
        self.starts = []
        self.runtime.start.side_effect = lambda: self.starts.append(newer_helper_inputs(self.current))

    @staticmethod
    def fixtures(source, write=support.fixtures):
        write(source)
        for name in HELPER_INPUTS:
            path = source / 'klipper/klippy/chelper' / name
            path.write_bytes(b'source')
            path.chmod(0o644)

    def test_enrolled_updated_and_restored_sets_keep_the_built_helper(self):
        self.assertEqual(newer_helper_inputs(self.current), [])
        self.activation.install(self.id)
        self.activation.rollback(self.original)
        self.assertEqual(self.starts, [[], []])

    def test_failed_trial_restores_a_set_that_keeps_the_built_helper(self):
        self.runtime.health.side_effect = [ValueError('unhealthy'), None]
        with self.assertRaises(activation.TrialRestored):
            self.activation.install(self.id)
        self.assertEqual(self.starts, [[], []])

    def disturb(self, release):
        """A copy without its file times, or a set unpacked by an earlier updater."""
        for name in HELPER_INPUTS:
            os.utime(self.base / 'releases' / release / 'klipper/klippy/chelper' / name)

    def test_boot_repairs_times_lost_while_copying_the_baseline(self):
        self.disturb(self.original)
        self.assertTrue(newer_helper_inputs(self.current))
        self.activation.recover(offline=True)
        self.assertEqual(newer_helper_inputs(self.current), [])
        self.assert_original()

    def test_retained_set_is_repaired_before_it_starts(self):
        self.activation.install(self.id)
        self.disturb(self.original)
        self.activation.rollback(self.original)
        self.assertEqual(self.starts, [[], []])

    def test_a_set_whose_times_cannot_be_kept_is_never_selected(self):
        self.activation._candidate(self.client.check())
        self.disturb(self.id)
        with patch.object(generations.os, 'utime'), self.assertRaisesRegex(ValueError, 'file times'):
            self.activation.install(self.id)
        self.assert_original()

    assert_original = ActivationTest.assert_original


class ArchivePolicyTest(unittest.TestCase):
    def test_reject_credential_and_saved_calibration_in_a_runtime_archive(self):
        prefix = 'usr/lib/k2-unlocked/klipper/klippy/'
        cases = [('extras/display/menu.cfg', b'#*# SAVE_CONFIG EXAMPLE', 'calibration'),
                 ('extras/test.py', b'-----BEGIN PRIVATE KEY-----', 'Private key'),
                 ('extras/printer.cfg', b'[printer]', 'Unexpected'),
                 ('extras/.ssh/test.py', b'test', 'Protected')]
        for path, data, reason in cases:
            with self.subTest(path=path), tempfile.TemporaryDirectory() as folder:
                entry = tarfile.TarInfo(prefix + path)
                entry.size = len(data)
                stream = io.BytesIO(entry.tobuf(tarfile.USTAR_FORMAT) + data + bytes(-entry.size % 512))
                with self.assertRaisesRegex(ValueError, reason):
                    generations._extract_bundle(stream, Path(folder) / 'klipper', 'klipper')

    def test_unexpected_archive_members_are_rejected_before_extraction(self):
        prefix = 'usr/lib/k2-unlocked/camera/'
        for name, kind in [(prefix + '../other', tarfile.REGTYPE),
                           ('/etc/profile', tarfile.REGTYPE),
                           (prefix + 'k2-camera', tarfile.SYMTYPE),
                           (prefix + 'k2-camera', tarfile.LNKTYPE),
                           (prefix + 'k2-camera', tarfile.FIFOTYPE),
                           (prefix + 'installer.sh', tarfile.REGTYPE)]:
            with self.subTest(member=name, kind=kind), tempfile.TemporaryDirectory() as folder:
                entry = tarfile.TarInfo(name)
                entry.type = kind
                entry.mode = 0o755
                stream = io.BytesIO(entry.tobuf(tarfile.USTAR_FORMAT))
                root = Path(folder) / 'camera'
                with self.assertRaises(ValueError):
                    generations._extract_bundle(stream, root, 'camera')
                self.assertEqual(list(root.iterdir()), [])
