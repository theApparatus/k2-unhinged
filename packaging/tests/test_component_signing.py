"""Release signatures using throwaway OpenSSL keys and synthetic manifests."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from component_updates import signing


class ComponentSigningTests(unittest.TestCase):
    raw = b'{"channel":"stable"}\n'

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.private, self.public = self.keys('release')

    def keys(self, name, algorithm='Ed25519'):
        private = self.root / (name + '.pem')
        public = self.root / (name + '.pub')
        subprocess.run(['openssl', 'genpkey', '-algorithm', algorithm, '-out', private], check=True)
        subprocess.run(['openssl', 'pkey', '-in', private, '-pubout', '-out', public], check=True)
        return private, public

    def test_detached_signature_verifies_with_openssl_and_covers_final_newline(self):
        self.private.chmod(0o400)
        signature = signing.sign(self.raw, self.private, self.public)
        self.assertEqual(len(signature), 64)
        self.private.unlink()
        self.assertIsNone(signing.verify(self.raw, signature, self.public))
        message, proof = self.root / 'release.json', self.root / 'release.sig'
        message.write_bytes(self.raw)
        proof.write_bytes(signature)
        subprocess.run(['openssl', 'pkeyutl', '-verify', '-rawin', '-pubin', '-inkey', self.public,
                        '-in', message, '-sigfile', proof], check=True, stdout=subprocess.DEVNULL)
        with self.assertRaises(ValueError):
            signing.verify(self.raw.rstrip(), signature, self.public)

    def test_prompts_for_encrypted_pem_and_checks_passphrase(self):
        protected = self.root / 'protected.pem'
        phrase = os.urandom(16).hex()
        subprocess.run(['openssl', 'pkey', '-in', self.private, '-aes-256-cbc', '-out', protected,
                        '-passout', 'stdin'], input=(phrase + '\n').encode(), check=True)
        with patch.object(signing.getpass, 'getpass', side_effect=['incorrect', phrase]) as prompt:
            with self.assertRaises(ValueError):
                signing.sign(self.raw, protected, self.public)
            signature = signing.sign(self.raw, protected, self.public)
        self.assertEqual(prompt.call_count, 2)
        signing.verify(self.raw, signature, self.public)

    def test_refuses_wrong_key_on_both_sides(self):
        _, other = self.keys('other')
        signature = signing.sign(self.raw, self.private, self.public)
        with self.assertRaises(ValueError):
            signing.verify(self.raw, signature, other)
        with self.assertRaises(ValueError):
            signing.sign(self.raw, self.private, other)

    def test_incompatible_openssl_reports_tool_instead_of_invalid_key(self):
        signing._require_openssl.cache_clear()
        for version in (b'LibreSSL 3.3.6', b'OpenSSL 1.1.1w'):
            with self.subTest(version=version), patch.object(signing, '_openssl', return_value=version) as run:
                with self.assertRaisesRegex(ValueError, 'OpenSSL 3 or later'):
                    signing.verify(self.raw, bytes(64), self.public)
                self.assertEqual(run.call_args.args, ('version',))

    def test_refuses_corrupt_or_missing_inputs(self):
        signature = signing.sign(self.raw, self.private, self.public)
        for bad in (b'', signature[:-1], signature + b'x', bytes(64)):
            with self.subTest(size=len(bad)), self.assertRaises(ValueError):
                signing.verify(self.raw, bad, self.public)
        with self.assertRaises(ValueError):
            signing.sign(b'', self.private, self.public)
        self.public.write_bytes(b'broken')
        with self.assertRaises(ValueError):
            signing.verify(self.raw, signature, self.public)

    def test_refuses_other_public_key_algorithms(self):
        _, public = self.keys('other', 'X25519')
        with self.assertRaisesRegex(ValueError, 'Ed25519'):
            signing.verify(self.raw, bytes(64), public)

    def test_private_key_must_be_external_owner_only_and_regular(self):
        alias = self.root.with_name(self.root.name.upper())
        checkout = alias if alias.exists() and alias.samefile(self.root) else self.root
        with patch.object(signing, '_REPOSITORY', checkout.resolve()), self.assertRaisesRegex(
                ValueError, 'outside the repository'):
            signing.sign(self.raw, self.private, self.public)
        link = self.root / 'link'
        link.symlink_to(self.private)
        pipe = self.root / 'pipe'
        os.mkfifo(pipe)
        for invalid in (link, pipe, self.root, self.root / 'missing'):
            with self.subTest(path=invalid.name), self.assertRaises(ValueError):
                signing.sign(self.raw, invalid, self.public)
        self.private.chmod(0o640)
        with self.assertRaises(ValueError):
            signing.sign(self.raw, self.private, self.public)
        self.private.chmod(0o600)
        os.link(self.private, self.root / 'other-link')
        with self.assertRaises(ValueError):
            signing.sign(self.raw, self.private, self.public)
