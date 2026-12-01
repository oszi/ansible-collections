# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import io
import os
import unittest

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from tempfile import TemporaryDirectory

from testlib import (
    RC,
    OutputMode,
    boolean_test_decorator,
    elapsed,
    error_code,
    failure,
    require_commands,
    run_shell_get_lines,
    run_test_cmd,
    run_tests,
    run_tests_parallel,
)


@contextmanager
def captured():
    """Captured stdout bytes, as the runner writes subprocess output to sys.stdout.buffer, and stderr text."""
    stdout_bytes, stderr = io.BytesIO(), io.StringIO()
    stdout = io.TextIOWrapper(stdout_bytes, encoding="utf-8")
    with redirect_stdout(stdout), redirect_stderr(stderr):
        yield stdout_bytes, stderr
    stdout.detach()  # Keep the buffer readable after the wrapper is collected.


class TestRunTestCmd(unittest.TestCase):
    def test_rc(self):
        with captured() as (_, stderr):
            self.assertEqual(run_test_cmd(["true"], [], "t", output=OutputMode.DISCARD), RC.OK)
            self.assertEqual(run_test_cmd(["sh", "-c", "exit 3"], [], "t", output=OutputMode.DISCARD), 3)
            self.assertEqual(run_test_cmd(["sh", "-c", "kill -INT $$"], [], "t", output=OutputMode.DISCARD), 130)
            self.assertEqual(run_test_cmd(["sleep", "5"], [], "t", timeout=0.1, output=OutputMode.DISCARD), RC.TIMEOUT)
            self.assertEqual(run_test_cmd(["/nonexistent"], [], "t", output=OutputMode.DISCARD), RC.ERROR)
        self.assertIn("t has timed out", stderr.getvalue())

    def test_targets_appended(self):
        with captured() as (stdout, _):
            run_test_cmd(["echo", "a"], ["b", "c"], "t", output=OutputMode.BUFFERED_QUIET)
        self.assertEqual(stdout.getvalue(), b"a b c\n")

    def test_on_failure_output(self):
        with captured() as (stdout, _):
            run_test_cmd(["echo", "ok"], [], "t", output=OutputMode.ON_FAILURE_QUIET)
            run_test_cmd(["sh", "-c", "echo out; echo err >&2; exit 1"], [], "t", output=OutputMode.ON_FAILURE_QUIET)
        self.assertEqual(stdout.getvalue(), b"out\nerr\n")

    def test_type_errors(self):
        with self.assertRaises(TypeError):
            run_test_cmd("true", [], "t")
        with self.assertRaises(TypeError):
            run_test_cmd(["true"], "", "t")


class TestRunTests(unittest.TestCase):
    def test_nothing_to_test(self):
        with captured() as (_, stderr):
            self.assertEqual(run_tests(["false"], []), RC.OK)
            self.assertEqual(run_tests_parallel(["false"], []), RC.OK)
        self.assertIn("nothing to test", stderr.getvalue())

    def test_parallel(self):
        with captured() as (stdout, _), TemporaryDirectory() as tempdir:
            targets = [{"args": ["-c", "pwd"], "cwd": tempdir}, {"args": ["-c", "exit 2"]}, {"args": ["-c", "true"]}]
            self.assertEqual(run_tests_parallel(["sh"], targets, output=OutputMode.BUFFERED_QUIET), 2)
            self.assertEqual(stdout.getvalue().decode().strip(), os.path.realpath(tempdir))

    def test_subject(self):
        with captured() as (_, stderr):
            self.assertEqual(run_tests(["true"], None, "custom", output=OutputMode.BUFFERED_WITH_STATUS), RC.OK)
            self.assertEqual(run_tests(["true"], [], "custom"), RC.OK)
            self.assertEqual(run_tests(["false"], None, output=OutputMode.BUFFERED_WITH_STATUS), RC.ERROR)
        for message in ("custom passed", "custom: nothing to test!", "false failed"):
            self.assertIn(message, stderr.getvalue())

    def test_parallel_subject(self):
        targets = ["exit 3", {"args": ["exit 0"], "subject": "named"}]
        with captured() as (_, stderr):
            self.assertEqual(run_tests_parallel(["sh", "-c"], targets, "custom", max_workers=1), 3)
            self.assertEqual(run_tests_parallel(["sh", "-c"], ["exit 4"], max_workers=1), 4)
        for message in ("custom: exit 3 failed", "named passed", "custom failed", "sh: exit 4 failed", "sh failed"):
            self.assertIn(message, stderr.getvalue())

    def test_sys_exit(self):
        with captured(), self.assertRaises(SystemExit) as ctx:
            run_tests(["sh", "-c", "exit 5"], None, sys_exit=True)
        self.assertEqual(ctx.exception.code, 5)
        with captured(), self.assertRaises(SystemExit) as ctx:
            run_tests_parallel(["sh", "-c"], ["exit 0", "exit 5"], sys_exit=True)
        self.assertEqual(ctx.exception.code, 5)

    def test_parallel_signal_wins(self):
        targets = ["exit 1", "kill -TERM $$", "exit 2"]
        with captured():
            self.assertEqual(run_tests_parallel(["sh", "-c"], targets, max_workers=1, output=OutputMode.DISCARD), 143)


class TestRequireCommands(unittest.TestCase):
    def test_found(self):
        with captured() as (_, stderr):
            self.assertIsNone(require_commands("sh", "true"))
        self.assertEqual(stderr.getvalue(), "")

    def test_missing(self):
        with captured() as (_, stderr), self.assertRaises(SystemExit) as ctx:
            require_commands("sh", "nonexistent-testlib-command")
        self.assertEqual(ctx.exception.code, RC.ERROR)
        self.assertIn("nonexistent-testlib-command not found!", stderr.getvalue())
        self.assertIn("source venv/bin/activate", stderr.getvalue())


class TestElapsed(unittest.TestCase):
    def test_elapsed(self):
        for seconds, prefix, expected in (
            (None, " in ", ""),
            (0, "", "0.00s"),
            (1.234, "", "1.23s"),
            (59.994, "", "59.99s"),
            (61, "", "1m 1s"),
            (119.6, "", "2m 0s"),  # Rounded.
            (3661, "", "1h 1m 1s"),
            (1.5, " in ", " in 1.50s"),
            (61, " after ", " after 1m 1s"),
        ):
            with self.subTest(seconds=seconds, prefix=prefix):
                self.assertEqual(elapsed(seconds, prefix), expected)


class TestRunShellGetLines(unittest.TestCase):
    def test_lines(self):
        self.assertEqual(run_shell_get_lines("printf 'a\\nb\\na\\n'"), ["a", "b", "a"])
        self.assertEqual(run_shell_get_lines("printf 'a\\nb\\na\\n'", unique=True), ["a", "b"])
        self.assertEqual(run_shell_get_lines("true"), [])

    def test_null_delimited(self):
        self.assertEqual(run_shell_get_lines("printf 'a\\r\\0b\\nc\\0'", null_delimited=True), ["a\r", "b\nc"])
        self.assertEqual(run_shell_get_lines("true", null_delimited=True), [])

    def test_failure_exits(self):
        with captured(), self.assertRaises(SystemExit) as ctx:
            run_shell_get_lines("exit 5")
        self.assertEqual(ctx.exception.code, 5)


class TestResults(unittest.TestCase):
    def test_rc_ok_rejected(self):
        for func in (error_code, failure):
            with self.assertRaises(ValueError):
                func("t", RC.OK)

    def test_boolean_test_decorator(self):
        for result, code in ((True, RC.OK), (False, RC.ERROR), (None, RC.ERROR)):
            with captured(), self.assertRaises(SystemExit) as ctx:
                boolean_test_decorator("t")(lambda result=result: result)()
            self.assertEqual(ctx.exception.code, code)
