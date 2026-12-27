"""Verify component offers and require a fresh review before staging a release."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import time

from . import signing, staging
from .feed import ReleaseUnavailable
from .manifest import MAX_METADATA, decode, require, validate_inventory, validate_manifest
from .state import store_receipt, transaction


@dataclass(frozen=True)
class Offer:
    release_id: str
    manifest: dict
    raw: bytes
    signature: bytes

    def summary(self):
        return dict(release_id=self.release_id, version=self.manifest['version'],
                    notes=self.manifest['notes'], sequence=self.manifest['sequence'],
                    components={name: item['version'] for name, item in self.manifest['components'].items()},
                    download_bytes=sum(item['size'] for item in self.manifest['components'].values()))


def fetch(open_asset, public_key):
    with open_asset('components.json') as stream:
        raw = stream.read(MAX_METADATA + 1)
    require(0 < len(raw) <= MAX_METADATA, 'Invalid component manifest size')
    with open_asset('components.json.sig') as stream:
        signature = stream.read(65)
    signing.verify(raw, signature, public_key)
    return Offer(hashlib.sha256(raw).hexdigest(), decode(raw), raw, signature)


def eligible(offer, installed, state):
    data = offer.manifest
    validate_manifest(data, time.time())
    require(data['target'] == installed['target'], 'Incompatible printer, Platform or CFS')
    seq = data['sequence']
    require(seq >= max(installed['sequence'], state['sequence']), 'Older component release refused')
    if seq == state['sequence']:
        require(offer.release_id == state['release_id'], 'Release changed without a sequence increase')
    digests = {name: asset['sha256'] for name, asset in data['components'].items()}
    changed = digests != installed['components']
    require(not changed or seq > installed['sequence'], 'Installed components do not match release')
    return changed


class Client:
    def __init__(self, public_key: Path, inventory: Path, state: Path, open_asset):
        self.public_key = public_key
        self.inventory = inventory
        self.state = state
        self.open_asset = open_asset

    def _installed(self):
        with self.inventory.open('rb') as stream:
            installed = decode(stream.read(MAX_METADATA + 1))
        validate_inventory(installed)
        return installed

    def check(self):
        offer = fetch(self.open_asset, self.public_key)
        with transaction(self.state) as state:
            try:
                available = eligible(offer, self._installed(), state)
            except ValueError as error:
                raise ReleaseUnavailable(str(error)) from error
            state.update(sequence=offer.manifest['sequence'], release_id=offer.release_id, checked=available)
        return offer if available else None

    def still_available(self, offer, state):
        return (state['checked'] and state['release_id'] == offer.release_id
                and eligible(offer, self._installed(), state))

    def stage(self, confirmed_id):
        offer = fetch(self.open_asset, self.public_key)
        with transaction(self.state) as state:
            available = eligible(offer, self._installed(), state)
            if offer.manifest['sequence'] > state['sequence']:
                # Persist a newer signed sequence even when this request reviewed an older one.
                state.update(sequence=offer.manifest['sequence'], release_id=offer.release_id, checked=False)
            else:
                require(available, 'Already up to date')
                require(state['checked'] and confirmed_id == offer.release_id,
                        'Check and review the current release before staging')
                path = staging.stage(offer.manifest, offer.release_id, self.state / 'staged', self.open_asset)
                require(self.still_available(offer, state), 'Already up to date')
                store_receipt(path, offer.raw, offer.signature)
                return path
        raise ValueError('Check and review the current release before staging')
