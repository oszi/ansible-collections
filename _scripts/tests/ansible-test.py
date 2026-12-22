#!/usr/bin/env python3
# pylint: disable=invalid-name,line-too-long,missing-function-docstring,missing-module-docstring
from argparse import ArgumentParser
from pathlib import Path
from typing import Dict, List, Set, Tuple

from testlib import (
    NAMESPACE_PATH,
    Color,
    OutputMode,
    ProjectPath,
    RC,
    chdir_project,
    error_code,
    nothing_to_test,
    require_commands,
    run_test_cmd,
    run_tests_parallel,
    select_changed_paths,
    select_given,
)

UNIT_TESTS_PATH = Path("tests") / "unit"

# Test code imported by the unit tests of other collections, e.g. the fake tools of the role script tests.
SHARED_UNIT_TESTS_PATH = UNIT_TESTS_PATH / "shared"

# Module directories embedded in roles and next to playbooks, besides *_plugins.
EMBEDDED_PLUGIN_DIRS = ("library", "module_utils")

ANSIBLE_TEST_CMD = ["ansible-test"]
ANSIBLE_TEST_ARGS = [
    "--docker=default",
    f"--color={'yes' if Color.COLORS_ENABLED else 'no'}",
]

COMMANDS = ("sanity", "units")

# Changes to the tooling, e.g. the ansible-core version, affect every collection.
FRAMEWORK_PATTERNS = (
    "_scripts/tests/ansible-test.py",
    "requirements.txt",
)

args_parser = ArgumentParser(
    usage="ansible-test.py [--help] [--all] [--sanity] [--units] [PATHS ...]",
    description="Run whole-collection ansible-test suites for changes since the previous release, "
    "for the given paths, or for everything.",
    epilog="Any collection path selects sanity; plugin/module sources, roles with unit tests, unit tests or their "
    "parent directories also select units; shared unit test code selects the units of every collection.",
)

args_parser.add_argument("--all", help="test everything", action="store_true")

args_parser.add_argument(
    "--sanity", help="run only ansible-test sanity, unless --units is also given", action="store_true"
)
args_parser.add_argument(
    "--units", help="run only ansible-test units, unless --sanity is also given", action="store_true"
)
args_parser.add_argument("paths", help="[PATHS ...]", nargs="*")


def is_plugin_target_path(target: Path) -> bool:
    """Collection plugin/module sources, including embedded role and playbook sources."""
    parts = target.parts
    if parts[:1] == ("plugins",):
        return True
    for depth, parent in ((3, "roles"), (2, "playbooks")):
        if len(parts) >= depth and parts[0] == parent:
            name = parts[depth - 1]
            if name in EMBEDDED_PLUGIN_DIRS or name.endswith("_plugins"):
                return True
    return False


def is_unit_tested_role_path(collection: ProjectPath, target: Path) -> bool:
    """Paths of roles with unit tests under tests/unit/roles/{role}, e.g. the scripts of toolbox."""
    parts = target.parts
    return len(parts) >= 2 and parts[0] == "roles" and (collection / UNIT_TESTS_PATH / "roles" / parts[1]).is_dir()


def selects_units(collection: ProjectPath, target: Path) -> bool:
    """Plugin/module sources, roles with unit tests, and the unit tests or their parent directories."""
    return (collection / UNIT_TESTS_PATH).is_dir() and (
        is_plugin_target_path(target)
        or is_unit_tested_role_path(collection, target)
        or target.is_relative_to(UNIT_TESTS_PATH)
        or UNIT_TESTS_PATH.is_relative_to(target)
    )


def unit_tested_collections() -> List[ProjectPath]:
    return [collection for collection in ProjectPath.all_collections() if (collection / UNIT_TESTS_PATH).is_dir()]


def select_targets(paths: List[ProjectPath], commands: Tuple[str, ...]) -> Dict[str, Set[ProjectPath]]:
    """Whole collections per suite; see selects_units for the unit test suite, shared test code selects all units."""
    selected: Dict[str, Set[ProjectPath]] = {command: set() for command in commands}
    for path in paths:
        if (collection := path.collection_dir) is None:
            continue
        target = path.relative_to(collection)

        if "sanity" in selected:
            selected["sanity"].add(collection)

        if "units" in selected:
            if target.is_relative_to(SHARED_UNIT_TESTS_PATH):
                selected["units"].update(unit_tested_collections())
            elif selects_units(collection, target):
                selected["units"].add(collection)

    return selected


def select_paths(app_args_paths: List[ProjectPath], app_args_all: bool) -> List[ProjectPath]:
    """Collection paths of the selection; every collection for everything."""
    selection = select_given(app_args_paths, app_args_all)
    if selection.items:
        for path in selection.items:
            if not path.collection_dir:
                error_code(f"{path} is not in a collection of {NAMESPACE_PATH}!", RC.USAGE, sys_exit=True)
        return selection.items

    if not selection.everything:
        selection = select_changed_paths(FRAMEWORK_PATTERNS)
    if selection.everything:
        return ProjectPath.all_collections()  # Empty in parent repositories.
    return [path for path in selection.items if path.collection_dir]


def prepare_containers(cwd: ProjectPath | str) -> int:
    # Parallel jobs race on a cold image store and on creating ~/.ansible/test/id_rsa, which --prime-containers
    # does not create; one serial container start pulls the image and creates the key pair.
    prepare_cmd = ANSIBLE_TEST_CMD + ["shell"]
    return run_test_cmd(
        prepare_cmd + ANSIBLE_TEST_ARGS + ["--", "true"],
        [],
        "ansible-test prepare containers",
        cwd=cwd,
        output=OutputMode.ON_FAILURE_QUIET,
    )


def main() -> None:
    app_args = args_parser.parse_args()
    app_args.paths = chdir_project(app_args.paths)
    commands = tuple(command for command in COMMANDS if getattr(app_args, command)) or COMMANDS
    selected = select_targets(select_paths(app_args.paths, app_args.all), commands)
    jobs = [
        {
            "args": [command, *ANSIBLE_TEST_ARGS],
            "cwd": collection_dir,
            "subject": f"{ANSIBLE_TEST_CMD[0]} {command}: {collection_dir.collection_fqcn}",
        }
        for command, collections in selected.items()
        for collection_dir in sorted(collections)
    ]

    if not jobs:
        nothing_to_test(ANSIBLE_TEST_CMD[0], sys_exit=True)

    require_commands(ANSIBLE_TEST_CMD[0])
    if (rc := prepare_containers(jobs[0]["cwd"])) != RC.OK:
        RC.status(rc, sys_exit=True)

    rc = run_tests_parallel(ANSIBLE_TEST_CMD, jobs)
    RC.status(rc, sys_exit=True)


if __name__ == "__main__":
    main()
