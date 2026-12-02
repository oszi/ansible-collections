# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import os
import subprocess as sp
import unittest

from unittest import mock

from testlib import RC, OutputMode, getenv_bool, print_debug, print_hint, split_passthrough_args


class TestRC(unittest.TestCase):
    def test_status(self):
        self.assertEqual(RC.status(0), 0)
        self.assertEqual(RC.status(-2), 130)  # Signal of a subprocess.
        self.assertEqual(RC.status(-100), RC.SIGNAL_MAX)
        self.assertEqual(RC.status(1000), RC.RC_MAX)
        with self.assertRaises(TypeError):
            RC.status("1")
        with self.assertRaises(SystemExit) as ctx:
            RC.status(3, sys_exit=True)
        self.assertEqual(ctx.exception.code, 3)

    def test_select(self):
        self.assertEqual(RC.select(), RC.OK)
        self.assertEqual(RC.select(0, 2, 1), 2)  # First failure.
        self.assertEqual(RC.select(1, 0, RC.INTERRUPT, -9), RC.INTERRUPT)  # First signal.
        self.assertEqual(RC.select(1, -15), 143)

    def test_is_early_exit(self):
        for rc in (RC.TIMEOUT, RC.INTERRUPT, -9):
            self.assertTrue(RC.is_early_exit(rc), rc)
        for rc in (RC.OK, RC.ERROR, RC.SIGNAL_BASE, RC.SIGNAL_MAX + 1):
            self.assertFalse(RC.is_early_exit(rc), rc)


class TestOutputMode(unittest.TestCase):
    def test_reporting(self):
        # Status, command, failure reporting.
        cases = {
            OutputMode.LIVE_PRINT_STATUS: (True, True, True),
            OutputMode.LIVE_PRINT_COMMAND: (False, True, False),
            OutputMode.LIVE_QUIET: (False, False, True),
            OutputMode.BUFFERED_PRINT_STATUS: (True, True, True),
            OutputMode.BUFFERED_PRINT_COMMAND: (False, True, False),
            OutputMode.BUFFERED_QUIET: (False, False, True),
            OutputMode.ON_FAILURE_PRINT_STATUS: (True, True, True),
            OutputMode.ON_FAILURE_QUIET: (False, False, True),
            OutputMode.DISCARD: (False, False, True),
        }
        self.assertEqual(set(cases), set(OutputMode))
        for mode, expected in cases.items():
            with self.subTest(mode=mode):
                self.assertEqual((mode.prints_status, mode.prints_command, mode.prints_failures), expected)

    def test_streams(self):
        # Buffered, on-failure, stdout, stderr, stdin.
        cases = {
            OutputMode.LIVE_PRINT_STATUS: (False, False, None, None, None),
            OutputMode.LIVE_PRINT_COMMAND: (False, False, None, None, None),
            OutputMode.LIVE_QUIET: (False, False, None, None, None),
            OutputMode.BUFFERED_PRINT_STATUS: (True, False, sp.PIPE, sp.STDOUT, sp.DEVNULL),
            OutputMode.BUFFERED_PRINT_COMMAND: (True, False, sp.PIPE, sp.STDOUT, sp.DEVNULL),
            OutputMode.BUFFERED_QUIET: (True, False, sp.PIPE, sp.STDOUT, sp.DEVNULL),
            OutputMode.ON_FAILURE_PRINT_STATUS: (True, True, sp.PIPE, sp.STDOUT, sp.DEVNULL),
            OutputMode.ON_FAILURE_QUIET: (True, True, sp.PIPE, sp.STDOUT, sp.DEVNULL),
            OutputMode.DISCARD: (False, False, sp.DEVNULL, sp.STDOUT, None),
        }
        self.assertEqual(set(cases), set(OutputMode))
        for mode, (buffered, on_failure, stdout, stderr, stdin) in cases.items():
            with self.subTest(mode=mode):
                self.assertEqual((mode.is_buffered, mode.is_on_failure), (buffered, on_failure))
                self.assertEqual((mode.stdout, mode.stderr, mode.stdin), (stdout, stderr, stdin))
                self.assertEqual(mode.stdargs, {"stdout": stdout, "stderr": stderr, "stdin": stdin})


class TestConsole(unittest.TestCase):
    def test_split_passthrough_args(self):
        self.assertEqual(split_passthrough_args(["a", "b"]), (["a", "b"], []))
        self.assertEqual(split_passthrough_args(["a", "--", "b", "--"]), (["a"], ["b", "--"]))
        self.assertEqual(split_passthrough_args(["a", "--", "b"], keep_separator=True), (["a"], ["--", "b"]))

    def test_getenv_bool(self):
        with mock.patch.dict(os.environ, {"TESTLIB_X": "Yes", "TESTLIB_Y": "0"}):
            self.assertTrue(getenv_bool("TESTLIB_X"))
            self.assertFalse(getenv_bool("TESTLIB_Y", True))
            self.assertTrue(getenv_bool("TESTLIB_UNSET", True))

    def test_print_items_not_str(self):
        for func in (print_hint, print_debug):
            with self.assertRaises(TypeError):
                func("message", "items")
            with self.assertRaises(TypeError):
                func("message", b"items")
