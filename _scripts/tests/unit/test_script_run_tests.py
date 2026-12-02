# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import os
import shutil
import subprocess as sp
import sys
import unittest

from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest import mock

from testlib import RC, OutputMode, TESTS_PATH

from .fixtures import TempDirTestCase, captured, git, load_script

# The job (name, args) lists of the phases passed to the stubbed run_tests_parallel.
Phases = List[List[Tuple[str, List[str]]]]


class TestRunner(unittest.TestCase):
    """The runner in-process with a stubbed run_tests_parallel and a reduced test registry."""

    def setUp(self):
        self.script = load_script("__main__.py")
        self.tests = (
            self.script.TestSpec("ansible-lint", all_arg=True),
            self.script.TestSpec("python"),
            self.script.TestSpec("molecule", all_arg=True, opt_in=True, exclusive=True),
        )

    def main(
        self, *argv: str, rcs: Tuple[int, ...] = (), failures: Tuple[Tuple[str, ...], ...] = ()
    ) -> Tuple[int, List[Dict[str, Any]], List[str], str]:
        """Exit code, recorded calls, stdout lines and stderr; rcs and failures supply each phase's results."""
        calls = []

        def run(cmd, targets, subject=None, failed=None, **kwargs):
            index = len(calls)
            calls.append({"cmd": cmd, "targets": targets, "subject": subject, **kwargs})
            if failed is not None and index < len(failures):
                failed.extend(failures[index])
            return rcs[index] if index < len(rcs) else RC.OK

        with (
            captured() as (stdout, stderr),
            mock.patch.object(sys, "argv", ["tests", *argv]),
            mock.patch.object(self.script, "TESTS", self.tests),
            mock.patch.object(self.script, "run_tests_parallel", side_effect=run),
            self.assertRaises(SystemExit) as cm,
        ):
            self.script.main()
        return cm.exception.code, calls, stdout.getvalue().decode().splitlines(), stderr.getvalue()

    def phases(self, *argv: str, rcs: Tuple[int, ...] = ()) -> Tuple[int, Phases]:
        rc, calls, _, _ = self.main(*argv, rcs=rcs)
        return rc, [
            [(Path(target["args"][0]).stem, target["args"][1:]) for target in call["targets"]] for call in calls
        ]

    def test_selection(self):
        self.assertEqual(self.phases(), (RC.OK, [[("ansible-lint", []), ("python", [])]]))  # molecule is opt-in.
        self.assertEqual(
            self.phases("--all"), (RC.OK, [[("ansible-lint", ["--all"]), ("python", [])], [("molecule", ["--all"])]])
        )
        # The given order, exclusive tests last in their own phase.
        self.assertEqual(self.phases("python", "ansible-lint"), (RC.OK, [[("python", []), ("ansible-lint", [])]]))
        self.assertEqual(self.phases("molecule", "python"), (RC.OK, [[("python", [])], [("molecule", [])]]))
        self.assertEqual(self.phases("molecule"), (RC.OK, [[("molecule", [])]]))

    def test_bracket_args(self):
        self.assertEqual(
            self.phases("ansible-lint", "[", "molecule", "--", "-x", "]", "python", "[", "]"),
            (RC.OK, [[("ansible-lint", ["molecule", "--", "-x"]), ("python", [])]]),
        )
        self.assertEqual(
            self.phases("ansible-lint", "[", "--offline", "-x", "name", "]", "python", "[", "--pylint", "]"),
            (RC.OK, [[("ansible-lint", ["--offline", "-x", "name"]), ("python", ["--pylint"])]]),
        )
        # Arguments are passed verbatim: not split, not dropped when empty, not globbed.
        self.assertEqual(self.phases("python", "[", "a  b", "", "*", "]"), (RC.OK, [[("python", ["a  b", "", "*"])]]))

    def test_targets(self):
        _, calls, _, _ = self.main("python", "[", "--units", "]")
        self.assertEqual(calls[0]["cmd"], [sys.executable])
        tests_dir = TESTS_PATH.relative_to_cwd()  # Test paths are relative to the current directory, like the subject.
        script_path = tests_dir / "python.py"
        self.assertEqual(calls[0]["subject"], f"{tests_dir} python")
        self.assertEqual(calls[0]["targets"], [{"args": [script_path, "--units"], "subject": str(script_path)}])

    def test_workers(self):
        for argv, workers, buffered in (
            ((), 2, True),
            (("--workers", "1"), 1, False),
            (("--workers=3",), 3, True),
            (("--workers", "2", "python"), 1, False),  # A single test runs live on one worker.
        ):
            with self.subTest(argv=argv):
                rc, calls, _, _ = self.main(*argv)
                self.assertEqual(rc, RC.OK)
                self.assertEqual(calls[0]["max_workers"], workers)
                self.assertEqual(
                    calls[0]["output"], OutputMode.BUFFERED_PRINT_COMMAND if buffered else OutputMode.LIVE_PRINT_COMMAND
                )

        # The exclusive phase runs live.
        _, calls, _, _ = self.main("--all")
        self.assertEqual(
            [call["output"] for call in calls], [OutputMode.BUFFERED_PRINT_COMMAND, OutputMode.LIVE_PRINT_COMMAND]
        )

    def test_usage_errors(self):
        for argv in (
            ("unknown",),
            ("__init__",),
            ("[", "python", "]"),
            ("python", "]"),
            ("python", "["),
            ("python", "[", "]", "["),
            ("--all", "python"),
            ("--workers",),
            ("--workers", "x"),
            ("--workers", "0"),
            ("--workers-x", "1"),
        ):
            with self.subTest(argv=argv):
                self.assertEqual(self.main(*argv)[:3], (RC.USAGE, [], []))

    def test_help(self):
        rc, calls, stdout, stderr = self.main("--help")
        self.assertEqual((rc, calls), (RC.USAGE, []))
        self.assertEqual(stdout, ["ansible-lint (--all)", "python", "molecule (--all) (opt-in) (exclusive)"])
        self.assertIn(f"Usage: {sys.executable} ", stderr)

    def test_failures(self):
        # Every phase runs; the first failure wins, unless a phase was interrupted.
        self.assertEqual(self.phases("--all", rcs=(3,))[0], 3)
        self.assertEqual(self.phases("--all", rcs=(0, 3))[0], 3)
        self.assertEqual(self.phases("--all", rcs=(3, 4))[0], 3)
        rc, phases = self.phases("--all", rcs=(3, 130))
        self.assertEqual((rc, len(phases)), (130, 2))
        # An interrupted phase stops the run before the remaining phases.
        rc, phases = self.phases("--all", rcs=(130, 3))
        self.assertEqual((rc, len(phases)), (130, 1))

    def test_failed_summary(self):
        tests_dir = TESTS_PATH.relative_to_cwd()
        python_path = str(tests_dir / "python.py")
        lint_path = str(tests_dir / "ansible-lint.py")
        molecule_path = str(tests_dir / "molecule.py")
        # Failed tests of every phase are listed at the end, also when a phase was interrupted or skipped.
        for rcs, failures, expected in (
            ((3, 4), ((python_path,), (molecule_path,)), f"{python_path} {molecule_path}"),
            ((3, 0), ((python_path, lint_path), ()), f"{python_path} {lint_path}"),  # Completion order.
            ((0, 3), ((), (molecule_path,)), molecule_path),
            ((130, 3), ((python_path,), (molecule_path,)), python_path),  # Second phase never runs.
        ):
            with self.subTest(rcs=rcs, failures=failures):
                _, _, _, stderr = self.main("--all", rcs=rcs, failures=failures)
                summaries = [line for line in stderr.splitlines() if line.startswith("tests failed:")]
                self.assertEqual(summaries, [f"tests failed: {expected}"])
        self.assertNotIn("tests failed", self.main("--all")[3])
        # A single test reports itself.
        self.assertNotIn("tests failed", self.main("python", rcs=(1,), failures=((python_path,),))[3])

    def test_registry(self):
        names = [test.name for test in self.script.TESTS]
        self.assertEqual(sorted(names), sorted(path.stem for path in TESTS_PATH.glob("[a-zA-Z]*.py")))
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(names[-1], "molecule")
        for test in self.script.TESTS:
            self.assertEqual(test.exclusive, test.name == "molecule", test.name)


# The stub runner prints the current directory, the venv, the bytecode setting and its arguments.
STUB_RUNNER = """import os, sys
print(os.getcwd())
print(os.environ.get("VIRTUAL_ENV", ""))
print(os.environ.get("PYTHONDONTWRITEBYTECODE", ""), *(f"<{arg}>" for arg in sys.argv[1:]))
"""


class TestRunTestsSh(TempDirTestCase):
    """The shim in a throwaway git project, with a stub runner installed into _scripts/tests directories."""

    def setUp(self):
        super().setUp()
        git(self.tmp, "init", "-q")

    def write_runner(self, scripts_path: Path) -> None:
        self.write(f"{scripts_path.relative_to(self.tmp)}/tests/__main__.py", STUB_RUNNER)

    def install(self, scripts_path: Path) -> Path:
        scripts_path.mkdir(parents=True, exist_ok=True)
        return Path(shutil.copy2(TESTS_PATH.parent / "run-tests.sh", scripts_path))

    def run_script(self, script: Path, cwd: Path, *args: str) -> sp.CompletedProcess:
        env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
        return sp.run([script, *args], cwd=cwd, env=env, stdin=sp.DEVNULL, capture_output=True, text=True, check=False)

    def assert_runs(self, script: Path, cwd: Path, args, venv: str = ""):
        result = self.run_script(script, cwd, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [str(cwd), venv, " ".join(["1", *(f"<{arg}>" for arg in args)])])

    def test_arguments_and_directory(self):
        # Arguments are passed verbatim; the current directory is kept for relative test arguments.
        self.write_runner(self.tmp / "_scripts")
        script = self.install(self.tmp / "_scripts")
        subdirectory = self.tmp / "roles"
        subdirectory.mkdir()
        self.assert_runs(script, subdirectory, ["python", "[", "a  b", "", "*", "]"])

    def test_venv(self):
        self.write_runner(self.tmp / "_scripts")
        self.write("venv/bin/activate", 'export VIRTUAL_ENV="$(dirname "$(dirname "${BASH_SOURCE[0]}")")"\n')
        self.assert_runs(self.install(self.tmp / "_scripts"), self.tmp, [], venv=str(self.tmp / "venv"))

    def test_parent_repository(self):
        # Collections in a subdirectory, e.g. a submodule, with the script copied or symlinked into the parent.
        self.write_runner(self.tmp / "collections" / "_scripts")
        collections_script = self.install(self.tmp / "collections" / "_scripts")
        self.write("collections/venv/bin/activate", 'export VIRTUAL_ENV="collections"\n')
        for kind in ("copy", "symlink"):
            with self.subTest(kind=kind):
                script = self.tmp / "_scripts" / "run-tests.sh"
                if kind == "copy":
                    self.install(script.parent)
                else:
                    script.unlink()
                    script.symlink_to(collections_script)
                self.assert_runs(script, self.tmp, ["--all"], venv="collections")

    def test_ansible_subdirectory(self):
        self.write("ansible/ansible.cfg")
        self.write_runner(self.tmp / "ansible" / "_scripts")
        self.write("ansible/venv/bin/activate", 'export VIRTUAL_ENV="ansible"\n')
        self.assert_runs(self.install(self.tmp / "ansible" / "_scripts"), self.tmp, [], venv="ansible")

    def test_not_found(self):
        result = self.run_script(self.install(self.tmp / "_scripts"), self.tmp)
        self.assertEqual(result.returncode, RC.NOT_FOUND)
        self.assertEqual(result.stdout, "")
        self.assertIn("not found", result.stderr)
