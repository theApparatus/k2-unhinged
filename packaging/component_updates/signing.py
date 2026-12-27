"""Detached Ed25519 signatures over the exact bytes of an Unhinged manifest."""
from functools import cache
import getpass
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import warnings


# RFC 8410 SubjectPublicKeyInfo for Ed25519, followed by 32 key bytes.
_ED25519 = bytes.fromhex('302a300506032b6570032100')
_REPOSITORY = Path(__file__).resolve().parents[2]


def _openssl(*args, error, data=b'', descriptors=()):
    try:
        result = subprocess.run(['openssl', *args], input=data, pass_fds=descriptors,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError('OpenSSL 3 or later is required for component signatures') from None
    if result.returncode:
        raise ValueError(error)
    return result.stdout


@cache
def _require_openssl():
    error = 'OpenSSL 3 or later is required for component signatures. Check openssl version on PATH.'
    version = _openssl('version', error=error)
    major = re.match(rb'OpenSSL ([0-9]+)\.', version)
    if not major or int(major[1]) < 3:
        raise ValueError(error)


def _public_der(public_key):
    error = 'Expected a trusted Ed25519 public key'
    der = _openssl('pkey', '-pubin', '-in', public_key.resolve(), '-outform', 'DER', error=error)
    if not der.startswith(_ED25519) or len(der) != len(_ED25519) + 32:
        raise ValueError(error)
    return der


def _sign_file(message, private_key):
    # On a case-insensitive Mac volume, resolve() can preserve an alias's spelling.
    if any(parent.samefile(_REPOSITORY) for parent in private_key.resolve().parents):
        raise ValueError('Store the private signing key outside the repository')
    # Pass the same descriptor we checked. Never copy key material to the work directory.
    fd = os.open(private_key, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)):
            raise ValueError('Use an owner-only private key file with mode 0400 or 0600')
        header = os.pread(fd, 64, 0).splitlines()[:1]
        password = b'\n'
        if header == [b'-----BEGIN ENCRYPTED PRIVATE KEY-----']:
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                password = getpass.getpass('Component signing passphrase: ').encode() + b'\n'
        elif header != [b'-----BEGIN PRIVATE KEY-----']:
            raise ValueError('Expected a PKCS#8 PEM private signing key')
        return _openssl('pkeyutl', '-sign', '-rawin', '-inkey', f'/dev/fd/{fd}',
                        '-passin', 'stdin', '-in', message, descriptors=(fd,), data=password,
                        error='Cannot sign manifest. Check the key, passphrase and OpenSSL version')
    finally:
        os.close(fd)


def sign(raw: bytes, private_key: Path, public_key: Path) -> bytes:
    """Sign locally and require the result to verify with the pinned public key."""
    if not isinstance(raw, bytes) or not raw:
        raise ValueError('Expected nonempty manifest bytes')
    _require_openssl()
    try:
        with tempfile.TemporaryDirectory() as directory:
            message = Path(directory) / 'manifest'
            message.write_bytes(raw)
            signature = _sign_file(message, private_key)
    except (OSError, EOFError, getpass.GetPassWarning):
        raise ValueError('Cannot access the private signing key or passphrase prompt') from None
    verify(raw, signature, public_key)
    return signature


def verify(raw: bytes, signature: bytes, public_key: Path) -> None:
    """Verify before parsing any remote metadata. No passphrase or private key required."""
    if not isinstance(raw, bytes) or not raw or not isinstance(signature, bytes) or len(signature) != 64:
        raise ValueError('Invalid component manifest or signature')
    _require_openssl()
    try:
        with tempfile.TemporaryDirectory() as directory:
            message = Path(directory) / 'manifest'
            proof = Path(directory) / 'signature'
            key = Path(directory) / 'public.der'
            message.write_bytes(raw)
            proof.write_bytes(signature)
            key.write_bytes(_public_der(public_key))
            _openssl('pkeyutl', '-verify', '-rawin', '-pubin', '-keyform', 'DER',
                     '-inkey', key, '-in', message, '-sigfile', proof,
                     error='Component manifest signature verification failed')
    except OSError:
        raise ValueError('Cannot read the trusted component key or verification files') from None
