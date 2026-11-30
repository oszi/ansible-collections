# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import os
import shutil
import subprocess as sp
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory

from .fixtures import TESTS_PATH, git

# Stub tests print their name and each argument in <>, and fail if named in STUB_FAIL.
STUB_TEST = """#!/bin/sh
name=$(basename "$0" .py)
printf '%s' "$name"
for arg in "$@"; do printf ' <%s>' "$arg"; done
echo
[ "$name" != "${STUB_FAIL-}" ]
"""
STUB_TESTS = ("ansible-lint", "molecule", "python", "__init__")  # --all supported, opt-in, plain, not a test.


class TestRunTestsSh(unittest.TestCase):
    def setUp(self):
        tempdir = TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(tempdir.cleanup)
        self.project = Path(tempdir.name)
        self.tests_path = self.project / "_scripts" / "tests"
        self.tests_path.mkdir(parents=True)
        shutil.copy2(TESTS_PATH.parent / "run-tests.sh", self.tests_path.parent)

        for name in STUB_TESTS:
            stub = self.tests_path / f"{name}.py"
            stub.write_text(STUB_TEST, encoding="utf-8")
            stub.chmod(0o755)
        git(self.project, "init", "-q")

    def run_tests_sh(self, *args: str, fail: str = "") -> sp.CompletedProcess:
        env = {**os.environ, "STUB_FAIL": fail}
        return sp.run(
            [self.tests_path.parent / "run-tests.sh", *args],
            cwd=self.tests_path.parent,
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
        self.assert_runs(["--all"], ["ansible-lint <--all>", "molecule <--all>", "python"])
        self.assert_runs(["python", "molecule"], ["python", "molecule"])

    def test_bracket_args(self):
        self.assert_runs(
            ["ansible-lint", "[", "molecule", "--", "-x", "]", "python", "[", "]"],
            ["ansible-lint <molecule> <--> <-x>", "python"],
        )
        # Arguments are passed verbatim: not split, not dropped when empty, not globbed.
        self.assert_runs(["python", "[", "a  b", "", "*", "]"], ["python <a  b> <> <*>"])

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
