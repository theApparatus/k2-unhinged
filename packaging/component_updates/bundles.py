"""Build reproducible component archives from reviewed runtime directories."""

import gzip
import os
from pathlib import Path
import re
import stat
import tarfile
import tempfile

from prepare_ota import MAX_MEMBERS, MAX_TREE_BYTES, inspect_tree

from .manifest import COMPONENTS, MAX_ASSET_SIZE, MAX_METADATA, decode, require

REQUIRED = {
    'klipper': {'klippy/klippy.py', 'klippy/.version', 'klippy/chelper/c_helper.so'},
    'camera': {'k2-camera'},
    'touchscreen': {'k2-unlocked-screen', 'backend/service.py', 'backend/component_client.py',
                    'launch.py', 'integration.json'},
}
NATIVE = {
    'klipper': {'klippy/chelper/c_helper.so'},
    'camera': {'k2-camera', 'k2-camera-snapshot', 'k2-camera-snapshot-hw'},
    'touchscreen': {'k2-unlocked-screen'},
}
RUNTIME = {
    'klipper': (r'COPYING|klippy/.*\.(?:py|c|h)|klippy/extras/(?:filament_catalog|motor_map)\.json|'
                r'klippy/extras/(?:temperature_sensors|display/(?:display|menu))\.cfg|'
                r'lib/cartographer/(?:LICENSE|cartographer/.*\.py)'),
    'camera': r'LICENSE|THIRD_PARTY_NOTICES\.md',
    'touchscreen': (r'VERSION|manifest\.json|touchscreen\.cfg\.example|assets/[^/]+\.png|'
                    r'backend/cartographer-scan-limits\.ini|(?:backend|features)/.*\.py'),
}


def _permitted(name, path):
    if path in REQUIRED[name] or path in NATIVE[name]:
        return True
    if not re.fullmatch(r'[A-Za-z0-9_+.-]+(?:/[A-Za-z0-9_+.-]+)*', path):
        return False
    if any(part.startswith('.') for part in path.split('/')):
        return False
    license_file = r'licenses/(?:LICENSE|[^/]+(?:-LICENSE|\.md|\.txt))'
    return re.fullmatch(RUNTIME[name], path) or re.fullmatch(license_file, path)


def _validate_entry(name, path, data, info):
    if path in REQUIRED[name] or path.startswith('assets/'):
        require(info.st_size > 0, f'Empty runtime file: {path}')
    if path in NATIVE[name]:
        header = data.read(20)
        require(header[:6] == b'\x7fELF\x01\x01' and header[18:20] == b'\x28\x00',
                f'Expected 32-bit little-endian ARM ELF: {path}')
        if name != 'klipper':
            require(info.st_mode & stat.S_IXUSR, f'Expected executable: {path}')
    if path == 'integration.json':
        profile = decode(data.read(MAX_METADATA + 1))
        require(isinstance(profile, dict) and profile.get('profile') == 'unlocked',
                'Expected the unlocked touchscreen profile')
    data.seek(0)


def _check_mode(info):
    require(not info.st_mode & 0o7022, 'Unsafe runtime file or directory permissions')


def _files(source):
    # Anchor reads to open directories so a path swap cannot redirect a read.
    def onerror(error):
        raise error

    require(stat.S_ISDIR(source.lstat().st_mode), 'Expected a runtime directory')
    total = count = 0
    for root, dirs, files, directory in os.fwalk(source, onerror=onerror, follow_symlinks=False):
        _check_mode(os.fstat(directory))
        count += len(dirs) + len(files)
        require(count <= MAX_MEMBERS, 'Too many runtime entries')
        dirs.sort()
        for child in dirs:
            require(stat.S_ISDIR(os.stat(child, dir_fd=directory, follow_symlinks=False).st_mode),
                    'Linked directories are forbidden')
        for child in sorted(files):
            info = os.stat(child, dir_fd=directory, follow_symlinks=False)
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'Links and special files are forbidden')
            _check_mode(info)
            total += info.st_size
            require(total <= MAX_TREE_BYTES, 'Runtime tree too large')
            path = (Path(root) / child).relative_to(source).as_posix()
            fd = os.open(child, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, 'rb') as data:
                require(os.fstat(fd) == info, 'Runtime file changed before reading')
                yield path, data, info
                require(os.fstat(fd).st_ctime_ns == info.st_ctime_ns, 'Runtime file changed while reading')


def _write(archive, name, source, prefix):
    present = set()
    for path, data, info in _files(source):
        require(_permitted(name, path), f'Unexpected {name} runtime file: {path}')
        _validate_entry(name, path, data, info)
        member = tarfile.TarInfo(prefix + path)
        member.mode = 0o755 if path in NATIVE[name] and name != 'klipper' else 0o644
        member.size = info.st_size
        archive.addfile(member, data)
        present.add(path)
    require(REQUIRED[name] <= present, f'Incomplete {name} runtime')
    if name == 'touchscreen':
        require(any(path.startswith('assets/') for path in present), 'Missing touchscreen assets')


def build_bundle(name: str, source: Path, output: Path) -> None:
    require(name in COMPONENTS, 'Unexpected component')
    require(not output.resolve().is_relative_to(source.resolve()), 'Keep output outside runtime')
    prefix = f'usr/lib/k2-unlocked/{name}/'
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        bundle = Path(temporary) / 'runtime.tar.gz'
        with bundle.open('xb') as raw, gzip.GzipFile(filename='', fileobj=raw, mode='wb',
                                                    compresslevel=9, mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode='w', format=tarfile.USTAR_FORMAT) as archive:
                _write(archive, name, source, prefix)
        require(bundle.stat().st_size <= MAX_ASSET_SIZE, 'Compressed runtime too large')
        # The stock menu invokes SAVE_CONFIG. Still reject actual calibration blocks.
        references = {prefix + path for path in NATIVE[name]}
        if name == 'klipper':
            references.add(prefix + 'klippy/extras/display/menu.cfg')
        inspect_tree(bundle, {}, allow_reference_paths=references)
        os.link(bundle, output)
