"""Exercise the release CLI and watcher with disposable keys and synthetic runtime files."""

from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import component_update as cli
from component_updates import feed, manifest, signing
from component_updates.client import Client
from component_updates.state import transaction
from component_updates.watch import Watcher

TARGET = dict(model='F008', board='TEST', structure_revision='0', platform='2.0.3', cfs='153')
PLAN = dict(version='1.2.3', sequence=5, notes='Show CFS status', target=TARGET,
            components={name: str(i) * 40 for i, name in enumerate(manifest.COMPONENTS, 1)})
ARM = b'\x7fELF\x01\x01' + bytes(12) + b'\x28\x00'


def fixtures(source):
    for file, content in {
        'klipper/klippy/klippy.py': b'driver',
        'klipper/klippy/.version': b'1',
        'klipper/klippy/chelper/c_helper.so': ARM,
        'touchscreen/k2-unlocked-screen': ARM,
        'touchscreen/backend/service.py': b'backend',
        'touchscreen/backend/component_client.py': b'client',
        'touchscreen/launch.py': b'launch',
        'touchscreen/assets/icon.png': b'icon',
        'touchscreen/integration.json': b'{"profile":"unlocked"}',
        'camera/k2-camera': ARM,
    }.items():
        path = source / file
        for directory in reversed(path.relative_to(source).parents):
            (source / directory).mkdir(mode=0o755, exist_ok=True)
        path.write_bytes(content)
        path.chmod(0o755 if content == ARM else 0o644)


def command(*arguments):
    args = cli.arguments(list(map(str, arguments)))
    with redirect_stdout(io.StringIO()) as result:
        cli.run(args)
    return json.loads(result.getvalue())


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'inputs'
        self.feed = self.root / 'feed'
        self.state = self.root / 'state'
        self.inventory = self.root / 'inventory.json'
        self.key = self.root / 'sign.pem'
        self.public = self.root / 'trusted.pub'
        self.plan = self.root / 'plan.json'
        self.plan.write_bytes(manifest.encode(PLAN))
        self.installed = dict(target=TARGET.copy(), sequence=3,
                              components={name: '0' * 64 for name in manifest.COMPONENTS})
        self.inventory.write_bytes(manifest.encode(self.installed))
        fixtures(self.source)
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'ED25519', '-out', self.key], check=True)
        subprocess.run(['openssl', 'pkey', '-in', self.key, '-pubout', '-out', self.public], check=True)
        self.sign = ['sign', '--plan', self.plan, '--source', self.source,
                     '--private-key', self.key, '--public-key', self.public, '--output', self.feed]
        self.check = ['--local-feed', self.feed, '--public-key', self.public,
                      '--inventory', self.inventory, '--state', self.state]
        self.id = command(*self.sign)['release_id']
        self.raw = self.feed / 'components.json'
        self.sig = self.feed / 'components.json.sig'
        self.data = manifest.decode(self.raw.read_bytes())
        self.client = Client(self.public, self.inventory, self.state, feed.offline(self.feed))

    def resign(self, **values):
        raw = manifest.encode(dict(self.data, **values))
        self.raw.write_bytes(raw)
        self.sig.write_bytes(signing.sign(raw, self.key, self.public))

    def test_full_offline_flow_never_installs(self):
        original = self.inventory.read_bytes()
        self.key.unlink()
        self.assertEqual(hashlib.sha256(self.raw.read_bytes()).hexdigest(), self.id)
        with self.assertRaises(ValueError):
            command('stage', *self.check, '--confirm', self.id)
        offer = command('check', *self.check)
        self.assertEqual(offer['release_id'], self.id)
        self.assertEqual(offer['notes'], PLAN['notes'])
        self.assertEqual(offer['components'], PLAN['components'])
        with self.assertRaises(ValueError):
            command('stage', *self.check, '--confirm', '0' * 64)
        self.assertFalse((self.state / 'staged').exists())
        result = command('stage', *self.check, '--confirm', self.id)
        self.assertEqual(result, dict(event='staged', release_id=self.id, installed=False))
        destination = self.state / 'staged' / self.id
        self.assertEqual(destination.with_suffix('.json').read_bytes(), self.raw.read_bytes())
        self.assertEqual(destination.with_suffix('.json.sig').read_bytes(), self.sig.read_bytes())
        self.assertEqual(len(list(destination.iterdir())), 3)
        for bundle in destination.iterdir():
            self.assertEqual(bundle.read_bytes(), (self.feed / bundle.name).read_bytes())
        self.assertEqual(original, self.inventory.read_bytes())

    def test_public_feed_checks_only_metadata_before_confirmation(self):
        def download(url, timeout):
            self.assertEqual(timeout, 20)
            self.assertTrue(url.startswith(feed.BASE))
            response = io.BytesIO((self.feed / url.removeprefix(feed.BASE)).read_bytes())
            response.status = 200
            return response

        client = Client(self.public, self.inventory, self.state, feed.github)
        with patch('urllib.request.build_opener') as factory:
            fetch = factory.return_value.open
            fetch.side_effect = download
            self.assertEqual(client.check().release_id, self.id)
            metadata = ['components.json', 'components.json.sig']
            self.assertEqual([call.args[0] for call in fetch.call_args_list], [feed.BASE + f for f in metadata])
            self.assertTrue(client.stage(self.id).is_dir())
            payloads = [f'{name}.tar.gz' for name in manifest.COMPONENTS]
            self.assertEqual([call.args[0] for call in fetch.call_args_list],
                             [feed.BASE + f for f in metadata * 2 + payloads])

    def test_changed_release_or_different_signature_before_staging(self):
        self.client.check()
        self.raw.write_bytes(self.raw.read_bytes() + b' ')
        with self.assertRaisesRegex(ValueError, 'signature'):
            self.client.stage(self.id)
        self.resign(sequence=6, notes='Updated notes')
        with self.assertRaisesRegex(ValueError, 'review'):
            self.client.stage(self.id)
        self.assertFalse((self.state / 'staged').exists())

    def test_replay_and_reused_sequence_across_restarts(self):
        command('check', *self.check)
        for sequence in (4, 5):
            self.resign(sequence=sequence, notes='Another release')
            with self.assertRaises(ValueError):
                command('check', *self.check)
        self.resign(sequence=6)
        self.assertEqual(command('check', *self.check)['sequence'], 6)
        (self.state / 'state.json').write_text('corrupt')
        with self.assertRaises(ValueError):
            command('check', *self.check)

    def test_refuse_wrong_target_or_ambiguous_time_before_state_update(self):
        for target in ({'platform': '2.0.4'}, {'model': 'F012'}, {'board': 'OTHER'},
                       {'structure_revision': '1'}, {'cfs': '122'}):
            self.resign(target={**TARGET, **target})
            with self.assertRaises(ValueError):
                self.client.check()
        self.resign()
        for now in (self.data['issued'] - 1, self.data['expires']):
            with patch('time.time', return_value=now), self.assertRaises(ValueError):
                self.client.check()
        self.assertFalse((self.state / 'state.json').exists())

    def test_inventory_decides_the_cfs_revision(self):
        # 154 stands for a later CFS firmware that this updater has never heard of.
        for installed, other in (('153', '113'), ('113', '153'), ('154', '153')):
            with self.subTest(installed=installed):
                self.client.state = self.root / f'state-{installed}'
                self.installed['target']['cfs'] = installed
                self.inventory.write_bytes(manifest.encode(self.installed))
                self.resign(target=dict(TARGET, cfs=other), sequence=6)
                with self.assertRaisesRegex(ValueError, 'Incompatible'):
                    self.client.check()
                self.resign(target=dict(TARGET, cfs=installed), sequence=6)
                self.assertEqual(self.client.check().manifest['target']['cfs'], installed)

    def test_malformed_cfs_revision_is_refused(self):
        for revision in ('', '0', '0153', '153 ', '1.5', 'v153', '12345', 153, None):
            with self.subTest(revision=revision), self.assertRaisesRegex(ValueError, 'CFS firmware'):
                manifest.validate_plan(dict(PLAN, target=dict(TARGET, cfs=revision)))

    def test_unchanged_bytes_do_not_renotify_after_metadata_refresh(self):
        self.installed['components'] = {k: v['sha256'] for k, v in self.data['components'].items()}
        self.inventory.write_bytes(manifest.encode(self.installed))
        self.assertEqual(command('check', *self.check), {'event': 'current'})
        with self.assertRaisesRegex(ValueError, 'Already up to date'):
            self.client.stage(self.id)

    def test_signed_wrong_or_ambiguous_fields_refused(self):
        for key, value in [('schema', True), ('distribution', 'other'), ('channel', 'beta'),
                           ('kind', 'firmware'), ('sequence', False), ('url', 'test'),
                           ('notes', 'bad\x00'), ('components', {})]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                manifest.validate_manifest(dict(self.data, **{key: value}), self.data['issued'])
        for key, value in [('filename', '../camera'), ('sha256', ''), ('size', True),
                           ('size', manifest.MAX_ASSET_SIZE + 1), ('version', 'main')]:
            data = deepcopy(self.data)
            data['components']['camera'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                manifest.validate_manifest(data, self.data['issued'])
        with self.assertRaises(ValueError):
            manifest.decode(b'{"sequence":1,"sequence":2}')

    def test_checks_are_bounded_and_never_download_payloads(self):
        calls = []
        def open_asset(name):
            calls.append(name)
            return feed.offline(self.feed)(name)

        self.client.open_asset = open_asset
        self.client.check()
        self.assertEqual(calls, ['components.json', 'components.json.sig'])
        self.raw.write_bytes(bytes(manifest.MAX_METADATA + 1))
        with self.assertRaisesRegex(ValueError, 'size'):
            self.client.check()
        self.assertEqual(len(calls), 3)

    def test_watcher_delays_and_persists_only_acknowledged_notices(self):
        displayed = []
        with patch('time.monotonic', return_value=100) as clock:
            watcher = Watcher(self.client)
            self.assertIsNone(watcher.poll())
            clock.return_value += 30
            watcher.poll()
            watcher.notify(False, displayed.append)
            self.assertFalse(displayed)
            watcher.notify(True, lambda event: False)
            watcher.notify(True, lambda event: displayed.append(event) is None)
            self.assertEqual([e['release_id'] for e in displayed], [self.id])
            restarted = Watcher(self.client)
            restarted.poll(manual=True)
            restarted.notify(True, displayed.append)
            self.assertEqual(len(displayed), 1)
            self.resign(sequence=6)
            restarted.poll(manual=True)
            self.sig.write_bytes(bytes(64))
            with self.assertRaises(ValueError):
                restarted.poll(manual=True)
            restarted.notify(True, displayed.append)
            self.assertEqual(len(displayed), 1)
            self.assertEqual(restarted.schedule.next_check, clock.return_value + 300)
        self.assertFalse((self.state / 'staged').exists())

    def test_publisher_fails_without_exposing_partial_output(self):
        with self.assertRaises(ValueError):
            command(*self.sign)
        self.sign[-1] = self.root / 'new'
        with self.assertRaises(ValueError):
            command(*self.sign, '--valid-days', '91')
        (self.source / 'camera/k2-camera').unlink()
        with self.assertRaises(ValueError):
            command(*self.sign)
        self.assertFalse(self.sign[-1].exists())

    def test_review_rejects_a_trust_anchor_shipped_with_the_download(self):
        untrusted = self.feed / 'sign.pub'
        untrusted.write_bytes(self.public.read_bytes())
        with self.assertRaisesRegex(ValueError, 'independently trusted'):
            command('check', *self.check, '--public-key', untrusted)
        self.assertFalse(self.state.exists())

    def test_newer_offer_during_staging_cannot_be_forgotten(self):
        self.client.check()
        self.resign(sequence=6)
        new_id = hashlib.sha256(self.raw.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'review'):
            self.client.stage(self.id)
        with self.assertRaisesRegex(ValueError, 'review'):
            self.client.stage(new_id)
        self.resign(sequence=5)
        with self.assertRaisesRegex(ValueError, 'Older'):
            self.client.stage(self.id)
        self.assertFalse((self.state / 'staged').exists())
        self.resign(sequence=6)
        self.assertEqual(self.client.check().release_id, new_id)
        self.assertTrue(self.client.stage(new_id).is_dir())

    def test_preserve_highest_sequence_from_existing_check_state(self):
        self.state.mkdir(mode=0o700)
        (self.state / 'state.json').write_bytes(manifest.encode(dict(
            release_id=self.id, sequence=5, seen_id=self.id)))
        with self.assertRaisesRegex(ValueError, 'review'):
            self.client.stage(self.id)
        self.resign(sequence=4)
        with self.assertRaisesRegex(ValueError, 'Older'):
            self.client.check()
        self.resign(sequence=5)
        self.client.check()
        self.assertTrue(self.client.stage(self.id).is_dir())
        self.assertEqual(manifest.decode((self.state / 'state.json').read_bytes())['seen_id'], self.id)

    def test_ineligible_signed_offer_clears_notice_until_normal_interval(self):
        with patch('time.monotonic', return_value=100):
            watcher = Watcher(self.client)
            watcher.poll(manual=True)
            with patch('time.time', return_value=self.data['expires']), self.assertRaisesRegex(ValueError, 'Expired'):
                watcher.poll(manual=True)
            watcher.notify(True, self.fail)
            self.assertEqual(watcher.schedule.next_check, 100 + 43200)
            self.resign(target={**TARGET, 'platform': '2.1.0'})
            with self.assertRaisesRegex(ValueError, 'Incompatible'):
                watcher.poll(manual=True)
            self.assertEqual(watcher.schedule.next_check, 100 + 43200)

    def test_missing_feed_waits_but_network_failure_retries(self):
        self.client.open_asset = feed.github
        with patch('urllib.request.build_opener') as factory, patch('time.monotonic', return_value=100):
            watcher = Watcher(self.client)
            for status, expected in ((404, 43200), (410, 43200), (503, 300)):
                factory.return_value.open.side_effect = urllib.error.HTTPError(
                    feed.BASE, status, 'status', {}, io.BytesIO())
                with self.subTest(status=status), self.assertRaisesRegex((ValueError, OSError), f'HTTP {status}'):
                    watcher.poll(manual=True)
                self.assertEqual(watcher.schedule.next_check, 100 + expected)
            factory.return_value.open.side_effect = TimeoutError()
            with self.assertRaisesRegex((OSError, ValueError), 'Cannot download'):
                watcher.poll(manual=True)
            self.assertEqual(watcher.schedule.next_check, 100 + 300)

    def test_busy_state_during_notice_retries_in_five_minutes(self):
        delays = []
        with patch('time.monotonic', return_value=0) as clock, patch('time.sleep') as sleep, \
                patch.object(cli, 'emit', side_effect=[BlockingIOError('busy'), True]) as emit, \
                patch.object(cli.sys, 'stderr', io.StringIO()):
            def advance(seconds):
                delays.append(seconds)
                if len(delays) == 3:
                    raise KeyboardInterrupt
                clock.return_value += seconds

            sleep.side_effect = advance
            with patch.object(self.client, 'check', wraps=self.client.check) as check:
                with self.assertRaises(KeyboardInterrupt):
                    cli.watch(self.client)
                check.assert_called_once_with()
        self.assertEqual(delays[:2], [30, 300])
        self.assertEqual(emit.call_count, 2)
        self.assertEqual(manifest.decode((self.state / 'state.json').read_bytes())['seen_id'], self.id)

    def test_pending_notice_expires_before_display(self):
        watcher = Watcher(self.client)
        watcher.poll(manual=True)
        with patch('time.time', return_value=self.data['expires']), self.assertRaisesRegex(ValueError, 'Expired'):
            watcher.notify(True, self.fail)
        watcher.notify(True, self.fail)
        self.assertIsNone(watcher.poll())

    def test_lock_contention_does_not_drop_pending_notice(self):
        watcher = Watcher(self.client)
        watcher.poll(manual=True)
        with transaction(self.state), self.assertRaises(BlockingIOError):
            watcher.notify(True, self.fail)
        displayed = []
        watcher.notify(True, lambda event: displayed.append(event['release_id']) is None)
        watcher.notify(True, self.fail)
        self.assertEqual(displayed, [self.id])

    def test_delayed_notice_rechecks_inventory(self):
        watcher = Watcher(self.client)
        watcher.poll(manual=True)
        watcher.notify(False, self.fail)
        self.installed['components'] = {k: v['sha256'] for k, v in self.data['components'].items()}
        self.inventory.write_bytes(manifest.encode(self.installed))
        watcher.notify(True, self.fail)
        self.assertIsNone(watcher.poll())
        self.assertIsNone(manifest.decode((self.state / 'state.json').read_bytes())['seen_id'])


class TransportTest(unittest.TestCase):
    def test_download_requires_a_complete_response(self):
        with patch('urllib.request.build_opener') as factory:
            response = io.BytesIO(b'partial')
            response.status = 206
            factory.return_value.open.return_value = response
            with self.assertRaisesRegex(ValueError, 'status'), feed.github('components.json'):
                self.fail('Partial response accepted')
            self.assertTrue(response.closed)

    def test_only_release_https_redirects(self):
        redirect = feed.ReleaseRedirect()
        request = urllib.request.Request(feed.BASE + 'components.json')
        for url in ('http://github.com' + feed.REPOSITORY + 'download/file',
                    'https://github.com/other/repo/releases/download/file',
                    'https://untrusted.example/file'):
            with self.assertRaises(ValueError):
                redirect.redirect_request(request, None, 302, '', {}, url)
        allowed = 'https://release-assets.githubusercontent.com/download'
        self.assertEqual(redirect.redirect_request(request, None, 302, '', {}, allowed).full_url, allowed)
