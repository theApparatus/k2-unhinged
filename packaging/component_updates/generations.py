"""Validate and materialize immutable component sets without executing their contents."""

import gzip
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import tarfile
import tempfile

from prepare_ota import MAX_MEMBERS, MAX_TREE_BYTES, archive_path, check_payload_content

from . import bundles, capacity, staging
from .manifest import COMPONENTS, DIGEST, encode, require

# Klipper recompiles its C helper when any source is newer than the library, which the
# printer cannot do. Equal times keep the reviewed library in use. Bundles carry the same time.
FILE_TIME = 0


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def check_directory(path, modes=(0o755,)):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) in modes, 'Unsafe runtime directory')


def initialize(root):
    for path in (root, root / 'releases'):
        try:
            path.mkdir(mode=0o755)
        except FileExistsError:
            pass
        else:
            path.chmod(0o755)
            sync_directory(path.parent)
        check_directory(path, (0o711, 0o755) if path == root else (0o755,))
    managed = root / '.managed'
    managed.mkdir(mode=0o700, exist_ok=True)
    check_directory(managed, (0o700,))
    sync_directory(root)


def file_mode(name, path):
    return 0o755 if name != 'klipper' and path in bundles.NATIVE[name] else 0o644


def fingerprint(directory):
    """Bind exact paths, modes and bytes independently of gzip implementation."""
    check_directory(directory)
    require(set(os.listdir(directory)) == set(COMPONENTS), 'Unexpected runtime set')
    digest = hashlib.sha256()
    for root, directories, files, fd in os.fwalk(directory, onerror=_walk_failed):
        directories.sort()
        base = Path(root).relative_to(directory)
        for child in directories:
            check_directory(Path(root) / child)
            digest.update(encode({'directory': (base / child).as_posix()}))
        for child in sorted(files):
            relative = base / child
            mode = file_mode(relative.parts[0], Path(*relative.parts[1:]).as_posix())
            with open_regular(child, parent=fd) as source:
                info = os.fstat(source.fileno())
                require(stat.S_IMODE(info.st_mode) == mode and info.st_size <= MAX_TREE_BYTES,
                        'Unexpected runtime file permissions or size')
                checksum = hashlib.file_digest(source, 'sha256').hexdigest()
            digest.update(encode({'path': relative.as_posix(), 'sha256': checksum}))
    return digest.hexdigest()


def settle_times(directory):
    """Restore the common file time after a copy or an interruption. Call after fingerprint()."""
    for _, _, files, fd in os.fwalk(directory, onerror=_walk_failed):
        for child in files:
            with open_regular(child, parent=fd) as source:
                if os.fstat(source.fileno()).st_mtime_ns == FILE_TIME:
                    continue
                os.utime(source.fileno(), ns=(FILE_TIME, FILE_TIME))
                os.fsync(source.fileno())
                require(os.fstat(source.fileno()).st_mtime_ns == FILE_TIME,
                        'Runtime storage did not keep the file times')


def _walk_failed(error):
    raise error


def open_regular(path, parent=None):
    info = os.stat(path, dir_fd=parent, follow_symlinks=False)
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
            and info.st_nlink == 1 and not info.st_mode & 0o7022, 'Unsafe component update file')
    fd = os.open(path, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK, dir_fd=parent)
    if os.fstat(fd) != info:
        os.close(fd)
        raise ValueError('Component update file changed')
    return os.fdopen(fd, 'rb')


def _member(name, header):
    # Parse one USTAR block at a time. Never interpret link targets, PAX overrides
    # or arbitrary archive extraction instructions.
    entry = tarfile.TarInfo.frombuf(header, 'utf-8', 'strict')
    require(entry.type == tarfile.REGTYPE and header[257:265] == b'ustar\x0000',
            'Expected a regular USTAR runtime file')
    prefix = f'usr/lib/k2-unlocked/{name}/'
    path = entry.name.removeprefix(prefix)
    require(entry.name.startswith(prefix) and archive_path(entry.name) == entry.name
            and bundles._permitted(name, path), 'Unexpected component path')
    require(entry.mode == file_mode(name, path) and not entry.linkname, 'Invalid runtime file mode or link')
    return entry, path


def _extract(stream, destination, name, entry, path):
    target = destination / path
    cost = capacity.Cost()
    cost.add(entry.size, os.statvfs(destination).f_frsize)
    cost.require_available(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('xb+') as out:
        remaining = entry.size
        while remaining:
            data = stream.read(min(staging.CHUNK, remaining))
            require(data, 'Incomplete runtime file')
            out.write(data)
            remaining -= len(data)
        out.flush()
        os.fchmod(out.fileno(), entry.mode)
        os.utime(out.fileno(), ns=(FILE_TIME, FILE_TIME))
        os.fsync(out.fileno())
        out.seek(0)
        bundles._validate_entry(name, path, out, os.fstat(out.fileno()))
        reference = path in bundles.NATIVE[name] or path == 'klippy/extras/display/menu.cfg'
        check_payload_content(out, entry.name, allow_reference_text=reference)
    pad = -entry.size % tarfile.BLOCKSIZE
    require(stream.read(pad) == bytes(pad), 'Invalid runtime file padding')


def _extract_bundle(stream, destination, name, *, measure=None):
    total = 0
    present = set()
    directories = set()
    if measure is None:
        destination.mkdir()
    else:
        measure.add(0)
    while True:
        header = stream.read(tarfile.BLOCKSIZE)
        if header == bytes(tarfile.BLOCKSIZE):
            tail = stream.read(tarfile.RECORDSIZE + tarfile.BLOCKSIZE + 1)
            require(tarfile.BLOCKSIZE <= len(tail) <= tarfile.RECORDSIZE + tarfile.BLOCKSIZE
                    and not any(tail), 'Invalid runtime archive trailer')
            break
        entry, path = _member(name, header)
        total += entry.size
        require(path not in present and len(present) < MAX_MEMBERS, 'Duplicate or excess runtime file')
        require(entry.size >= 0 and total <= MAX_TREE_BYTES, 'Component runtime too large')
        if measure is None:
            _extract(stream, destination, name, entry, path)
        else:
            measure.add(entry.size, os.statvfs(destination.parent).f_frsize)
            directories.update(Path(path).parents)
            # Gzip seek can silently stop before the requested offset.
            end = stream.tell() + entry.size + (-entry.size % tarfile.BLOCKSIZE)
            require(stream.seek(end) == end, 'Incomplete runtime file')
        present.add(path)
    if measure is not None:
        for _ in directories:
            measure.add(0)
    require(bundles.REQUIRED[name] <= present, 'Incomplete component runtime')
    if name == 'touchscreen':
        require(any(path.startswith('assets/') for path in present), 'Missing touchscreen assets')


def _unpack(archive, destination, name, expected, *, measure=None):
    with open_regular(archive) as source:
        require(0 < os.fstat(source.fileno()).st_size <= bundles.MAX_ASSET_SIZE
                and hashlib.file_digest(source, 'sha256').hexdigest() == expected,
                'Component bundle does not match inventory')
        source.seek(0)
        try:
            with gzip.GzipFile(fileobj=source, mode='rb') as stream:
                _extract_bundle(stream, destination / name, name, measure=measure)
        except (tarfile.TarError, EOFError, gzip.BadGzipFile) as error:
            raise ValueError('Invalid runtime archive') from error


def _publish(root, generation, release_id, digest):
    releases = root / 'releases'
    final = releases / release_id
    managed = root / '.managed'
    marker = managed / f'{release_id}-{digest}'
    if os.path.lexists(marker):
        with open_regular(marker) as stream:
            require(not stream.read(1), 'Invalid generation marker')
    else:
        require(not os.path.lexists(final), 'Unmanaged runtime directory')
        # Persist ownership before the rename so an interruption before the first
        # journal write still leaves enough information for cleanup.
        marker.touch(mode=0o600, exist_ok=False)
        sync_directory(managed)
    if os.path.lexists(final):
        require(fingerprint(final) == digest, 'Previously prepared runtime changed')
        return
    generation.rename(final)
    sync_directory(releases)


def collect(root, keep):
    """Discard only verified, unreachable generations and private scratch space."""
    managed = root / '.managed'
    check_directory(managed, (0o700,))
    for entry in list(managed.iterdir()):
        if re.fullmatch(r'scratch-[a-z0-9_]{8}', entry.name):
            check_directory(entry, (0o700,))
            shutil.rmtree(entry)
            continue
        match = re.fullmatch(f'({DIGEST})-({DIGEST})', entry.name)
        if not match or match[1] in keep:
            continue
        with open_regular(entry) as marker:
            require(not marker.read(1), 'Invalid generation marker')
        release = root / 'releases' / match[1]
        if os.path.lexists(release):
            if fingerprint(release) != match[2]:
                continue
            # An interrupted deletion leaves only private scratch data, never
            # a partially deleted runtime at a valid release path.
            with tempfile.TemporaryDirectory(dir=managed, prefix='scratch-') as temporary:
                release.rename(Path(temporary) / 'runtime')
                sync_directory(release.parent)
        entry.unlink()
    sync_directory(managed)


def prepare(root, release_id, inventory, source, *, baseline=False):
    """Publish a complete generation. Existing releases are never rewritten."""
    managed = root / '.managed'
    check_directory(managed, (0o700,))
    with tempfile.TemporaryDirectory(dir=managed, prefix='scratch-') as scratch:
        generation = Path(scratch) / 'runtime'
        generation.mkdir()
        if baseline:
            for name in COMPONENTS:
                archive = Path(scratch) / (name + '.tar.gz')
                bundles.build_bundle(name, source / name, archive)
                archive.chmod(0o600)
        # A compressed asset may be far smaller than the expanded tree. Check
        # the entire cost with current and rollback sets still present.
        archives = Path(scratch) if baseline else source
        cost = capacity.Cost()
        for name in COMPONENTS:
            _unpack(archives / (name + '.tar.gz'), generation, name,
                    inventory['components'][name], measure=cost)
        cost.require_available(generation)
        for name in COMPONENTS:
            _unpack(archives / (name + '.tar.gz'), generation, name, inventory['components'][name])
        capacity.Cost().require_available(generation)
        for directory, _, _ in os.walk(generation, topdown=False, onerror=_walk_failed):
            os.chmod(directory, 0o755)
            sync_directory(directory)
        digest = fingerprint(generation)
        _publish(root, generation, release_id, digest)
        settle_times(root / 'releases' / release_id)
    return digest
