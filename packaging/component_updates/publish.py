"""Prepare a new directory of release assets without publishing or activating them."""

import hashlib
from pathlib import Path
import tempfile
import time

from . import signing
from .bundles import build_bundle
from .manifest import (COMPONENTS, IDENTITY, MAX_LIFETIME, encode, require,
                       validate_manifest, validate_plan)


def make_asset(name, version, source, directory):
    path = directory / (name + '.tar.gz')
    build_bundle(name, source / name, path)
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return dict(version=version, filename=path.name, sha256=digest, size=path.stat().st_size)


def inside(path, source):
    resolved = path.resolve()
    return any(item.exists() and item.samefile(source) for item in (resolved, *resolved.parents))


def prepare(plan, source: Path, output: Path, private_key: Path, public_key: Path, valid_days=30):
    validate_plan(plan)
    require(type(valid_days) is int and 1 <= valid_days <= MAX_LIFETIME // 86400,
            'Choose a validity period between 1 and 90 days')
    require(not output.exists() and not output.is_symlink(), 'Release output already exists')
    require(not inside(output, source), 'Keep output outside the source tree')
    require(not inside(private_key, source), 'Keep the key outside build inputs')
    require(not inside(public_key, source), 'Keep the trusted public key outside build inputs')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        directory = Path(temporary) / 'release'
        directory.mkdir(mode=0o700)
        assets = {name: make_asset(name, plan['components'][name], source, directory) for name in COMPONENTS}
        now = int(time.time())
        manifest = dict(plan, **IDENTITY, issued=now, expires=now + valid_days * 86400, components=assets)
        validate_manifest(manifest, now)
        raw = encode(manifest)
        signature = signing.sign(raw, private_key, public_key)
        (directory / 'components.json').write_bytes(raw)
        (directory / 'components.json.sig').write_bytes(signature)
        require(not output.exists() and not output.is_symlink(), 'Release output already exists')
        directory.rename(output)
    return hashlib.sha256(raw).hexdigest()
