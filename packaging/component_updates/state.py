"""Serialize feed checks, staged downloads and notice receipts for one installation."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import stat
import tempfile

from .manifest import DIGEST, MAX_METADATA, decode, encode, fields, matches, require


def read_state(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return dict(sequence=0, release_id=None, seen_id=None, checked=False)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'Unsafe update state')
        data = decode(stream.read(MAX_METADATA + 1))
    # A pre-upgrade state still pins the sequence. Require a fresh check before staging.
    require(isinstance(data, dict), 'Invalid update state')
    data.setdefault('checked', False)
    fields(data, ('sequence', 'release_id', 'seen_id', 'checked'))
    require(type(data['checked']) is bool and type(data['sequence']) is int and 0 < data['sequence'] < 2**53
            and matches(data['release_id'], DIGEST)
            and (data['seen_id'] is None or matches(data['seen_id'], DIGEST)), 'Invalid update state')
    return data


def save(path, raw, root):
    with tempfile.TemporaryDirectory(dir=path.parent) as temporary:
        staged = Path(temporary) / 'pending'
        with staged.open('xb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        staged.replace(path)
        os.fsync(root)


@contextmanager
def transaction(directory):
    directory.mkdir(mode=0o700, exist_ok=True)
    root = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(root)
        require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
                'Use a dedicated owner-only update state directory')
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = directory / 'state.json'
        data = read_state(path)
        previous = dict(data)
        yield data
        if previous != data:
            save(path, encode(data), root)
    finally:
        os.close(root)


def store_receipt(staged, manifest, signature):
    """Keep exact signed metadata beside the opaque bundles for independent re-verification."""
    directory = os.open(staged.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        save(staged.with_suffix('.json.sig'), signature, directory)
        save(staged.with_suffix('.json'), manifest, directory)
    finally:
        os.close(directory)
