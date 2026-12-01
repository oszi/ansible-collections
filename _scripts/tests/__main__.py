#!/usr/bin/env python3
# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import os
import sys
import time

from dataclasses import dataclass
from typing import List, NoReturn, Optional, Tuple

from testlib import (
    TESTS_PATH,
    Color,
    OutputMode,
    ProjectPath,
    RC,
    error_code,
    print_bell,
    print_error,
    run_tests_parallel,
)

PYTHON_CMD = [sys.executable]

DEFAULT_WORKERS = 2
BELL_AFTER_SECONDS = 3


@dataclass(frozen=True)
class TestSpec:
    name: str
    # Accepts --all to test everything instead of changed paths.
    all_arg: bool = False
    # Runs only when requested by name or with --all.
    opt_in: bool = False
    # Runs alone after the other tests, e.g. expensive tests.
    exclusive: bool = False

    @property
    def path(self) -> ProjectPath:
        return TESTS_PATH.relative_to_cwd() / f"{self.name}.py"


Job = Tuple[TestSpec, List[str]]

# Ordered; longest non-exclusive tests first, so they never share a worker.
TESTS = (
    TestSpec("ansible-lint", all_arg=True),  # ~2m --all
    TestSpec("ansible-test", all_arg=True),  # ~30s --all
    TestSpec("python"),  # ~10s
    TestSpec("unit-tests"),  # ~3s
    TestSpec("shellcheck"),
    TestSpec("ansible-vault"),
    TestSpec("galaxy-tags"),
    TestSpec("molecule", all_arg=True, opt_in=True, exclusive=True),  # ~45m --all
)


def find_test(name: str) -> Optional[TestSpec]:
    return next((test for test in TESTS if test.name == name), None)


def exit_with_usage() -> NoReturn:
    tests_dir = TESTS_PATH.relative_to_cwd()
    print(
        Color.GRAY(
            f"Usage: {PYTHON_CMD[0]} {tests_dir} [-h|--help] [--workers N] [--all | TEST [ '[' TEST_ARGS ... ']' ] ...]",
            f"Tests run in the given order on N workers (default {DEFAULT_WORKERS}, 1 for live output);",
            "exclusive tests run alone afterwards. Tests:",
            sep="\n",
        ),
        file=sys.stderr,
    )

    for test in TESTS:
        all_suffix = " (--all)" if test.all_arg else ""
        opt_in_suffix = " (opt-in)" if test.opt_in else ""
        exclusive_suffix = " (exclusive)" if test.exclusive else ""
        print(f"{test.name}{all_suffix}{opt_in_suffix}{exclusive_suffix}")
    RC.status(2, sys_exit=True)


def split_workers_arg(args: List[str]) -> Tuple[int, List[str]] | NoReturn:
    workers = DEFAULT_WORKERS
    if args and args[0].startswith("--workers"):
        option, sep, value = args[0].partition("=")
        if option != "--workers":
            error_code(f"Unknown option: {args[0]}", sys_exit=True)
        if value:
            args = args[1:]
        elif not sep and len(args) > 1:
            value, args = args[1], args[2:]
        try:
            workers = int(value)
        except ValueError:
            error_code("--workers must be a number!", sys_exit=True)
        if workers < 1:
            error_code("--workers must be at least 1!", sys_exit=True)
    return workers, args


def parse_test_args(args: List[str]) -> List[Job] | NoReturn:
    jobs: List[Job] = []
    in_args = after_name = False
    for arg in args:
        if in_args:
            if arg == "]":
                in_args = False
            else:
                jobs[-1][1].append(arg)
        elif arg == "[":
            if not after_name:
                error_code("'[' must follow a test name!", sys_exit=True)
            in_args, after_name = True, False
        elif arg == "]":
            error_code("']' unmatched!", sys_exit=True)
        elif test := find_test(arg):
            jobs.append((test, []))
            after_name = True
        else:
            tests_dir = TESTS_PATH.relative_to_cwd()
            error_code(f"{tests_dir / arg}.py not found!", RC.NOT_FOUND, sys_exit=True)
    if in_args:
        error_code("'[' unclosed!", sys_exit=True)
    return jobs


def select_jobs(args: List[str]) -> List[Job] | NoReturn:
    if not args:
        return [(test, []) for test in TESTS if not test.opt_in]
    if args[0] == "--all":
        if len(args) != 1:
            error_code("--all takes no other arguments!", sys_exit=True)
        return [(test, ["--all"] if test.all_arg else []) for test in TESTS]
    if args[0] in ("-h", "--help"):
        exit_with_usage()
    return parse_test_args(args)


def get_phases_from_jobs(jobs: List[Job]) -> List[List[Job]]:
    phases = [[job for job in jobs if not job[0].exclusive], *([job] for job in jobs if job[0].exclusive)]
    return [phase for phase in phases if phase]


def run_jobs(jobs: List[Job], max_workers: int) -> List[int]:
    rcs: List[int] = []
    failed: List[str] = []
    tests_dir_str = str(TESTS_PATH.relative_to_cwd())
    for phase in get_phases_from_jobs(jobs):
        targets = [{"args": [test.path, *args], "subject": test.name} for test, args in phase]
        subject = " ".join([tests_dir_str] + [test.name for test, _ in phase])
        workers = max_workers if len(targets) > 1 else 1
        output = OutputMode.BUFFERED_PRINT_COMMAND if workers > 1 else OutputMode.LIVE_PRINT_COMMAND

        rc = run_tests_parallel(PYTHON_CMD, targets, subject, max_workers=workers, failed=failed, output=output)
        rcs.append(rc)
        if RC.is_signal(rc):
            break

    if failed and len(jobs) > 1:  # A single test reports itself.
        print_error(f"tests failed: {' '.join(failed)}")
    return rcs


def main() -> NoReturn:
    workers, args = split_workers_arg(sys.argv[1:])
    jobs = select_jobs(args)

    os.environ.setdefault("TESTLIB_COLORS_ENABLED", str(Color.COLORS_ENABLED))
    start = time.monotonic()
    rcs = run_jobs(jobs, workers)
    print_bell(start, BELL_AFTER_SECONDS)
    RC.select(*rcs, sys_exit=True)


if __name__ == "__main__":
    main()
