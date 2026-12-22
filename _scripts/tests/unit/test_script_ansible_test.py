# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import sys
import unittest

from pathlib import Path
from typing import Tuple
from unittest import mock

from testlib import NAMESPACE_PATH, RC, OutputMode, ProjectPath

from .fixtures import TempProjectTestCase, load_script

GENERAL = ProjectPath(NAMESPACE_PATH, "general")
UTILS = ProjectPath(NAMESPACE_PATH, "utils")


class TestIsPluginTargetPath(unittest.TestCase):
    def test_is_plugin_target_path(self):
        is_plugin_target_path = load_script("ansible-test.py").is_plugin_target_path
        for path in (
            "plugins/filter/x.py",
            "roles/x/library/y.py",
            "roles/x/module_utils/y.py",
            "roles/x/filter_plugins",
            "playbooks/library",
            "playbooks/lookup_plugins/x.py",
        ):
            self.assertTrue(is_plugin_target_path(Path(path)), path)

        for path in (
            "roles/x/tasks/main.yml",
            "roles/library",
            "roles/x/files/library/y.py",
            "playbooks/x.yml",
            "playbooks/x/library/y.py",
            "tests/unit/x.py",
            "README.md",
            ".",
        ):
            self.assertFalse(is_plugin_target_path(Path(path)), path)


class TestSelectionAndMain(TempProjectTestCase):
    def setUp(self):
        super().setUp()
        self.script = load_script("ansible-test.py")
        self.write(f"{GENERAL}/roles/x/tasks/main.yml")
        self.write(f"{UTILS}/plugins/filter/f.py")
        self.write(f"{UTILS}/tests/unit/plugins/filter/test_f.py")
        self.write(f"{UTILS}/tests/unit/roles/z/test_z.py")

    def select_paths(self, *paths: Path | str, select_all: bool = False):
        return self.script.select_paths([ProjectPath(path) for path in paths], select_all)

    def test_select_targets(self):
        both, sanity_only = ({UTILS}, {UTILS}), ({UTILS}, set())
        cases = {
            f"{UTILS}/plugins/filter/f.py": both,
            f"{UTILS}/plugins/filter/deleted.py": both,
            f"{UTILS}/roles/x/library/m.py": both,
            f"{UTILS}/playbooks/filter_plugins/f.py": both,
            f"{UTILS}/tests/unit/plugins/filter/test_f.py": both,
            f"{UTILS}/roles/z/files/bin/script": both,  # A role with unit tests.
            f"{UTILS}/roles/z": both,
            f"{UTILS}/tests": both,  # Parent directories of the unit tests.
            str(UTILS): both,
            f"{UTILS}/tests/sanity/ignore.txt": sanity_only,
            f"{UTILS}/roles/x/tasks/main.yml": sanity_only,  # A role without unit tests.
            f"{UTILS}/roles": sanity_only,
            f"{UTILS}/README.md": sanity_only,
            f"{GENERAL}/plugins/filter/f.py": ({GENERAL}, set()),  # No unit tests.
            "README.md": (set(), set()),
            "ansible_collections/oszi/unknown/plugins/x.py": (set(), set()),
            "ansible_collections/other/utils/plugins/x.py": (set(), set()),
        }
        for path, (sanity_dirs, units_dirs) in cases.items():
            with self.subTest(path=path):
                selected = self.script.select_targets([ProjectPath(path)], self.script.COMMANDS)
                self.assertEqual(selected, {"sanity": sanity_dirs, "units": units_dirs})

    def test_select_targets_shared_unit_test_code(self):
        environments = ProjectPath(NAMESPACE_PATH, "environments")
        self.write(f"{environments}/tests/unit/roles/t/test_t.py")
        for path in (f"{UTILS}/tests/unit/shared/fake_tools.py", f"{UTILS}/tests/unit/shared"):
            with self.subTest(path=path):
                selected = self.script.select_targets([ProjectPath(path)], self.script.COMMANDS)
                self.assertEqual(selected, {"sanity": {UTILS}, "units": {environments, UTILS}})  # Not GENERAL.
        selected = self.script.select_targets([ProjectPath(f"{UTILS}/tests/unit")], self.script.COMMANDS)
        self.assertEqual(selected, {"sanity": {UTILS}, "units": {UTILS}})  # Parents select their own units only.

    def test_select_targets_commands(self):
        paths = [ProjectPath(f"{UTILS}/plugins/filter/f.py"), ProjectPath(f"{GENERAL}/README.md")]
        self.assertEqual(self.script.select_targets(paths, ("units",)), {"units": {UTILS}})
        self.assertEqual(self.script.select_targets(paths, ("sanity",)), {"sanity": {GENERAL, UTILS}})

    def test_select_given_paths(self):
        self.assertEqual(self.select_paths(str(GENERAL), f"{UTILS}/x"), [GENERAL, UTILS / "x"])
        self.assertEqual(self.select_paths(select_all=True), [GENERAL, UTILS])
        for path in ("README.md", "ansible_collections/oszi/unknown/x"):
            with self.subTest(path=path), self.assertRaises(SystemExit) as cm:
                self.select_paths(GENERAL, path)
            self.assertEqual(cm.exception.code, RC.USAGE)

    def test_select_changed_paths(self):
        self.assertEqual(self.select_paths(), [GENERAL, UTILS])  # No release tag.

        self.release()
        self.write(f"{GENERAL}/roles/x/tasks/main.yml", "changed")
        self.write("README.md")
        self.assertEqual(self.select_paths(), [GENERAL / "roles/x/tasks/main.yml"])

        for path in ("requirements.txt", "_scripts/tests/ansible-test.py"):
            with self.subTest(path=path):
                self.write(path, "changed")
                try:
                    self.assertEqual(self.select_paths(), [GENERAL, UTILS])  # Framework changes.
                finally:
                    self.discard(path)

    def test_select_nothing_changed(self):
        self.release()
        self.write("README.md")
        self.assertEqual(self.select_paths(), [])  # Only paths outside the collections changed.

    def main(
        self, *argv: str, prepare_rc: int = RC.OK, ansible_test_rc: int = RC.OK
    ) -> Tuple[int, mock.Mock, mock.Mock]:
        """The exit code of main and the stubs of the container preparation and ansible-test runs."""
        with (
            mock.patch.object(sys, "argv", ["ansible-test.py", *argv]),
            mock.patch.object(self.script, "require_commands"),
            mock.patch.object(self.script, "run_test_cmd", return_value=prepare_rc) as prepare,
            mock.patch.object(self.script, "run_tests_parallel", return_value=ansible_test_rc) as ansible_test,
            self.assertRaises(SystemExit) as cm,
        ):
            self.script.main()
        return cm.exception.code, prepare, ansible_test

    def test_main_default_suites(self):
        rc, prepare, ansible_test = self.main(str(GENERAL), str(UTILS))
        self.assertEqual(rc, RC.OK)
        prepare.assert_called_once_with(
            ["ansible-test", "shell", "--docker=default", "--color=no", "--", "true"],
            [],
            "ansible-test prepare containers",
            cwd=GENERAL,
            output=OutputMode.ON_FAILURE_QUIET,
        )
        ansible_test.assert_called_once_with(
            ["ansible-test"],
            [
                {
                    "args": ["sanity", "--docker=default", "--color=no"],
                    "cwd": GENERAL,
                    "subject": "ansible-test sanity: oszi.general",
                },
                {
                    "args": ["sanity", "--docker=default", "--color=no"],
                    "cwd": UTILS,
                    "subject": "ansible-test sanity: oszi.utils",
                },
                {
                    "args": ["units", "--docker=default", "--color=no"],
                    "cwd": UTILS,
                    "subject": "ansible-test units: oszi.utils",
                },
            ],
        )

    def test_main(self):
        rc, prepare, ansible_test = self.main("--units", str(UTILS))
        self.assertEqual(rc, RC.OK)
        self.assertEqual(prepare.call_args.kwargs["cwd"], UTILS)
        jobs = [(job["args"], job["cwd"]) for job in ansible_test.call_args.args[1]]
        self.assertEqual(jobs, [(["units", "--docker=default", "--color=no"], UTILS)])

        rc, prepare, ansible_test = self.main(str(GENERAL), prepare_rc=3)
        self.assertEqual(rc, 3)
        ansible_test.assert_not_called()  # Stops after a failed preparation.

        rc, prepare, ansible_test = self.main("--units", str(GENERAL))
        self.assertEqual(rc, RC.OK)
        prepare.assert_not_called()  # Nothing to test.
        ansible_test.assert_not_called()

    def test_main_failure(self):
        rc, prepare, ansible_test = self.main(str(UTILS), ansible_test_rc=3)
        self.assertEqual(rc, 3)
        prepare.assert_called_once()
        ansible_test.assert_called_once()
