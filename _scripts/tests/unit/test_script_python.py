# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import io
import sys
import unittest

from contextlib import redirect_stderr
from typing import Dict, List, Tuple
from unittest import mock

from testlib import RC

from .fixtures import load_script


class TestPythonMain(unittest.TestCase):
    def setUp(self):
        self.runs = []

    def main(self, *argv: str, rcs: Dict[str, int] | None = None) -> Tuple[int, List[str]]:
        """The exit code of main and the subjects of the stubbed runs, which return their code in rcs."""
        script = load_script("python.py")
        subjects = []
        self.runs.clear()

        def run(cmd, targets=None, subject=None, **_kwargs):
            subjects.append(subject or cmd[0])
            self.runs.append((cmd, targets))
            return (rcs or {}).get(subjects[-1], RC.OK)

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
        return cm.exception.code, subjects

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
                self.assertEqual(self.main(*argv), (RC.OK, subjects))
                for subject, (cmd, targets) in zip(subjects, self.runs):
                    if subject in ("black", "pylint"):
                        self.assertEqual(targets, paths)
                    if subject == "black":
                        self.assertEqual("--check" in cmd, "--black" not in argv)

    def test_failures(self):
        # Every failure fails the test, after running the rest.
        for subject in ("unit tests", "black", "pylint"):
            with self.subTest(subject=subject):
                self.assertEqual(self.main(rcs={subject: 3}), (3, ["unit tests", "black", "pylint"]))
        self.assertEqual(self.main("--units", rcs={"unit tests": 3}), (3, ["unit tests"]))
        self.assertEqual(self.main("--black", rcs={"black": 3}), (3, ["black"]))
