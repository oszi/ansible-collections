# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import io
import sys
import unittest

from contextlib import redirect_stderr
from typing import Any, Dict, List, Tuple
from unittest import mock

from testlib import RC, TESTS_PATH

from .fixtures import load_script


class TestUnitTestsMain(unittest.TestCase):
    def main(self, *argv: str, rc: int = RC.OK) -> Tuple[int, List[Dict[str, Any]]]:
        """The exit code of main and the calls of the stubbed run_tests, which returns rc."""
        script = load_script("unit-tests.py")
        calls = []

        def run(cmd, targets=None, subject=None, **kwargs):
            calls.append({"cmd": cmd, "targets": targets, "subject": subject, **kwargs})
            if kwargs.get("sys_exit"):
                sys.exit(rc)
            return rc

        with (
            mock.patch.object(sys, "argv", ["unit-tests.py", *argv]),
            mock.patch.object(script, "run_tests", side_effect=run),
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as cm,
        ):
            script.main()
        return cm.exception.code, calls

    def test_main(self):
        rc, calls = self.main()
        self.assertEqual((rc, len(calls)), (RC.OK, 1))
        self.assertEqual(calls[0]["cmd"], [sys.executable, "-m", "unittest", "discover", "-s", "unit", "-t", "."])
        self.assertEqual((calls[0]["targets"], calls[0]["subject"], calls[0]["cwd"]), (None, "unit-tests", TESTS_PATH))
        self.assertEqual(calls[0]["env"]["TESTLIB_COLORS_ENABLED"], "False")
        self.assertEqual(calls[0]["env"]["PYTHONDONTWRITEBYTECODE"], "1")

    def test_passthrough_and_failure(self):
        rc, calls = self.main("--", "-k", "runner", "-v", rc=3)
        self.assertEqual((rc, len(calls)), (3, 1))
        self.assertEqual(calls[0]["cmd"][-3:], ["-k", "runner", "-v"])

    def test_usage_errors(self):
        for argv in (("-k", "runner"), ("unit",)):
            with self.subTest(argv=argv):
                self.assertEqual(self.main(*argv), (2, []))
