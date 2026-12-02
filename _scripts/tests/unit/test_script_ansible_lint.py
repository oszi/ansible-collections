# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import importlib.util
import os
import sys
import unittest

from argparse import Namespace
from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest import mock

from testlib import ANSIBLE_NO_PROMPT_ENV, NAMESPACE_PATH, RC, ProjectPath, Selection, match_paths

from .fixtures import TempProjectTestCase, load_script

GENERAL = f"{NAMESPACE_PATH}/general"
OTHER = "ansible_collections/other/general"

EXCLUDE_OTHER_COLLECTIONS = 'exclude_paths:\n  - "/ansible_collections/*/"\n  - "!/ansible_collections/oszi/"\n'


class TestFrameworkPatterns(TempProjectTestCase):
    def test_framework_patterns(self):
        script = load_script("ansible-lint.py")
        options = Namespace(
            config_file=f"{self.tmp}/.config/ansible-lint.yml",
            ignore_file=None,
            rulesdirs=[
                self.tmp / "rules[1]",
                self.tmp / "rules/../more",
                "/nonexistent/site-packages/ansiblelint/rules",
            ],
        )
        patterns = script._framework_patterns(options)  # pylint: disable=protected-access
        self.assertEqual(patterns, [*script.FRAMEWORK_PATTERNS, ".config/ansible-lint.yml", "rules[[]1]/", "more/"])

        paths = [ProjectPath(path) for path in ("rules[1]/x.py", "rules1/x.py", "ansible.cfg", "x/ansible.cfg")]
        self.assertEqual(match_paths(paths, patterns), paths[:1] + paths[2:3])


@unittest.skipUnless(importlib.util.find_spec("ansiblelint"), "ansible-lint is not installed")
class TestSelection(TempProjectTestCase):
    @classmethod
    def setUpClass(cls):
        # Ansible creates its local temporary directory on import, like the script's main configures it.
        tempdir = TemporaryDirectory()  # pylint: disable=consider-using-with
        cls.addClassCleanup(tempdir.cleanup)
        patcher = mock.patch.dict(os.environ, {**ANSIBLE_NO_PROMPT_ENV, "ANSIBLE_LOCAL_TEMP": tempdir.name})
        patcher.start()
        cls.addClassCleanup(patcher.stop)

    def setUp(self):
        super().setUp()
        self.script = load_script("ansible-lint.py")
        self.write(".ansible-lint", EXCLUDE_OTHER_COLLECTIONS)
        self.write(f"{GENERAL}/roles/x/tasks/main.yml", "- ansible.builtin.debug: {}\n")
        self.write(f"{GENERAL}/roles/x/tasks/other.yml", "- ansible.builtin.debug: {}\n")
        self.write(f"{GENERAL}/playbooks/p.yml", "- hosts: all\n  tasks: []\n")
        self.write(f"{OTHER}/roles/y/tasks/main.yml", "- ansible.builtin.debug: {}\n")
        # Parse once per fixture: ansible-lint mutates its cached configuration during parsing.
        self.lint_options = self.script._lint_options([])  # pylint: disable=protected-access

    def select_paths(self, *paths: str, select_all: bool = False):
        with mock.patch.object(self.script, "_lint_options", return_value=deepcopy(self.lint_options)):
            return self.script.select_paths([ProjectPath(path) for path in paths], select_all, [])

    def test_changed_lint_paths(self):
        changed_lint_paths = self.script._changed_lint_paths  # pylint: disable=protected-access
        options = deepcopy(self.lint_options)
        role_x = ProjectPath(f"{GENERAL}/roles/x")
        for path, expected in {
            f"{GENERAL}/roles/x/tasks/main.yml": [role_x],
            f"{GENERAL}/roles/x/tasks/deleted.yml": [role_x],  # References may break.
            f"{GENERAL}/roles/deleted/tasks/main.yml": [],
            f"{GENERAL}/playbooks/p.yml": [ProjectPath(f"{GENERAL}/playbooks/p.yml")],
            f"{GENERAL}/playbooks/deleted.yml": [],
            f"{OTHER}/roles/y/tasks/main.yml": [],  # Excluded by the configuration.
        }.items():
            with self.subTest(path=path):
                self.assertEqual(changed_lint_paths([ProjectPath(path)], options), expected)

        paths = [ProjectPath(f"{GENERAL}/roles/x/tasks/{name}.yml") for name in ("main", "other")]
        self.assertEqual(changed_lint_paths(paths, options), [role_x])  # Unique.

    def test_select_given_paths(self):
        self.assertEqual(
            self.select_paths(f"{OTHER}/roles/y"), Selection([ProjectPath(f"{OTHER}/roles/y")])
        )  # Bypass exclusions.
        self.assertEqual(self.select_paths(select_all=True), Selection.all())
        with self.assertRaises(SystemExit):
            self.select_paths(GENERAL, select_all=True)

    def test_select_no_release(self):
        self.assertEqual(self.select_paths(), Selection.all())

    def test_select_nothing_to_lint(self):
        self.release()
        self.write(f"{OTHER}/roles/y/tasks/main.yml", "- ansible.builtin.debug: {msg: x}\n")
        (self.tmp / GENERAL / "playbooks/p.yml").unlink()
        self.assertEqual(self.select_paths(), Selection())  # Excluded and deleted paths only, not everything.

    def test_select_changed_paths(self):
        self.release()
        self.write(f"{GENERAL}/roles/x/tasks/main.yml", "- ansible.builtin.debug: {msg: x}\n")
        self.write(f"{OTHER}/roles/y/tasks/main.yml", "- ansible.builtin.debug: {msg: x}\n")
        self.assertEqual(self.select_paths(), Selection([ProjectPath(f"{GENERAL}/roles/x")]))

        for path in ("ansible.cfg", ".ansible-lint", "requirements.yml", "_scripts/tests/ansible-lint.py"):
            with self.subTest(path=path):
                content = (self.tmp / path).read_text(encoding="utf-8") if (self.tmp / path).exists() else ""
                self.write(path, content + "\n")  # Keeps the configuration valid.
                try:
                    self.assertEqual(self.select_paths(), Selection.all())  # Framework changes.
                finally:
                    self.discard(path)
                self.assertEqual(self.select_paths(), Selection([ProjectPath(f"{GENERAL}/roles/x")]))


class TestMain(TempProjectTestCase):
    def test_main(self):
        script = load_script("ansible-lint.py")
        path = self.write("given playbook.yml", "- hosts: all\n  tasks: []\n")
        for rc in (RC.OK, 3):
            with self.subTest(rc=rc):
                with (
                    mock.patch.object(sys, "argv", ["ansible-lint.py", str(path), "--", "--offline", "-x", "name"]),
                    mock.patch.dict(os.environ),
                    mock.patch("testlib.runner.require_commands"),
                    mock.patch("testlib.runner.run_test_cmd", return_value=rc) as run,
                    self.assertRaises(SystemExit) as cm,
                ):
                    script.main()
                self.assertEqual(cm.exception.code, rc)
                run.assert_called_once_with(
                    ["ansible-lint", "--offline", "-x", "name", "--"],
                    [ProjectPath("given playbook.yml")],
                    "ansible-lint",
                )

    def test_main_all(self):
        script = load_script("ansible-lint.py")
        with (
            mock.patch.object(sys, "argv", ["ansible-lint.py", "--all", "--", "--offline"]),
            mock.patch.dict(os.environ),
            mock.patch("testlib.runner.require_commands"),
            mock.patch("testlib.runner.run_test_cmd", return_value=RC.OK) as run,
            self.assertRaises(SystemExit) as cm,
        ):
            script.main()
        self.assertEqual(cm.exception.code, RC.OK)
        run.assert_called_once_with(["ansible-lint", "--offline", "--"], [], "ansible-lint")  # Discovers everything.
