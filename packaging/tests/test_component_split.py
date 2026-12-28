"""Executable generations live on the system filesystem. State stays on noexec UDISK."""

import os
from pathlib import Path
import stat
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_component_activation as support
from component_updates import capacity, coordination, generations, printer, runtime


class Space(unittest.TestCase):
    def setUp(self):
        support.ActivationTest.setUp(self)

    def test_reject_low_space_before_file_extraction(self):
        for space, inodes in ((capacity.SYSTEM_RESERVE+500, 1 << 20), (1 << 30, capacity.INODE_RESERVE+1)):
            usage = Mock(f_bavail=space, f_frsize=1, f_favail=inodes)
            with patch.object(os, 'statvfs', return_value=usage), patch.object(generations, '_extract') as extract:
                with self.assertRaisesRegex(ValueError, 'Insufficient'):
                    self.activation.install(self.id)
                extract.assert_not_called()
            self.runtime.stop.assert_not_called()
            self.assertEqual(self.activation.status()['current'], self.original)

    def test_budget_includes_rollback_and_next_trial(self):
        usage = capacity.tree_cost(self.base)
        one = capacity.tree_cost(self.base / 'releases' / self.original)
        build = self.root / 'build'
        build.mkdir()
        # Use an ordinary directory, not a symlink to a runtime tree.
        (build / 'rootfs').mkdir()
        overlay = capacity.tree_cost(build / 'rootfs')
        expected = overlay.bytes + one.bytes * 2 + capacity.SYSTEM_RESERVE + usage.bytes
        inodes = overlay.inodes + one.inodes * 2 + capacity.INODE_RESERVE + usage.inodes
        args = dict(extra_bytes=usage.bytes, extra_inodes=usage.inodes)
        budget = capacity.enrollment(build, self.current.resolve(), expected, inodes, **args)
        self.assertEqual(budget['required_system_bytes'], expected)
        self.assertEqual(budget['required_system_inodes'], inodes)
        self.assertTrue(budget['capacity_checked'])
        for available in ((expected-1, inodes), (expected, inodes-1), (-1, -1), (None, 1)):
            with self.subTest(available=available), self.assertRaises(ValueError):
                capacity.enrollment(build, self.current.resolve(), *available, **args)


class Filesystems(unittest.TestCase):
    def setUp(self):
        self.sys = 0
        self.usb = 0
        self.enterContext(patch.object(runtime.os, 'geteuid', return_value=0))
        self.enterContext(patch.object(runtime.os.path, 'ismount', return_value=True))
        self.enterContext(patch.object(runtime.os.path, 'lexists', return_value=False))
        self.enterContext(patch.object(runtime.os, 'statvfs', side_effect=self.flags))
        self.enterContext(patch.object(runtime, 'verify_run'))
        self.enterContext(patch.object(Path, 'stat', self.metadata))
        self.enterContext(patch.object(Path, 'lstat', self.metadata))
        self.enterContext(patch.object(os, 'ST_NOEXEC', 8, create=True))

    def flags(self, path):
        return Mock(f_flag=self.sys if path == runtime.ROOT else self.usb)

    @staticmethod
    def metadata(path):
        if path == Path('/dev/mmcblk0p14'):
            return Mock(st_mode=stat.S_IFBLK, st_rdev=2)
        if path == runtime.KEY:
            return Mock(st_uid=0, st_gid=0, st_mode=stat.S_IFREG | 0o644, st_nlink=1)
        return Mock(st_mode=stat.S_IFDIR | 0o755, st_uid=0, st_dev=2 if path.is_relative_to(runtime.MOUNT) else 1)

    def test_accept_noexec_data_only(self):
        self.usb = os.ST_NOEXEC
        runtime.verify_storage()
        for system, data in ((os.ST_NOEXEC, 0), (os.ST_RDONLY, 0), (0, os.ST_NOEXEC | os.ST_RDONLY)):
            self.sys, self.usb = system, data
            with self.subTest(system=system, data=data), self.assertRaises(ValueError):
                runtime.verify_storage()

    def test_reject_old_layout_and_untrusted_parents(self):
        with patch.object(os.path, 'lexists', side_effect=lambda path: path.name=='current'):
            with self.assertRaisesRegex(ValueError, 'offline'):
                runtime.verify_storage()
        for target in (runtime.DATA_ROOT.parent, runtime.DATA_ROOT, runtime.ROOT.parent,
                       runtime.ROOT / 'releases', runtime.KEY.parent):
            def tamper(path):
                result=self.metadata(path)
                if path == target:
                    result.st_mode |= 0o022
                return result
            with self.subTest(path=target), patch.object(Path, 'lstat', tamper), self.assertRaises(ValueError):
                runtime.verify_storage()

    def test_reject_untrusted_run_location(self):
        with patch.object(Path, 'lstat', return_value=Mock(st_mode=stat.S_IFDIR | 0o777, st_uid=0)):
            with self.assertRaisesRegex(ValueError, 'Unsafe'):
                runtime._directory(runtime.server.SOCKET.parent)

    def test_missing_joint_enrollment_rejects_existing_mcp(self):
        with patch.object(runtime, '_mcp_present', return_value=True), self.assertRaisesRegex(ValueError, 'Uncoordinated'):
            runtime.installed_gate()


class Screens(unittest.TestCase):
    def test_cold_waiting_screen_is_busy(self):
        safe = dict(connected=True, stream=True, error='', bed_screws={'active': False},
                    operations=[], operation=None, manual_load=None)
        printer._check_screen_state(safe, connected=True)
        printer._check_screen_state(dict(safe, connected=False), connected=False)
        for change in ({'platform':{'starting_file':'queued.gcode'}}, {'bed_screws': {'active':True}}, {'bed_screws':{}}, {'manual_load':{}},
                       {'operation':{}}, {'operations':[{}]}, {'filament_activity':{'action':'unload'}},
                       {'hardware_stage':'hardware'}, {'klipper_restarting':True}, {'stream':False}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                printer._check_screen_state(dict(safe, **change), connected=True)

    def test_existing_gateway_job_retries_without_stopping_services(self):
        activation = Mock()
        activation.status.return_value={'phase':'idle'}
        activation.runtime.gateway_ready.side_effect=[coordination.NotReady(),None]
        with patch.object(runtime, 'maintenance'), patch.object(runtime, 'verify_platform'), \
                patch.object(runtime.time, 'sleep') as pause:
            runtime._recover(Mock(),activation,'serve')
        pause.assert_called_once_with(5)
        activation.recover.assert_called_once_with()
        activation.runtime.stop.assert_not_called()
