"""Run the real update protocol with signed fixtures and simulated printer services."""

import json
import os
from pathlib import Path
import socket
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_component_activation as fixtures
from component_updates import server
from component_updates.supervisor import Supervisor, maintenance


class ComponentJobs(unittest.TestCase):
    def setUp(self):
        fixtures.ActivationTest.setUp(self)
        self.start_server()

    def start_server(self):
        self.lock = self.root / 'packages'
        self.manager = Supervisor(self.activation, lambda: maintenance(self.lock))
        self.path = self.root / 'rpc'
        self.server = server.LocalServer(self.path, self.manager, os.getuid(), os.getgid())
        self.addCleanup(self.server.server_close)
        if not hasattr(socket, 'SO_PEERCRED'):
            # The printer uses Linux peer credentials. Simulate those on the macOS build host.
            peer = patch.object(server, 'peer_uid', return_value=os.getuid())
            peer.start()
            self.addCleanup(peer.stop)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        self.thread.start()
        self.addCleanup(self.server.shutdown)

    def rpc(self, name, params=None, fail=False, *, sent=None):
        request = dict(version=1, method='components.' + name)
        if params is not None:
            request['params'] = params
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(5)
            conn.connect(str(self.path))
            conn.sendall(json.dumps(request).encode() + b'\n')
            if sent is not None:
                sent.set()
            with conn.makefile('rb') as incoming:
                reply = json.loads(incoming.readline())
        if fail:
            self.assertIn('error', reply)
            return reply['error']['message']
        self.assertIn('result', reply)
        return reply['result']

    def wait(self):
        self.manager.worker.join(5)
        self.assertFalse(self.manager.worker.is_alive())
        return self.rpc('status')

    def confirmed(self):
        state = self.rpc('check')
        return dict(release_id=state['offer']['release_id'], token=state['token'], confirmed=True)

    def test_check_is_read_only_install_rollback_and_replay(self):
        params = self.confirmed()
        self.assertFalse(self.runtime.method_calls)
        self.rpc('install', dict(params, confirmed=1), fail=True)
        self.rpc('install', dict(params, token='0' * 64), fail=True)
        self.rpc('install', dict(params, release_id='0' * 64), fail=True)
        self.assertFalse(self.runtime.method_calls)
        self.assertTrue(self.rpc('install', params)['stage'])
        result = self.wait()
        self.assertEqual(result['installed_version'], '1.2.3')
        self.assertEqual(result['rollback_id'], self.original)
        self.assertNotIn('offer', result)
        self.rpc('install', params, fail=True)
        rollback = dict(params, release_id=self.original)
        self.rpc('rollback', rollback, fail=True)
        self.rpc('rollback', dict(rollback, token=result['token']))
        restored = self.wait()
        self.assertEqual(restored['installed_version'], 'Original')
        self.assertNotIn('rollback_id', restored)
        self.assertEqual(self.runtime.resume.call_count, 2)

    def test_new_checks_and_job_replays_blocked_during_trial(self):
        entered, leave = threading.Event(), threading.Event()
        self.runtime.health.side_effect = lambda: (entered.set(), leave.wait(4))
        params = self.confirmed()
        self.rpc('install', params)
        try:
            self.assertTrue(entered.wait(3))
            self.assertTrue(self.rpc('status')['stage'])
            self.rpc('check', fail=True)
            self.rpc('install', params, fail=True)
            with self.assertRaises(ValueError), maintenance(self.lock):
                self.fail('Shared package lock released during trial')
        finally:
            leave.set()
        self.assertEqual(self.wait()['installed_version'], '1.2.3')
        self.assertEqual(self.runtime.stop.call_count, 1)

    def test_automatic_restore_and_recovery_failure_are_distinct(self):
        self.runtime.health.side_effect = [ValueError('camera failed'), None]
        self.rpc('install', self.confirmed())
        restored = self.wait()
        self.assertEqual(restored['installed_version'], 'Original')
        self.assertIn('restored', restored['message'].lower())
        self.runtime.health.side_effect = ValueError('cannot start')
        self.rpc('install', self.confirmed())
        blocked = self.wait()
        self.assertEqual(blocked['stage'], 'Recovery needed')
        self.assertNotIn('token', blocked)
        self.rpc('check', fail=True)

    def automatic_check(self, fail=None):
        """Run one scheduled check, optionally with an unavailable feed."""
        self.manager.watcher.schedule.next_check = 0
        with patch.object(self.client, 'check', side_effect=fail, wraps=self.client.check):
            if fail:
                with self.assertRaises(type(fail)):
                    self.manager.check()
            else:
                self.manager.check()
        return self.rpc('status')

    def test_next_successful_automatic_check_clears_a_check_error(self):
        self.assertIn('Feed offline', self.automatic_check(ValueError('Feed offline'))['message'])
        # A retry that is not due proves nothing.
        self.manager.check()
        self.assertIn('Feed offline', self.rpc('status')['message'])
        state = self.automatic_check()
        self.assertEqual(state['message'], '')
        self.assertEqual(state['offer']['release_id'], self.id)

    def test_check_errors_never_replace_a_job_result(self):
        self.rpc('install', self.confirmed())
        self.assertEqual(self.wait()['message'], 'Component update installed.')
        self.assertIn('Feed offline', self.automatic_check(ValueError('Feed offline'))['message'])
        self.assertEqual(self.automatic_check()['message'], 'Component update installed.')

    def test_failed_recovery_warning_survives_automatic_checks(self):
        self.runtime.health.side_effect = ValueError('cannot start')
        self.rpc('install', self.confirmed())
        self.assertIn('Do not print', self.wait()['message'])
        self.assertIn('Do not print', self.automatic_check(ValueError('Feed offline'))['message'])

    def test_preflight_and_shared_maintenance_lock(self):
        params = self.confirmed()
        with maintenance(self.lock):
            self.rpc('install', params)
            self.assertIn('maintenance', self.wait()['message'])
        self.runtime.preflight.side_effect = ValueError('Wait for the bed to cool')
        self.rpc('install', self.confirmed())
        self.assertIn('bed', self.wait()['message'])
        self.runtime.stop.assert_not_called()

    def test_only_the_screen_can_request_fixed_operations(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o660)
        self.rpc('automatic', fail=True)
        self.rpc('check', dict(url='ignored'), fail=True)
        self.rpc('status', dict(path='ignored'), fail=True)
        # Authorization precedes reading the request. Let sendall finish before
        # reporting the wrong UID so the client can observe the denial.
        sent = threading.Event()

        def other_user(connection):
            self.assertTrue(sent.wait(5), 'Client did not send the request')
            return os.getuid() + 1

        with patch.object(server, 'peer_uid', side_effect=other_user), \
                patch.object(self.manager, 'request', wraps=self.manager.request) as dispatch:
            self.assertIn('Touchscreen', self.rpc('status', fail=True, sent=sent))
            dispatch.assert_not_called()
        self.assertFalse(self.runtime.method_calls)
