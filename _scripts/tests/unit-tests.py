#!/usr/bin/env python3
# pylint: disable=invalid-name,line-too-long,missing-function-docstring,missing-module-docstring
import os
import sys

from argparse import ArgumentParser

from testlib import TESTS_PATH, run_tests, split_passthrough_args

UNITTEST_CMD = [sys.executable, "-m", "unittest", "discover", "-s", "unit", "-t", "."]

# Deterministic testlib output in the tested processes, and no bytecode in read-only environments.
UNITTEST_ENV = {"TESTLIB_COLORS_ENABLED": "False", "TESTLIB_DEBUG": "False", "PYTHONDONTWRITEBYTECODE": "1"}

args_parser = ArgumentParser(
    usage="unit-tests.py [--help] [-- UNITTEST_ARGS ...]",
    description="Run the unit tests of the test scripts and testlib in _scripts/tests/unit.",
    epilog="Arguments after -- are passed to unittest discover verbatim, e.g. -- -k PATTERN.",
)


def main() -> None:
    own_args, unittest_args = split_passthrough_args(sys.argv[1:])
    args_parser.parse_args(own_args)
    run_tests(
        UNITTEST_CMD + unittest_args, None, "unit-tests", cwd=TESTS_PATH, env=os.environ | UNITTEST_ENV, sys_exit=True
    )


if __name__ == "__main__":
    main()
