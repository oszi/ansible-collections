# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import os
import shutil
import subprocess as sp

from pathlib import Path

from testlib import TESTS_PATH

from .fixtures import TempDirTestCase, git

# Stub tests print their name and each argument in <>, and fail if named in STUB_FAIL.
STUB_TEST = """#!/bin/sh
name=$(basename "$0" .py)
printf '%s' "$name"
for arg in "$@"; do printf ' <%s>' "$arg"; done
echo
[ "$name" != "${STUB_FAIL-}" ]
"""
STUB_TESTS = ("ansible-lint", "molecule", "python", "__init__")  # --all supported, opt-in, plain, not a test.


class RunTestsShTestCase(TempDirTestCase):
    """A throwaway git project as self.tmp, with run-tests.sh and stub tests installed into _scripts directories."""

    def setUp(self):
        super().setUp()
        git(self.tmp, "init", "-q")

    def write_stubs(self, scripts_path: Path) -> None:
        for name in STUB_TESTS:
            self.write(f"{scripts_path.relative_to(self.tmp)}/tests/{name}.py", STUB_TEST).chmod(0o755)

    def install(self, scripts_path: Path) -> Path:
        scripts_path.mkdir(parents=True, exist_ok=True)
        return Path(shutil.copy2(TESTS_PATH.parent / "run-tests.sh", scripts_path))

    def run_script(self, script: Path, cwd: Path, *args: str, fail: str = "") -> sp.CompletedProcess:
        return sp.run(
            [script, *args],
            cwd=cwd,
            env={**os.environ, "STUB_FAIL": fail},
            stdin=sp.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_runs(self, script: Path, cwd: Path, args, lines):
        result = self.run_script(script, cwd, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([line.rstrip() for line in result.stdout.splitlines()], lines)


class TestRunTestsSh(RunTestsShTestCase):
    def setUp(self):
        super().setUp()
        self.scripts_path = self.tmp / "_scripts"
        self.write_stubs(self.scripts_path)
        self.script = self.install(self.scripts_path)

    def run_tests_sh(self, *args: str, fail: str = "") -> sp.CompletedProcess:
        return self.run_script(self.script, self.scripts_path, *args, fail=fail)

    def assert_runs_sh(self, args, lines):
        self.assert_runs(self.script, self.scripts_path, args, lines)

    def test_selection(self):
        self.assert_runs_sh([], ["ansible-lint", "python"])  # molecule is opt-in.
        self.assert_runs_sh(["--all"], ["ansible-lint <--all>", "molecule <--all>", "python"])
        self.assert_runs_sh(["python", "molecule"], ["python", "molecule"])

    def test_bracket_args(self):
        self.assert_runs_sh(
            ["ansible-lint", "[", "molecule", "--", "-x", "]", "python", "[", "]"],
            ["ansible-lint <molecule> <--> <-x>", "python"],
        )
        self.assert_runs_sh(
            ["ansible-lint", "[", "--offline", "-x", "name", "]", "python", "[", "--pylint", "]"],
            ["ansible-lint <--offline> <-x> <name>", "python <--pylint>"],
        )
        # Arguments are passed verbatim: not split, not dropped when empty, not globbed.
        self.assert_runs_sh(["python", "[", "a  b", "", "*", "]"], ["python <a  b> <> <*>"])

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


class TestRunTestsShLayouts(RunTestsShTestCase):
    """Project layouts found from the git toplevel, run from the project root."""

    def assert_selection(self, script: Path):
        self.assert_runs(script, self.tmp, [], ["ansible-lint", "python"])

    def test_parent_repository(self):
        # Collections in a subdirectory, e.g. a submodule, with the script copied or symlinked into the parent.
        self.write_stubs(self.tmp / "collections" / "_scripts")
        collections_script = self.install(self.tmp / "collections" / "_scripts")
        for kind in ("copy", "symlink"):
            with self.subTest(kind=kind):
                script = self.tmp / "_scripts" / "run-tests.sh"
                if kind == "copy":
                    self.install(script.parent)
                else:
                    script.unlink()
                    script.symlink_to(collections_script)
                self.assert_selection(script)

    def test_ansible_subdirectory(self):
        self.write("ansible/ansible.cfg")
        self.write_stubs(self.tmp / "ansible" / "_scripts")
        self.assert_selection(self.install(self.tmp / "ansible" / "_scripts"))

    def test_not_found(self):
        result = self.run_script(self.install(self.tmp / "_scripts"), self.tmp)
        self.assertEqual(result.returncode, 127)
        self.assertEqual(result.stdout, "")
        self.assertIn("not found", result.stderr)
