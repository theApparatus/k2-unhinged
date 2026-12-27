#!/usr/bin/env python3
"""Prepare an offline OpenRC overlay and enrolled baseline, never write to a printer."""

import argparse
import base64
import os
from pathlib import Path
import tarfile
import tempfile

from component_updates import signing
from component_updates.activation import Activation
from component_updates.client import Client
from component_updates.manifest import MAX_METADATA, decode, encode, require, validate_inventory
from component_updates.printer import SERVICES, JOBS
from component_updates.runtime import ROOT, MOUNT
from prepare_ota import check_payload_content

HERE = Path(__file__).resolve().parent
CURRENT = str(ROOT / 'current')
BOOT = 'k2-components-boot'
UPDATER = 'k2-components'


def write(path, data, mode=0o644):
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(data)
        os.fchmod(stream.fileno(), mode)


def service_data(name, source):
    """Pin the managed runtime after conf.d defaults. Leave all camera credentials in conf.d."""
    require(source.is_file() and not source.is_symlink() and source.stat().st_size <= 65536,
            f'Expected the reviewed {name} init script')
    with source.open('rb') as stream:
        check_payload_content(stream, source.name)
        stream.seek(0)
        text = stream.read().decode()
    require(text.startswith('#!/sbin/openrc-run\n') and text.count('\ndepend() {\n') == 1
            and BOOT not in text, f'Unexpected {name} dependencies')
    text = text.replace('\ndepend() {\n', f'\ndepend() {{\n    need {BOOT}\n')
    if name == JOBS:
        return text.encode()
    paths = {
        'k2-klipper': {'klipper_entry': 'klipper/klippy/klippy.py'},
        'k2-camera': {'camera_binary': 'camera/k2-camera',
                      'camera_snapshot_helper': 'camera/k2-camera-snapshot',
                      'camera_snapshot_hw_helper': 'camera/k2-camera-snapshot-hw'},
        'k2-touchscreen': {'touchscreen_root': 'touchscreen'},
        'k2-touchscreen-backend': {'touchscreen_root': 'touchscreen'},
    }[name]
    anchor = '\nexport K2_CAMERA_KEYFRAME_SOCKET=' if name == 'k2-camera' else '\ncommand='
    require(text.count(anchor) == 1, f'Unexpected {name} launcher')
    before, after = text.split(anchor)
    for key, relative in paths.items():
        require(f'${key}' in after, f'Unexpected {name} path variable')
        before += f'\n{key}="{CURRENT}/{relative}"'
    before += '\nexport PYTHONDONTWRITEBYTECODE=1'
    if name == 'k2-touchscreen-backend':
        before += '\nexport K2_UNHINGED_COMPONENTS=1'
    return (before + anchor + after).encode()


def overlay(rootfs, init, public_key):
    signing._require_openssl()
    der = signing._public_der(public_key)
    pem = b'-----BEGIN PUBLIC KEY-----\n' + base64.b64encode(der) + b'\n-----END PUBLIC KEY-----\n'
    write(rootfs / 'etc/k2-unhinged/components.pub', pem)
    library = rootfs / 'usr/libexec/k2-unhinged'
    for name in ('prepare_ota.py', 'protected-paths.json', 'runtime/component_service.py'):
        write(library / Path(name).name, (HERE / name).read_bytes())
    for module in sorted((HERE / 'component_updates').glob('*.py')):
        write(library / 'component_updates' / module.name, module.read_bytes())
    for service in (*SERVICES, JOBS):
        write(rootfs / 'etc/init.d' / service, service_data(service, init / service), 0o755)
    for name in (BOOT, UPDATER):
        write(rootfs / 'etc/init.d' / name, (HERE / 'runtime' / name).read_bytes(), 0o755)
        runlevel = rootfs / 'etc/runlevels/default'
        runlevel.mkdir(parents=True, exist_ok=True)
        (runlevel / name).symlink_to('../../init.d/' + name)


def assemble(output, source, inventory, init, public_key):
    require(not os.path.lexists(output), 'Use a new offline output directory')
    require(not output.resolve().is_relative_to(source.resolve()), 'Keep output outside runtime inputs')
    with inventory.open('rb') as stream:
        baseline = decode(stream.read(MAX_METADATA + 1))
    validate_inventory(baseline)
    require((source / 'touchscreen/backend/component_client.py').is_file(),
            'Baseline requires the component-aware touchscreen')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        build = Path(temporary) / 'build'
        overlay(build / 'rootfs', init, public_key)
        root = build / 'udisk' / ROOT.relative_to(MOUNT)
        root.mkdir(parents=True)
        root.chmod(0o755)
        state = root / 'state'
        state.mkdir(mode=0o700)
        client = Client(public_key, state / 'inventory.json', state, None)
        write(client.inventory, encode(baseline), 0o600)
        activation = Activation(client, root, None)
        identity = activation.enroll(source)
        require(activation.recover(offline=True) == identity, 'Baseline recovery failed')
        require(not os.path.lexists(output), 'Output already exists')
        build.rename(output)
    return identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('output', 'source', 'inventory', 'init', 'public-key'):
        parser.add_argument('--' + key, required=True, type=Path)
    try:
        print(assemble(**vars(parser.parse_args())))
    except (ValueError, OSError, tarfile.TarError) as error:
        parser.exit(1, f'Could not prepare component service: {error}\n')


if __name__ == '__main__':
    main()
