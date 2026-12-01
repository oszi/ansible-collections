# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import io
import sys
import unittest

from contextlib import redirect_stderr
from typing import Any, Dict, List, Tuple
from unittest import mock

from testlib import RC

from .fixtures import load_script


class TestPythonMain(unittest.TestCase):
    def main(self, *argv: str, rcs: Dict[str, int] | None = None) -> Tuple[int, List[Tuple[str, List[str], Any]]]:
        """The exit code of main and the (subject, cmd, targets) of the stubbed runs, which return their code in rcs."""
        script = load_script("python.py")
        runs = []

        def run(cmd, targets=None, subject=None, **_kwargs):
            subject = subject or cmd[0]
            runs.append((subject, cmd, targets))
            return (rcs or {}).get(subject, RC.OK)

        with (
            mock.patch.object(sys, "argv", ["python.py", *argv]),
            mock.patch.object(script, "chdir_project", side_effect=list),
            mock.patch.object(script, "git_ls_files_with_interpreters", return_value=["x.py"]),
            mock.patch.object(script, "run_tests", side_effect=run),
            mock.patch.object(script, "run_tests_parallel", side_effect=run),
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as cm,
        ):
            script.main()
        return cm.exception.code, runs

    def subjects(self, *argv: str, rcs: Dict[str, int] | None = None) -> Tuple[int, List[str]]:
        rc, runs = self.main(*argv, rcs=rcs)
        return rc, [subject for subject, _, _ in runs]

    def test_selection(self):
        for argv, subjects, paths in (
            ((), ["unit tests", "black", "pylint"], ["x.py"]),
            (("given.py", "other.py"), ["black", "pylint"], ["given.py", "other.py"]),  # Skips unit tests.
            (("--units", "given.py"), ["unit tests"], None),
            (("--black",), ["black"], ["x.py"]),
            (("--black", "given.py"), ["black"], ["given.py"]),
            (("--pylint", "--units"), ["unit tests", "pylint"], ["x.py"]),
        ):
            with self.subTest(argv=argv):
                rc, runs = self.main(*argv)
                self.assertEqual((rc, [subject for subject, _, _ in runs]), (RC.OK, subjects))
                for subject, cmd, targets in runs:
                    if subject in ("black", "pylint"):
                        self.assertEqual(targets, paths)
                    if subject == "black":
                        self.assertEqual("--check" in cmd, "--black" not in argv)

    def test_failures(self):
        # Every failure fails the test, after running the rest.
        for subject in ("unit tests", "black", "pylint"):
            with self.subTest(subject=subject):
                self.assertEqual(self.subjects(rcs={subject: 3}), (3, ["unit tests", "black", "pylint"]))
        self.assertEqual(self.subjects("--units", rcs={"unit tests": 3}), (3, ["unit tests"]))
        self.assertEqual(self.subjects("--black", rcs={"black": 3}), (3, ["black"]))
