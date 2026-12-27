"""Shared contract for an owner-signed, complete K2 Unhinged release."""

import json
import re

COMPONENTS = ('klipper', 'touchscreen', 'camera')
MAX_ASSET_SIZE = 128 << 20
MAX_METADATA = 32 << 10
MAX_LIFETIME = 90 * 86400
IDENTITY = {'schema': 1, 'distribution': 'k2-unhinged', 'channel': 'stable', 'kind': 'components'}
PLAN = {'version', 'sequence', 'notes', 'target', 'components'}
VERSION = r'(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){2}'
DIGEST = r'[0-9a-f]{64}'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(value, expected):
    require(isinstance(value, dict) and set(value) == set(expected), 'Unexpected or missing metadata fields')


def matches(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def unique_object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), 'Duplicate metadata field')
    return result


def decode(raw):
    require(0 < len(raw) <= MAX_METADATA, 'Invalid metadata size')
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
    except (ValueError, RecursionError) as error:
        raise ValueError('Invalid JSON metadata') from error


def encode(data):
    raw = (json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    require(len(raw) <= MAX_METADATA, 'Metadata too large')
    return raw


def validate_base(data):
    target = data['target']
    fields(target, ('model', 'board', 'structure_revision', 'platform', 'cfs'))
    require(target['model'] == 'F008', 'Expected a K2 Plus')
    # The enrolled inventory names the installed revision. A release must match it exactly.
    require(matches(target['cfs'], r'[1-9][0-9]{0,3}'), 'Expected a CFS firmware number')
    for key in ('board', 'structure_revision'):
        require(matches(target[key], r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}'), 'Invalid board or revision')
    require(matches(target['platform'], VERSION), 'Expected exact Platform version')
    require(type(data['sequence']) is int and 0 <= data['sequence'] < 2**53, 'Invalid release sequence')
    fields(data['components'], COMPONENTS)


def validate_inventory(data):
    fields(data, ('target', 'components', 'sequence'))
    validate_base(data)
    for digest in data['components'].values():
        require(matches(digest, DIGEST), 'Expected installed bundle SHA-256')


def validate_plan(plan):
    fields(plan, PLAN)
    validate_base(plan)
    for commit in plan['components'].values():
        require(matches(commit, r'[0-9a-f]{40}'), 'Expected full component Git commit')
    require(plan['sequence'] > 0, 'Release sequence must be positive')
    require(matches(plan['version'], VERSION), 'Expected stable version X.Y.Z')
    notes = plan['notes']
    require(isinstance(notes, str) and 0 < len(notes) <= 4096 and notes.strip()
            and all(c.isprintable() or c == '\n' for c in notes), 'Invalid release notes')


def validate_manifest(data, now):
    fields(data, PLAN | IDENTITY.keys() | {'issued', 'expires'})
    require(type(data['schema']) is int and all(data[k] == v for k, v in IDENTITY.items()),
            'Wrong distribution, channel, release kind or schema')
    start, end = data['issued'], data['expires']
    require(type(start) is int and type(end) is int and 0 < start <= now < end
            and end - start <= MAX_LIFETIME, 'Expired or invalid release dates. Check the clock.')
    fields(data['components'], COMPONENTS)
    versions = {}
    for name, asset in data['components'].items():
        fields(asset, ('version', 'size', 'sha256', 'filename'))
        require(asset['filename'] == name + '.tar.gz', 'Unexpected asset name')
        require(type(asset['size']) is int and 0 < asset['size'] <= MAX_ASSET_SIZE, 'Invalid asset size')
        require(matches(asset['sha256'], DIGEST), 'Invalid asset digest')
        versions[name] = asset['version']
    validate_plan({**{k: data[k] for k in PLAN}, 'components': versions})
