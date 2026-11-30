#!/usr/bin/env python3
# pylint: disable=line-too-long,missing-function-docstring,missing-module-docstring
import os
import sys

from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

from testlib import (
    PYTHON_INTERPRETERS,
    PYTHON_PATHSPECS,
    RC,
    OutputMode,
    chdir_project,
    git_ls_files_with_interpreters,
    print_hint,
    run_tests,
    run_tests_parallel,
)

BLACK_PY_VERSION = "py312"
PYLINT_PY_VERSION = "3.12"

BLACK_CMD = ["black", "--check", "-l", "120", f"--target-version={BLACK_PY_VERSION}", "--"]
PYLINT_CMD = [
    "pylint",
    "--disable=duplicate-code,import-error",
    "--source-roots=_scripts/tests",
    f"--py-version={PYLINT_PY_VERSION}",
    "--",
]

# Unit tests of testlib and the test scripts.
UNITTEST_CMD = [sys.executable, "-m", "unittest", "discover", "-s", "unit", "-t", "."]
UNITTEST_DIR = Path(__file__).resolve().parent

args_parser = ArgumentParser(
    usage="python.py [--help] [--black] [--pylint] [--units] [PATHS...]",
    description="Run black and pylint on python scripts in the repository, and the unit tests of the test scripts.",
    epilog="Without arguments, run black in check mode, pylint, and the unit tests.",
)

args_parser.add_argument("--black", help="select: reformat files with black", action="store_true", default=False)
args_parser.add_argument("--pylint", help="select: run pylint", action="store_true", default=False)
args_parser.add_argument("--units", help="select: run the unit tests", action="store_true", default=False)
args_parser.add_argument("paths", help="[PATHS ...]", nargs="*")


def main() -> None:
    app_args = args_parser.parse_args()
    paths = chdir_project(app_args.paths) or git_ls_files_with_interpreters(PYTHON_PATHSPECS, PYTHON_INTERPRETERS)
    env = os.environ.copy()

    # Change python cache directory for read-only, agentic environments.
    # XDG_CACHE_HOME is usually unset, implying ~/.cache/...
    if "XDG_CACHE_HOME" not in env:
        tempdir = TemporaryDirectory(prefix="ansible-python-tests-")  # pylint: disable=consider-using-with
        env["XDG_CACHE_HOME"] = tempdir.name

    run_all = not (app_args.black or app_args.pylint or app_args.units)
    rc_black = rc_pylint = rc_units = RC.OK

    if (run_all and not app_args.paths) or app_args.units:
        units_env = env | {"TESTLIB_COLORS_ENABLED": "False", "TESTLIB_DEBUG": "False", "PYTHONDONTWRITEBYTECODE": "1"}
        rc_units = run_tests(UNITTEST_CMD, None, "unit tests", cwd=UNITTEST_DIR, env=units_env)

    # Run black live if asked explicitly, otherwise run it in a thread pool one by one which works
    # in restrictive sandboxes that disallow python process pools; see run_tests_parallel.
    if app_args.black:
        black_cmd = BLACK_CMD.copy()
        black_cmd.remove("--check")
        rc_black = run_tests(black_cmd, paths, env=env)
    elif run_all:
        rc_black = run_tests_parallel(BLACK_CMD, paths, env=env, output=OutputMode.ON_FAILURE_QUIET)
        if rc_black != RC.OK:
            print_hint(f"{sys.argv[0]} --black")

    if run_all or app_args.pylint:
        rc_pylint = run_tests(PYLINT_CMD, paths, env=env)

    RC.select(rc_black, rc_pylint, rc_units, sys_exit=True)


if __name__ == "__main__":
    main()
