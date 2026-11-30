# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import os
import shutil
import subprocess as sp
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory

from . import TESTS_DIR, git, load_script

# Stub tests print their name and arguments, and fail if named in STUB_FAIL.
STUB_TEST = '#!/bin/sh\nname=$(basename "$0" .py)\necho "$name $*"\n[ "$name" != "${STUB_FAIL-}" ]\n'
STUB_TESTS = ("ansible-lint", "molecule", "python", "__init__")  # --all supported, opt-in, plain, not a test.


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


class TestAnsibleTest(unittest.TestCase):
    def test_is_plugin_target_path(self):
        is_plugin_target_path = load_script("ansible-test.py").is_plugin_target_path
        for path in ("plugins/filter/x.py", "roles/x/library/y.py", "roles/x/filter_plugins", "playbooks/library"):
            self.assertTrue(is_plugin_target_path(Path(path)), path)

        for path in ("roles/x/tasks/main.yml", "roles/library", "playbooks/x.yml", "tests/unit/x.py", "README.md"):
            self.assertFalse(is_plugin_target_path(Path(path)), path)


class TestMolecule(unittest.TestCase):
    def test_get_subcommand_arg(self):
        get_subcommand_arg = load_script("molecule.py").get_subcommand_arg
        self.assertEqual(get_subcommand_arg(["test"]), "test")
        self.assertEqual(get_subcommand_arg(["--debug", "-c", "base.yml", "converge", "-s", "x"]), "converge")
        self.assertEqual(get_subcommand_arg(["-e", "env.yml"]), "")


class TestRunTestsSh(unittest.TestCase):
    def setUp(self):
        tempdir = TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(tempdir.cleanup)
        self.project = Path(tempdir.name)
        self.tests_dir = self.project / "_scripts" / "tests"
        self.tests_dir.mkdir(parents=True)
        shutil.copy2(TESTS_DIR.parent / "run-tests.sh", self.tests_dir.parent)

        for name in STUB_TESTS:
            stub = self.tests_dir / f"{name}.py"
            stub.write_text(STUB_TEST, encoding="utf-8")
            stub.chmod(0o755)
        git(self.project, "init", "-q")

    def run_tests_sh(self, *args: str, fail: str = "") -> sp.CompletedProcess:
        env = {**os.environ, "STUB_FAIL": fail}
        return sp.run(
            [self.tests_dir.parent / "run-tests.sh", *args],
            cwd=self.tests_dir.parent,
            env=env,
            stdin=sp.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_runs(self, args, lines):
        result = self.run_tests_sh(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([line.rstrip() for line in result.stdout.splitlines()], lines)

    def test_selection(self):
        self.assert_runs([], ["ansible-lint", "python"])  # molecule is opt-in.
        self.assert_runs(["--all"], ["ansible-lint --all", "molecule --all", "python"])
        self.assert_runs(["python", "molecule"], ["python", "molecule"])

    def test_bracket_args(self):
        self.assert_runs(
            ["ansible-lint", "[", "molecule", "--", "-x", "]", "python", "[", "]"],
            ["ansible-lint molecule -- -x", "python"],
        )

    def test_usage_errors(self):
        for args, rc in (
            (["unknown"], 127),
            (["__init__"], 127),
            (["[", "python", "]"], 1),
            (["python", "]"], 1),
            (["python", "["], 1),
            (["python", "[", "]", "["], 1),
            (["--all", "python"], 1),
        ):
            result = self.run_tests_sh(*args)
            self.assertEqual(result.returncode, rc, args)
            self.assertEqual(result.stdout, "", args)

    def test_help(self):
        result = self.run_tests_sh("--help")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout.splitlines(), ["ansible-lint (--all)", "molecule (--all) (opt-in)", "python"])

    def test_failure(self):
        result = self.run_tests_sh(fail="ansible-lint")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.split(), ["ansible-lint", "python"])  # Continues after failures.
        self.assertIn("tests failed: ansible-lint", result.stderr)
