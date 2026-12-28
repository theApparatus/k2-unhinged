"""Synthetic Klippy replies, OpenRC transitions and loopback camera checks only."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from component_updates import printer, readiness


def status(loaded=-1, address=1):
    start = 4 * (address - 1)
    slots = [dict(index=i, external=i == start + 4, loaded=i == loaded, present=True,
                  rfid_reading=False, rfid_pending=False) for i in range(start, start + 5)]
    box = dict(startup_phase='ready', driver_ready=True, data_ready=True, cfs_ready=True,
               operation=None, recovery=dict(blocked=False), cut_unfinished=False,
               rfid_insert_reading_enabled=False, rfid_startup_reading_enabled=False,
               boxes=[dict(address=address, slots=list(range(start, start + 4)), online=True, status='OK', state='IDLE', fault=None)],
               slots=slots, loaded_slot=loaded, filament_detected=loaded >= 0, filament_sensor_error=None,
               load_path=dict(source_slot=loaded if loaded >= 0 else None))
    return {
        'webhooks': dict(state='ready'), 'print_stats': dict(state='standby'),
        'virtual_sdcard': dict(is_active=False, file_path=None),
        'idle_timeout': dict(state='Idle'), 'pause_resume': dict(is_paused=False),
        'manual_probe': dict(is_active=False), 'nozzle_brush': dict(stage='idle'),
        'motor_control': dict(motor_ready=True, is_homing=False, line_hold=False, cut=dict(active=False),
                              serial485_transport_ready=True, nozzle_transport_ready=True),
        'configfile': dict(save_config_pending=False, warnings=[]),
        'motion_report': dict(live_velocity=0., live_extruder_velocity=0.),
        **{key: dict(temperature=20., target=0, power=0.) for key in readiness.HEATERS},
        readiness.HEAD: dict(filament_detected=loaded >= 0), 'box': box,
        'box_api': dict(backend_ready=True, active_request_id=None),
        readiness.BUS: dict(connected=True, request_worker_alive=True, line_fault=None,
                            blocked_cfs_masks=[], rx_frames=100, **dict.fromkeys(readiness.COUNTERS, 0)),
    }


class PrinterReadinessTests(unittest.TestCase):
    def test_one_cfs_with_consistent_loaded_or_empty_path(self):
        for slot in range(-1, 4):
            readiness.check_status(status(slot))

    def test_single_cfs_uses_global_slots_at_its_actual_address(self):
        for address in (2, 3, 4):
            first = (address - 1) * 4
            for slot in (-1, *range(first, first + 4)):
                with self.subTest(address=address, slot=slot):
                    readiness.check_status(status(slot, address))

    def test_refuse_mismatched_or_ambiguous_cfs_slots(self):
        for slot in (0, 3, 8, None):
            state = status(4, 2)
            state['box']['loaded_slot'] = slot
            with self.subTest(slot=slot), self.assertRaises(ValueError):
                readiness.check_status(state)
        for address in (0, True, 5):
            with self.subTest(address=address), self.assertRaises(ValueError):
                readiness.check_status(status(-1, address))
        state = status(4, 2)
        state['box']['slots'][0]['index'] = 0
        with self.assertRaises(ValueError):
            readiness.check_status(state)
        state = status(0, 1)
        state['box']['boxes'][0]['slots'] = [4, 5, 6, 7]
        with self.assertRaises(ValueError):
            readiness.check_status(state)

    def test_incomplete_status_fails_closed(self):
        for group, fields in readiness.OBJECTS.items():
            for field in fields:
                incomplete = status(1)
                del incomplete[group][field]
                with self.subTest(group=group, field=field), self.assertRaises(ValueError):
                    readiness.check_status(incomplete)

    def test_rejects_activity_faults_and_inconsistent_sensor_data(self):
        invalid = [
            ('print_stats', 'state', 'printing'), ('print_stats', 'state', 'paused'),
            ('virtual_sdcard', 'file_path', 'queued.gcode'), ('virtual_sdcard', 'is_active', True),
            ('idle_timeout', 'state', 'Printing'), ('manual_probe', 'is_active', True),
            ('pause_resume', 'is_paused', True), ('nozzle_brush', 'stage', 'brushing'),
            ('configfile', 'save_config_pending', True), ('motor_control', 'is_homing', True),
            ('motor_control', 'line_hold', True), ('motor_control', 'cut', dict(active=True)),
            ('motor_control', 'nozzle_transport_ready', False),
            ('motion_report', 'live_velocity', 10), ('motion_report', 'live_extruder_velocity', -1),
            ('extruder', 'target', 180), ('extruder', 'temperature', 60), ('extruder', 'power', 0.1),
            ('heater_bed', 'temperature', 65), ('heater_generic chamber_heater', 'power', False),
            ('heater_bed', 'temperature', float('nan')), ('box', 'driver_ready', False),
            ('box', 'boxes', []), ('box', 'data_ready', False), ('box', 'operation', {}),
            ('box', 'cut_unfinished', True), ('box', 'loaded_slot', False),
            ('box', 'loaded_slot', 4), ('box_api', 'active_request_id', 'request'),
            (readiness.HEAD, 'filament_detected', None), ('box', 'filament_detected', False),
            (readiness.BUS, 'line_fault', 'flooded'), (readiness.BUS, 'blocked_cfs_masks', [1]),
            (readiness.BUS, 'connected', False), (readiness.BUS, 'request_worker_alive', False),
            (readiness.BUS, 'crc_errors', -1), (readiness.BUS, 'crc_errors', True), ('box', 'load_path', dict(source_slot=2)),
        ]
        for group, field, value in invalid:
            state = status(1)
            state[group][field] = value
            with self.subTest(group=group, field=field, value=value), self.assertRaises(ValueError):
                readiness.check_status(state)
        for key, field, value in (('boxes', 'fault', {}), ('boxes', 'online', False),
                                  ('slots', 'loaded', True), ('slots', 'rfid_pending', True)):
            state = status()
            state['box'][key][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                readiness.check_status(state)

    def observe(self, *samples):
        """Feed one status per query and return the time spent watching the bus."""
        replies = [dict(eventtime=10, status=sample) for sample in samples]
        with patch.object(readiness.socket, 'socket'), patch.object(readiness, '_query', side_effect=replies), \
                patch.object(readiness.time, 'clock_gettime', return_value=11), \
                patch.object(readiness.time, 'sleep') as sleep:
            readiness.check_klipper()
        return sum(call.args[0] for call in sleep.call_args_list)

    @staticmethod
    def bus(frames, **changes):
        state = status()
        state[readiness.BUS].update(rx_frames=frames, **changes)
        return state

    def test_old_communication_errors_do_not_block_a_steady_connection(self):
        for field in readiness.COUNTERS:
            with self.subTest(field=field):
                waited = self.observe(self.bus(100, **{field: 7}), self.bus(102, **{field: 7}))
                # Two of the driver's 5 second idle polls.
                self.assertGreaterEqual(waited, 10)

    def test_new_communication_errors_block(self):
        for field in readiness.COUNTERS:
            for old in (0, 7):
                with self.subTest(field=field, old=old), self.assertRaisesRegex(ValueError, 'cable'):
                    self.observe(self.bus(100, **{field: old}), self.bus(102, **{field: old + 1}))

    def test_silent_or_restarted_connection_blocks(self):
        for frames in (100, 3):
            with self.subTest(frames=frames), self.assertRaisesRegex(ValueError, 'cable'):
                self.observe(self.bus(100), self.bus(frames))
        with self.assertRaisesRegex(ValueError, 'cable'):
            self.observe(self.bus(100, crc_errors=7), self.bus(102))

    def test_active_fault_blocks_at_either_end_of_the_window(self):
        for fault in (dict(line_fault='flooded'), dict(blocked_cfs_masks=[2]), dict(connected=False)):
            for samples in ([self.bus(100, **fault)], [self.bus(100), self.bus(102, **fault)]):
                with self.subTest(fault=fault, samples=len(samples)), self.assertRaisesRegex(ValueError, 'cable'):
                    self.observe(*samples)

    def test_fresh_direct_query_only_and_rejects_stale_or_truncated_reply(self):
        reply, later = (json.dumps(dict(id=1, result=dict(eventtime=10, status=self.bus(n)))).encode()
                        for n in (100, 102))
        with patch.object(readiness.socket, 'socket') as factory, patch.object(readiness.time, 'sleep'), \
                patch.object(readiness.time, 'clock_gettime', return_value=11) as clock:
            client = factory.return_value.__enter__.return_value
            client.recv.side_effect = [reply, b'\x03', later, b'\x03']
            readiness.check_klipper()
            sent = client.sendall.call_args.args[0]
            self.assertEqual(json.loads(sent[:-1])['method'], 'objects/query')
            self.assertEqual(sent[-1:], b'\x03')
            clock.return_value = 17
            for chunks in ([reply, b'\x03'], [reply, b''], [b'bad\x03'], [b'x' * 4096] * 17):
                client.recv.side_effect = chunks
                with self.assertRaises(ValueError):
                    readiness.check_klipper()


class ServiceControlTests(unittest.TestCase):
    def setUp(self):
        self.runtime = printer.Printer(Path('/test/current'))
        self.active = set((*printer.SERVICES, printer.JOBS))
        self.changes = []
        self.rc = self.enterContext(patch.object(printer, '_rc', side_effect=self.command))
        self.live = self.enterContext(patch.object(printer, 'check_klipper'))
        self.policy = self.enterContext(patch.object(printer, '_runtime', return_value=('', None)))
        self.enterContext(patch.object(printer.time, 'sleep'))
        self.local = self.enterContext(patch.object(printer, 'check_screen'))

    def command(self, name, action):
        if action == 'status':
            return 0 if name in self.active else 3
        self.changes.append((name, action))
        if action == 'stop':
            self.active.remove(name)
        else:
            self.assertEqual(action, 'start')
            self.active.add(name)
        return 0

    def test_jobs_blocked_until_explicit_resume_and_repeated_resume_is_safe(self):
        self.runtime.preflight()
        self.assertEqual(self.changes, [])
        self.runtime.stop()
        self.assertEqual(self.changes[0], (printer.JOBS, 'stop'))
        self.assertEqual(self.changes[-1], ('k2-klipper', 'stop'))
        self.assertEqual(self.live.call_count, 3)
        self.runtime.start()
        self.live.side_effect = [ValueError('starting'), None]
        self.runtime.health()
        self.assertNotIn(printer.JOBS, self.active)
        self.runtime.resume()
        self.runtime.resume()
        self.assertEqual(self.changes[-1], (printer.JOBS, 'start'))

    def test_new_local_operation_prevents_stopping_screen(self):
        self.runtime.preflight()
        self.local.side_effect = [None, ValueError('finish local operations')]
        with self.assertRaisesRegex(ValueError, 'local operations'):
            self.runtime.stop()
        self.assertEqual(self.changes, [(printer.JOBS,'stop')])
        self.runtime.recover_stop()
        self.assertEqual(self.active, {*printer.SERVICES, printer.JOBS})

    def test_activity_after_stopping_submissions_never_stops_klipper(self):
        self.runtime.preflight()
        self.live.side_effect = [None, ValueError('busy')]
        with self.assertRaisesRegex(ValueError, 'busy'):
            self.runtime.stop()
        self.runtime.recover_stop()
        self.assertNotIn(('k2-klipper', 'stop'), self.changes)
        self.assertEqual(self.active, {*printer.SERVICES, printer.JOBS})

    def test_failed_trial_rejects_loaded_file_before_any_stop(self):
        self.active.remove(printer.JOBS)
        loaded = status()
        loaded['virtual_sdcard']['file_path'] = 'queued.gcode'
        with patch.object(readiness, 'KLIPPY') as path, \
                patch.object(readiness, '_sample', side_effect=lambda validate:validate(loaded)):
            path.is_socket.return_value = True
            with self.assertRaisesRegex(ValueError, 'loaded'):
                self.runtime.stop_failed()
        self.assertEqual(self.changes, [])

    def test_failed_trial_requires_closed_jobs_and_can_stop_partial_services(self):
        with self.assertRaises(ValueError):
            self.runtime.stop_failed()
        self.active = {'k2-klipper'}
        self.runtime.stop_failed()
        self.runtime.stop_failed()
        self.assertEqual(self.active, set())
        self.live.assert_not_called()

    def test_unauthenticated_rtsp_stops_camera_without_waiting(self):
        self.active.remove(printer.JOBS)
        self.policy.side_effect = printer.CameraPolicyError('unprotected')
        with self.assertRaisesRegex(ValueError, 'unprotected'):
            self.runtime.health()
        self.assertNotIn('k2-camera', self.active)
        self.assertNotIn(printer.JOBS, self.active)

    def test_timeout_and_unknown_openrc_status_never_resume_jobs(self):
        self.active.remove(printer.JOBS)
        self.live.side_effect = ValueError('unready')
        with patch.object(printer.time, 'monotonic', side_effect=[0, 91]), self.assertRaises(ValueError):
            self.runtime.health()
        self.rc.side_effect = lambda *_: 1
        with self.assertRaises(ValueError):
            self.runtime.start()
        self.assertNotIn(printer.JOBS, self.active)

    def test_unknown_service_state_cannot_trigger_service_commands(self):
        self.rc.return_value = 1
        self.rc.side_effect = None
        with self.assertRaises(ValueError):
            self.runtime.resume()
        self.rc.assert_called_once_with(printer.JOBS, 'status')

    def test_process_identity_requires_exact_entry_and_single_instance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            different = root / 'other'
            different.mkdir()
            script = root / 'service.py'
            native = root / 'screen'
            for entry in (script, native, different / script.name):
                entry.touch()
            proc = root / '100'
            proc.mkdir()
            args = proc / 'cmdline'
            args.write_bytes(b'python3\0-B\0' + bytes(script) + b'\0')
            (proc / 'exe').symlink_to(native)
            user = Mock(pw_uid=os.getuid())
            with patch.object(printer, 'PROC', root), patch.object(printer.pwd, 'getpwnam', return_value=user):
                self.assertEqual(printer._process('touchscreen', script), proc)
                self.assertEqual(printer._process('touchscreen', native), proc)
                with self.assertRaises(ValueError):
                    printer._process('touchscreen', different / script.name)
                (root / '101').mkdir()
                (root / '101/cmdline').write_bytes(args.read_bytes())
                with self.assertRaises(ValueError):
                    printer._process('touchscreen', script)


class CameraTests(unittest.TestCase):
    def test_camera_config_must_be_regular_and_explicitly_disable_rtsp(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / 'camera.cfg'
            with patch.object(printer, 'CAMERA', cfg):
                cfg.write_text('[camera]\nrtsp_listen =\n')
                self.assertEqual(printer._camera_endpoint(), '')
                cfg.write_text('[camera]\n')
                self.assertEqual(printer._camera_endpoint(), '127.0.0.1:8554')
                cfg.write_text('[camera]\n' + '#' * 8193)
                with self.assertRaises(ValueError):
                    printer._camera_endpoint()

    def test_challenge_only_over_loopback_without_credentials(self):
        with patch.object(printer.socket, 'socket') as factory:
            printer._require_auth('')
            with self.assertRaises(ValueError):
                printer._require_auth('192.0.2.1:8554')
            factory.assert_not_called()
            client = factory.return_value.__enter__.return_value
            client.recv.return_value = b'RTSP/1.0 401 Unauthorized\r\n'
            printer._require_auth('0.0.0.0:8554')
            client.connect.assert_called_once_with(('127.0.0.1', 8554))
            self.assertNotIn(b'Authorization', client.sendall.call_args.args[0])
            client.recv.return_value = b'RTSP/1.0 200 OK\r\n'
            with self.assertRaises(printer.CameraPolicyError):
                printer._require_auth('127.0.0.1:8554')

    def test_protection_file_must_be_private_and_outside_served_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            data = proc / 'printer_data'
            data.mkdir()
            current = proc / 'releases/current'
            (proc / 'cmdline').write_bytes(b'camera\0-c\0' + bytes(printer.CAMERA) + b'\0')
            key = proc / 'private'
            key.touch(mode=0o600)
            (proc / 'environ').write_bytes(b'K2_CAMERA_RTSP_PASSWORD_FILE=' + bytes(key) + b'\0')
            user = Mock(pw_uid=os.getuid(), pw_gid=os.getgid())
            with patch.object(printer, 'DATA', data), patch.object(printer.pwd, 'getpwnam', return_value=user), \
                    patch.object(printer, '_camera_endpoint', return_value='0.0.0.0:8554'):
                self.assertEqual(printer._camera_policy(proc, current)[0], '0.0.0.0:8554')
                key.chmod(0o644)
                with self.assertRaises(ValueError):
                    printer._camera_policy(proc, current)
                key.chmod(0o600)
                with patch.object(printer, 'DATA', proc), self.assertRaises(ValueError):
                    printer._camera_policy(proc, current)
