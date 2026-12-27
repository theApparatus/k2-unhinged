"""Stage a caller-verified release as opaque archives, without installing it."""

from contextlib import contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
import stat
from typing import BinaryIO, Callable, ContextManager

from .manifest import COMPONENTS, DIGEST, MAX_ASSET_SIZE, matches

RESERVE = 32 << 20
CHUNK = 64 << 10
PENDING = '.unhinged-download'


@contextmanager
def _directory(path, parent=None):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    except NotADirectoryError as error:
        raise ValueError('Expected a private staging directory') from error
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('Staging directory must be owner-only')
        yield fd
    finally:
        os.close(fd)


def _assets(manifest):
    components = manifest['components']
    if set(components) != set(COMPONENTS):
        raise ValueError('Unexpected component set')
    assets = {}
    for name in COMPONENTS:
        item = components[name]
        filename = name + '.tar.gz'
        size = item['size']
        if item['filename'] != filename or type(size) is not int or not 0 < size <= MAX_ASSET_SIZE:
            raise ValueError('Invalid component filename or size')
        assets[filename] = (size, item['sha256'])
    return assets


def _check_files(directory, assets, *, partial=False):
    names = set(os.listdir(directory))
    if names - assets.keys() or (not partial and names != assets.keys()):
        raise ValueError('Unexpected staged files')
    for name in names:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError('Unsafe staged file')
    return names


def _discard_pending(root, assets):
    # A power loss can leave a partial download. Only discard our known files
    # under the exclusive directory lock, never a published release.
    with _directory(PENDING, root) as directory:
        for name in _check_files(directory, assets, partial=True):
            os.unlink(name, dir_fd=directory)
    os.rmdir(PENDING, dir_fd=root)


def _download(directory, name, size, expected, open_asset):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    fd = os.open(name, flags, 0o600, dir_fd=directory)
    with os.fdopen(fd, 'wb') as out, open_asset(name) as stream:
        digest = hashlib.sha256()
        remaining = size
        while remaining:
            limit = min(CHUNK, remaining)
            block = stream.read(limit)
            if not block or len(block) > limit:
                raise ValueError(f'Unexpected size for {name}')
            digest.update(block)
            out.write(block)
            remaining -= len(block)
        if stream.read(1) != b'':
            raise ValueError(f'Unexpected size for {name}')
        if digest.hexdigest() != expected:
            raise ValueError(f'Download failed verification: {name}')
        out.flush()
        os.fsync(fd)


def _verify(directory, assets):
    _check_files(directory, assets)
    for name, (size, digest) in assets.items():
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, 'rb') as source:
            if os.fstat(fd).st_size != size or hashlib.file_digest(source, 'sha256').hexdigest() != digest:
                raise ValueError(f'Staged component failed verification: {name}')


def _publish(root, release_id, assets, open_asset):
    if PENDING in os.listdir(root):
        _discard_pending(root, assets)
    space = os.fstatvfs(root)
    if space.f_bavail * space.f_frsize < RESERVE + sum(size for size, _ in assets.values()):
        raise ValueError('Insufficient free space for component updates')
    os.mkdir(PENDING, mode=0o700, dir_fd=root)
    try:
        with _directory(PENDING, root) as directory:
            for name, (size, digest) in assets.items():
                _download(directory, name, size, digest, open_asset)
            # Verify the complete on-disk set before making any part visible.
            _verify(directory, assets)
            os.fsync(directory)
        if release_id in os.listdir(root):
            raise ValueError('Staging destination changed during download')
        os.rename(PENDING, release_id, src_dir_fd=root, dst_dir_fd=root)
    finally:
        if PENDING in os.listdir(root):
            _discard_pending(root, assets)


def stage(manifest: dict, release_id: str, destination: Path,
          open_asset: Callable[[str], ContextManager[BinaryIO]]) -> Path:
    """Publish one verified set under a dedicated directory with a trusted parent."""
    if not matches(release_id, DIGEST):
        raise ValueError('Invalid component release ID')
    assets = _assets(manifest)
    try:
        destination.mkdir(mode=0o700)
    except FileExistsError:
        pass  # Open and validate below without following links.
    else:
        parent = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    with _directory(destination) as root:
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if release_id in os.listdir(root):
            with _directory(release_id, root) as directory:
                _verify(directory, assets)
        else:
            _publish(root, release_id, assets, open_asset)
        os.fsync(root)
    return destination / release_id
