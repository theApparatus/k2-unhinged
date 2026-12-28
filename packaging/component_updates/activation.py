"""Switch a complete component set under the caller's printer maintenance lock."""

import hashlib
import logging
import os
from pathlib import Path
import tempfile

from . import coordination, generations, signing, staging
from .client import Offer, eligible
from .manifest import (COMPONENTS, DIGEST, MAX_METADATA, decode, encode, fields, matches,
                       require, validate_inventory)
from .state import save, transaction


class TrialRestored(ValueError):
    """The candidate failed after selection. The restored set passed health checks."""


def _read(path, limit=MAX_METADATA):
    with generations.open_regular(path) as stream:
        raw = stream.read(limit + 1)
    require(0 < len(raw) <= limit, 'Invalid component record size')
    return raw


def _save(path, value):
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        save(path, encode(value), directory)
    finally:
        os.close(directory)


def _staged(client, release_id):
    require(matches(release_id, DIGEST), 'Invalid component release ID')
    directory = client.state / 'staged'
    generations.check_directory(directory, (0o700,))
    path = directory / release_id
    raw = _read(path.with_suffix('.json'))
    signature = _read(path.with_suffix('.json.sig'), 64)
    signing.verify(raw, signature, client.public_key)
    require(hashlib.sha256(raw).hexdigest() == release_id, 'Staged manifest changed')
    return Offer(release_id, decode(raw), raw, signature)


def _validate_record(record):
    fields(record, ('id', 'tree', 'inventory', 'version', 'components'))
    require(matches(record['id'], DIGEST) and matches(record['tree'], DIGEST),
            'Invalid component generation')
    validate_inventory(record['inventory'])
    fields(record['components'], COMPONENTS)


def _link(record):
    return 'releases/' + record['id']


class Activation:
    """The caller holds the maintenance lock. Runtime callbacks raise on failure."""

    def __init__(self, client, root: Path, runtime, *, gate=None, require_gateway=False, verify_runtime=None):
        self.client = client
        self.root = root
        self.runtime = runtime
        self.gate = gate
        self.require_gateway = require_gateway
        self.verify_runtime = verify_runtime
        self.journal = client.state / 'activation.json'
        self.current = self.root / 'current'

    def _read_journal(self):
        journal = decode(_read(self.journal))
        fields(journal, ('current', 'previous', 'pending', 'phase'))
        phase = journal['phase']
        require(phase in ('enrolling', 'idle', 'stopping', 'trial', 'resuming'),
                'Unknown component activation phase')
        require((journal['pending'] is not None) == (phase in ('stopping', 'trial')),
                'Inconsistent component activation phase')
        _validate_record(journal['current'])
        for key in ('previous', 'pending'):
            if journal[key] is not None:
                _validate_record(journal[key])
                require(journal[key]['inventory']['target'] == journal['current']['inventory']['target'],
                        'Incompatible runtime target')
        generations.check_directory(self.root, (0o711, 0o755))
        generations.check_directory(self.root / 'releases')
        expected = [_link(journal['current'])]
        if phase == 'trial':
            expected.append(_link(journal['pending']))
        if phase != 'enrolling' or os.path.lexists(self.current):
            require(self.current.is_symlink() and os.readlink(self.current) in expected,
                    'Unexpected active component link')
        return journal

    def _verify(self, record):
        directory = self.root / _link(record)
        require(generations.fingerprint(directory) == record['tree'], 'Installed runtime changed')
        generations.settle_times(directory)
        if self.verify_runtime:
            self.verify_runtime(directory)
        if self.require_gateway:
            coordination.compatible(directory)

    def _collect(self):
        try:
            journal = self._read_journal()
            if journal['phase'] == 'idle':
                keep = {journal[key]['id'] for key in ('current', 'previous') if journal[key]}
                generations.collect(self.root, keep)
        except (ValueError, OSError):
            # A cleanup failure must never change the result of a confirmed trial.
            logging.warning('Component storage cleanup incomplete. Check retained runtimes.')

    def _active(self):
        journal = self._read_journal()
        require(journal['phase'] == 'idle', 'Recover the interrupted component update first')
        self._verify(journal['current'])
        require(decode(_read(self.client.inventory)) == journal['current']['inventory'],
                'Installed component inventory changed')
        return journal

    def _select(self, record):
        with tempfile.TemporaryDirectory(dir=self.root) as temporary:
            link = Path(temporary) / 'current'
            link.symlink_to(_link(record))
            link.replace(self.current)
            generations.sync_directory(self.root)

    def status(self):
        with transaction(self.client.state):
            journal = self._read_journal()
            active, previous, pending = (journal[k] for k in ('current', 'previous', 'pending'))
            return dict(current=active['id'], previous=previous and previous['id'],
                        pending=pending and pending['id'], phase=journal['phase'],
                        version=active['version'], previous_version=previous and previous['version'],
                        component_versions=active['components'])

    def enroll(self, source: Path):
        """Copy an operator-verified baseline without starting or stopping services."""
        with transaction(self.client.state):
            require(not os.path.lexists(self.journal) and not os.path.lexists(self.current),
                    'A component installation already exists')
            inventory = decode(_read(self.client.inventory))
            validate_inventory(inventory)
            generations.initialize(self.root)
            identity = hashlib.sha256(b'baseline\0' + encode(inventory)).hexdigest()
            tree = generations.prepare(self.root, identity, inventory, source, baseline=True)
            baseline = dict(id=identity, tree=tree, inventory=inventory, version='Original',
                            components=inventory['components'])
            self._verify(baseline)
            journal = dict(phase='enrolling', current=baseline, previous=None, pending=None)
            _save(self.journal, journal)
            self._select(baseline)
            _save(self.journal, dict(journal, phase='idle'))
            return identity

    def _candidate(self, offer):
        data = offer.manifest
        inventory = dict(target=data['target'], sequence=data['sequence'],
                         components={k: asset['sha256'] for k, asset in data['components'].items()})
        source = self.client.state / 'staged' / offer.release_id
        with staging._directory(source) as directory:
            staging._verify(directory, staging._assets(data))
        tree = generations.prepare(self.root, offer.release_id, inventory, source)
        return dict(id=offer.release_id, inventory=inventory, tree=tree, version=data['version'],
                    components={k: asset['version'] for k, asset in data['components'].items()})

    def install(self, confirmed_id):
        with transaction(self.client.state) as state:
            journal = self._active()
            require(state['checked'] and confirmed_id == state['release_id'],
                    'Confirm the checked component release before installing')
            offer = _staged(self.client, confirmed_id)
            require(eligible(offer, journal['current']['inventory'], state), 'Already up to date')
            try:
                candidate = self._candidate(offer)
                require(eligible(offer, self._active()['current']['inventory'], state), 'Already up to date')
                return self._switch(journal, candidate, journal['current'])
            finally:
                self._collect()

    def rollback(self, confirmed_id):
        """Consume the retained previous set without lowering the trusted sequence."""
        with transaction(self.client.state):
            journal = self._active()
            previous = journal['previous']
            require(previous is not None and confirmed_id == previous['id'],
                    'Confirm the retained previous component release')
            self._verify(previous)
            result = self._switch(journal, previous, None)
            self._collect()
            return result

    def _resume(self, journal):
        # The health check passed and the commit is durable. A crash after resume
        # must never cause the next startup to stop a newly accepted print.
        _save(self.journal, dict(journal, phase='resuming', pending=None))
        self.runtime.resume()
        _save(self.journal, dict(journal, phase='idle', pending=None))

    def _switch(self, journal, candidate, previous):
        if self.require_gateway or self.verify_runtime:
            self._verify(candidate)
        self.runtime.preflight()
        if not self.gate:
            return self._trial(journal, candidate, previous, None)
        # Never wait on an in-flight client or close admission during download.
        with self.gate.exclusive() as lease:
            self.runtime.preflight()
            lease.pause()
            return self._trial(journal, candidate, previous, lease)

    def _ready(self, lease):
        if lease:
            self._active()
            if self.require_gateway:
                self.runtime.gateway_ready()
            lease.ready()

    def _trial(self, journal, candidate, previous, lease):
        _save(self.journal, dict(journal, phase='stopping', pending=candidate))
        try:
            self.runtime.stop()
            _save(self.journal, dict(journal, phase='trial', pending=candidate))
            self._verify(candidate)
            self._select(candidate)
            self.runtime.start()
            self.runtime.health()
            self._verify(candidate)
            _save(self.client.inventory, candidate['inventory'])
            self._resume(dict(journal, current=candidate, previous=previous))
        except Exception as error:
            interrupted = self._read_journal()
            if interrupted['phase'] in ('resuming', 'idle'):
                raise  # A confirmed generation may already be accepting print jobs.
            selected = os.readlink(self.current) == _link(candidate)
            self._recover(interrupted, offline=False)
            self._ready(lease)
            if selected:
                raise TrialRestored('Component trial failed. Previous runtime restored.') from error
            raise
        self._ready(lease)
        return candidate['id']

    def _recover(self, journal, offline):
        active = journal['current']
        self._verify(active)
        phase = journal['phase']
        if phase == 'idle':
            require(decode(_read(self.client.inventory)) == active['inventory'],
                    'Installed component inventory changed')
            return active['id']
        if phase in ('trial', 'enrolling'):
            if phase == 'trial' and not offline:
                self.runtime.stop_failed()
            self._select(active)
            _save(self.client.inventory, active['inventory'])
        if not offline and phase == 'trial':
            self.runtime.start()
            self.runtime.health()
            self._verify(active)
            self._resume(journal)
            return active['id']
        if not offline and phase == 'stopping':
            self.runtime.recover_stop()
        if not offline and phase == 'resuming':
            self.runtime.resume()
        _save(self.journal, dict(journal, phase='idle', pending=None))
        return active['id']

    def recover(self, *, offline=False, allow_ready=True):
        """At boot recover files only. Runtime checks the gateway before opening MCP."""
        with transaction(self.client.state):
            if not self.gate:
                result = self._recover(self._read_journal(), offline)
            else:
                with self.gate.exclusive(recovery=True) as lease:
                    lease.pause()
                    result = self._recover(self._read_journal(), offline)
                    if allow_ready:
                        self._ready(lease)
            self._collect()
            return result
