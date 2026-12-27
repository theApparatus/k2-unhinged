#!/usr/bin/env python3
"""Exercise a supplied touchscreen checkout with a real updater socket and synthetic services."""

import argparse
import hashlib
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'tests'))
import test_component_update as fixture
from component_updates import activation, bundles, manifest
from test_component_supervisor import ComponentJobs


class ScreenFlow(unittest.TestCase):
    def setUp(self):
        from test_service import Service, status
        from system_api import SystemAPI

        fixture.ReleaseTest.setUp(self)
        self.runtime = Mock()
        self.activation = activation.Activation(self.client, self.root / 'runtimes', self.runtime)
        (self.source / 'klipper/klippy/klippy.py').write_bytes(b'initial driver')
        for name in manifest.COMPONENTS:
            archive = self.root / (name + '.tar.gz')
            bundles.build_bundle(name, self.source / name, archive)
            self.installed['components'][name] = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.inventory.write_bytes(manifest.encode(self.installed))
        self.inventory.chmod(0o600)
        self.original = self.activation.enroll(self.source)
        ComponentJobs.start_server(self)
        cfg = self.root / 'touchscreen.cfg'
        cfg.write_text('[integration]\nprofile = unlocked\n')
        with patch.dict(os.environ, K2_UNHINGED_COMPONENTS='1'):
            self.screen = Service(cfg)
        self.screen.connected = True
        self.screen.first_run_required = False
        self.screen.status = status()
        self.screen.component_client.api = SystemAPI(str(self.path))

    def submit(self, action, **extras):
        self.screen.run_software_action(dict(action=action, request_id=7, **extras))
        return self.screen.software_response

    def finish(self):
        self.manager.worker.join(5)
        self.assertFalse(self.manager.worker.is_alive())
        self.screen.component_client.call('status')
        return self.screen.snapshot()['software']

    def test_idle_notice_then_confirm_install_and_restore(self):
        self.manager.watcher.schedule.next_check = 0
        self.manager.check()
        self.screen.component_client.call('status')
        offered = self.screen.snapshot()['software']
        self.assertEqual(offered['release_id'], self.id)
        self.assertIn('Klipper', self.submit('update_details', release_id=self.id)['notes'])
        self.assertFalse((self.state / 'staged').exists())
        self.assertIn('error', self.submit('update_install', release_id=self.id))
        self.assertFalse(self.runtime.method_calls)
        self.assertNotIn('error', self.submit('update_install', release_id=self.id, confirmed=True))
        installed = self.finish()
        self.assertEqual(installed['installed_version'], '1.2.3')
        self.assertEqual(installed['rollback_id'], self.original)
        self.assertEqual(len(list((self.state / 'staged' / self.id).glob('*.tar.gz'))), 3)
        self.assertNotIn('error', self.submit('update_rollback', release_id=self.original, confirmed=True))
        restored = self.finish()
        self.assertNotIn('rollback_id', restored)
        self.assertEqual(restored['installed_version'], 'Original')
        self.assertEqual(self.client._installed(), self.installed)

    def test_failed_trial_restores_and_reports_to_reconnected_screen(self):
        self.runtime.health.side_effect = [ValueError('camera'), None]
        self.assertEqual(self.submit('update_check')['release_id'], self.id)
        self.submit('update_install', release_id=self.id, confirmed=True)
        result = self.finish()
        self.assertIn('restored', result['message'])
        self.assertEqual(self.client._installed(), self.installed)
        self.runtime.stop_failed.assert_called_once_with()
        self.runtime.resume.assert_called_once_with()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('touchscreen', type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.touchscreen.resolve() / 'tests'))
    unittest.main(argv=[sys.argv[0]], defaultTest='ScreenFlow', verbosity=2)
