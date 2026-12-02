# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import json
import os
import signal
import subprocess as sp
import sys
import unittest

from concurrent.futures import Future
from tempfile import TemporaryDirectory
from threading import Event
from unittest import mock

from testlib import (
    RC,
    TESTS_PATH,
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

from .fixtures import captured


def interrupted_run():
    """Run only in a child process: interrupt the waiting runner, then let its active job fail."""
    waiting, interrupted = Event(), Event()
    future_result = Future.result

    def wait_for_result(future, timeout=None):
        waiting.set()
        return future_result(future, timeout)

    def handle_interrupt(_signum, _frame):
        interrupted.set()
        raise KeyboardInterrupt

    def run_job(*_args, **_kwargs):
        if not waiting.wait(5):
            raise TimeoutError("Runner did not wait for the job")
        os.kill(os.getpid(), signal.SIGINT)
        if not interrupted.wait(5):
            raise TimeoutError("Runner did not receive SIGINT")
        return 3

    signal.signal(signal.SIGINT, handle_interrupt)
    failed = []
    with (
        captured(),
        mock.patch.object(Future, "result", new=wait_for_result),
        mock.patch("testlib.runner.run_test_cmd", side_effect=run_job),
    ):
        rc = run_tests_parallel(["sh"], ["job"], "custom", max_workers=1, failed=failed)
    return rc, failed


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

    def test_print_command(self):
        # The command is printed, but neither a success nor a failure footer: the command reports its own status.
        for output in (OutputMode.LIVE_PRINT_COMMAND, OutputMode.BUFFERED_PRINT_COMMAND):
            with self.subTest(output=output), captured() as (stdout, stderr):
                self.assertEqual(run_test_cmd(["sh", "-c", "echo ok"], [], "t", output=output), RC.OK)
                self.assertEqual(run_test_cmd(["sh", "-c", "echo out; exit 3"], [], "t", output=output), 3)
            self.assertEqual(stderr.getvalue().count("Running: sh -c"), 2)
            self.assertNotIn("t passed", stderr.getvalue())
            self.assertNotIn("t failed", stderr.getvalue())
            if output.is_buffered:
                self.assertEqual(stdout.getvalue(), b"ok\nout\n")

        # Errors of the command itself are still reported.
        with captured() as (_, stderr):
            self.assertEqual(
                run_test_cmd(["/nonexistent"], [], "t", output=OutputMode.BUFFERED_PRINT_COMMAND), RC.ERROR
            )
            self.assertEqual(
                run_test_cmd(["sleep", "5"], [], "t", timeout=0.1, output=OutputMode.LIVE_PRINT_COMMAND), RC.TIMEOUT
            )
        self.assertIn("t failed", stderr.getvalue())
        self.assertIn("t has timed out", stderr.getvalue())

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
            self.assertEqual(run_tests(["true"], None, "custom", output=OutputMode.BUFFERED_PRINT_STATUS), RC.OK)
            self.assertEqual(run_tests(["true"], [], "custom"), RC.OK)
            self.assertEqual(run_tests(["false"], None, output=OutputMode.BUFFERED_PRINT_STATUS), RC.ERROR)
        for message in ("custom passed", "custom: nothing to test!", "false failed"):
            self.assertIn(message, stderr.getvalue())

    def test_parallel_subject(self):
        targets = ["exit 3", {"args": ["exit 0"], "subject": "named"}]
        with captured() as (_, stderr):
            self.assertEqual(run_tests_parallel(["sh", "-c"], targets, "custom", max_workers=1), 3)
            self.assertEqual(run_tests_parallel(["sh", "-c"], ["exit 4"], max_workers=1), 4)
        for message in ("custom: exit 3 failed", "named passed", "custom failed", "sh: exit 4 failed", "sh failed"):
            self.assertIn(message, stderr.getvalue())

    def test_parallel_failed(self):
        failed = []
        targets = ["exit 3", {"args": ["exit 0"], "subject": "named"}, {"args": ["exit 1"], "subject": "other"}]
        with captured():
            rc = run_tests_parallel(
                ["sh", "-c"], targets, "custom", max_workers=1, failed=failed, output=OutputMode.DISCARD
            )
        self.assertEqual((rc, failed), (3, ["custom: exit 3", "other"]))  # In completion order.

    def test_parallel_failed_raised(self):
        # A job raising out of run_test_cmd is recorded before the error ends the run.
        failed = []
        with captured(), mock.patch("testlib.runner.run_test_cmd", side_effect=OSError("raised")):
            rc = run_tests_parallel(["sh", "-c"], ["exit 0"], "custom", max_workers=1, failed=failed)
        self.assertEqual((rc, failed), (RC.ERROR, ["custom: exit 0"]))

    def test_parallel_failed_interrupted(self):
        result = sp.run(
            [
                sys.executable,
                "-c",
                "import json; from unit.test_testlib_runner import interrupted_run; print(json.dumps(interrupted_run()))",
            ],
            cwd=TESTS_PATH,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [RC.INTERRUPT, ["custom: job"]])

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
        self.assertEqual(ctx.exception.code, RC.NOT_FOUND)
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
