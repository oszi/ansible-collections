# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import io
import sys
import unittest

from contextlib import redirect_stdout
from typing import List, Tuple
from unittest import mock

from testlib import RC

from .fixtures import TempProjectTestCase, git, load_script

ENCRYPTED = "$ANSIBLE_VAULT;1.1;AES256\n3132\n6162\n"


class TestAnsibleVault(unittest.TestCase):
    def test_vault_envelope(self):
        envelope = load_script("ansible-vault.py").VAULT_ENVELOPE
        body, body_crlf = "3132\n6162\n", "3132\r\n6162\r\n"
        for content in (
            f"$ANSIBLE_VAULT;1.1;AES256\n{body}",
            f"$ANSIBLE_VAULT;1.2;AES256;test\n{body}\n",
            f"$ANSIBLE_VAULT;1.1;AES256\r\n{body_crlf}",
        ):
            self.assertIsNotNone(envelope.fullmatch(content.encode()), content)

        for content in (
            f"$ANSIBLE_VAULT;1.1;AES256\n{body}secret: x\n",
            f"secret: x\n$ANSIBLE_VAULT;1.1;AES256\n{body}",
            "$ANSIBLE_VAULT;1.1;AES256\nxyz\n",
            "$ANSIBLE_VAULT;1.1;AES256\n",
        ):
            self.assertIsNone(envelope.fullmatch(content.encode()), content)


class TestAnsibleVaultMain(TempProjectTestCase):
    def main(self) -> Tuple[int, List[str]]:
        """The exit code of main and the unencrypted paths it lists."""
        stdout = io.StringIO()
        with (
            mock.patch.object(sys, "argv", ["ansible-vault.py"]),
            redirect_stdout(stdout),
            self.assertRaises(SystemExit) as cm,
        ):
            load_script("ansible-vault.py").main()
        return cm.exception.code, stdout.getvalue().splitlines()

    def test_main(self):
        self.write("host_vars/h/vault.yml", ENCRYPTED)
        self.write("README.md", "secret: x\n")  # Not a sensitive path.
        git(self.tmp, "add", "-A")
        self.assertEqual(self.main(), (RC.OK, []))

        for path, content in {
            "host_vars/h/vault.yml": "secret: x\n",  # Tracked.
            "group_vars/all/vault.yml": "secret: x\n",  # Untracked.
            "group_vars/all/vault.yaml": f"{ENCRYPTED}secret: x\n",  # Plaintext after the envelope.
            "inventory/host_vars/h/vault.json": "{}\n",
            "inventory/vault.yml": "secret: x\n",  # Outside *_vars.
            "roles/x/files/privkey.pem": "x\n",
            "roles/x/files/id_ed25519": "x\n",
            "roles/x/files/id_mldsa44_ed25519": "x\n",
            "roles/x/files/id_rsa_4096": "x\n",
            "tls/x.key": "x\n",
            "x.p12": "x\n",
            "x.pfx": "x\n",
        }.items():
            with self.subTest(path=path):
                self.write(path, content)
                try:
                    self.assertEqual(self.main(), (RC.ERROR, [path]))
                finally:
                    self.discard(path)

        (self.tmp / "host_vars/h/vault.yml").unlink()
        self.assertEqual(self.main(), (RC.OK, []))  # Deleted tracked files are not read.
