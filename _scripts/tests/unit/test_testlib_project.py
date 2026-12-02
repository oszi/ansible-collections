# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import os
import unittest

from pathlib import Path

from testlib import (
    PYTHON_INTERPRETERS,
    PYTHON_PATHSPECS,
    SHELL_INTERPRETERS,
    SHELL_PATHSPECS,
    ProjectPath,
    RC,
    Selection,
    chdir_project,
    git_ls_files_with_interpreters,
    git_previous_release_with_changes,
    has_shebang,
    match_paths,
    select_changed_paths,
    select_given,
)

from .fixtures import TempDirTestCase, TempProjectTestCase, git


class TestProjectPath(unittest.TestCase):
    def test_collection_and_role(self):
        path = ProjectPath("ansible_collections/oszi/general/roles/shell/tasks/main.yml")
        self.assertEqual(path.collection_dir, ProjectPath("ansible_collections/oszi/general"))
        self.assertEqual(path.collection_fqcn, "oszi.general")
        self.assertEqual(path.collection_role_dir, ProjectPath("ansible_collections/oszi/general/roles/shell"))
        self.assertEqual(path.collection_role_fqcn, "oszi.general.shell")

    def test_not_collection_or_role(self):
        for path in ("ansible_collections/oszi/unknown/roles/x/a", "ansible_collections/oszi", "oszi/general/roles/x"):
            self.assertIsNone(ProjectPath(path).collection_dir, path)
        for path in ("ansible_collections/oszi/general/roles/_x/a", "ansible_collections/oszi/general/roles"):
            self.assertIsNone(ProjectPath(path).collection_role_fqcn, path)

    def test_match_paths(self):
        paths = [Path("a/b.yml"), Path("a/c/d.yml"), Path("a"), Path("x/b.yml")]
        self.assertEqual(match_paths(paths, ["a/b.yml"]), [Path("a/b.yml")])
        self.assertEqual(match_paths(paths, ["a/"]), [Path("a/b.yml"), Path("a/c/d.yml")])
        self.assertEqual(match_paths(paths, ["*/b.yml"]), [Path("a/b.yml"), Path("x/b.yml")])
        self.assertEqual(match_paths(paths, ["a/*.yml"]), [Path("a/b.yml")])  # Within one component only.


class TestRelativeToCwd(TempDirTestCase):
    def test_symlinks(self):
        project = self.tmp / "project"
        self.write("other/utils/plugins/x.py")
        self.write("project/ansible_collections/oszi/general/x")
        (project / "ansible_collections/oszi/utils").symlink_to(self.tmp / "other/utils")
        (self.tmp / "alias").symlink_to(project)
        os.chdir(project)

        # A symlinked project prefix is rebased onto the current directory.
        alias_path = ProjectPath(self.tmp / "alias/ansible_collections/oszi/general/x").relative_to_cwd()
        self.assertEqual(alias_path, ProjectPath("ansible_collections/oszi/general/x"))
        # A symlinked collection inside the project stays lexical.
        utils_path = ProjectPath("ansible_collections/oszi/utils/plugins/x.py").relative_to_cwd()
        self.assertEqual(utils_path, ProjectPath("ansible_collections/oszi/utils/plugins/x.py"))
        self.assertEqual(utils_path.collection_fqcn, "oszi.utils")
        # Outside paths stay absolute.
        self.assertEqual(ProjectPath(self.tmp / "other/x").relative_to_cwd(), self.tmp / "other/x")

    def test_chdir_project_subdirectory(self):
        git(self.tmp, "init", "-q")
        self.write("ansible/ansible.cfg")
        self.write("ansible/roles/x")
        os.chdir(self.tmp / "ansible/roles")
        self.assertEqual(chdir_project(["x", self.tmp / "y"]), [ProjectPath("roles/x"), self.tmp / "y"])
        self.assertEqual(Path.cwd(), self.tmp / "ansible")


class TestHasShebang(TempDirTestCase):
    def test_interpreters(self):
        cases = {
            "#!/usr/bin/env python3": True,
            "#!/usr/bin/env -S python3 -u": True,
            "#! /usr/bin/python": True,
            "#!/usr/bin/python3.12": True,
            "#!/usr/bin/python3.9 -u": True,
            "#!/usr/bin/env -S python3.13 -u": True,
            "#!/usr/bin/python2.7": False,
            "#!/usr/bin/python3.12t": False,
            "#!/usr/bin/python3-config": False,
            "#!/usr/bin/python3.": False,
            "#!/bin/bash": False,
            "# python3": False,
            "": False,
        }
        for index, (line, expected) in enumerate(cases.items()):
            path = self.write(f"script{index}", f"{line}\nprint()\n")
            self.assertEqual(has_shebang(path, ("python", "python3")), expected, line)


class TestGitLsFilesWithInterpreters(TempDirTestCase):
    def test_python(self):
        git(self.tmp, "init", "-q")
        os.chdir(self.tmp)
        python, bash = "#!/usr/bin/env python3\n", "#!/bin/bash\n"
        for path, content in {
            "a.py": "",
            "sub/b.py": "",
            "_scripts/tool": python,
            "_scripts/both.py": python,  # Listed once.
            "_scripts/run": bash,
            "x/bin/tool": "#!/usr/bin/python3.12\n",
            "x/bin/run": bash,
            "x/bin/tool.j2": python,  # Template.
            "gone.py": "",  # Deleted after tracking.
            "ignored.py": "",
            ".gitignore": "ignored.py\n",
        }.items():
            self.write(path, content)
        git(self.tmp, "add", "gone.py")
        (self.tmp / "gone.py").unlink()

        paths = git_ls_files_with_interpreters(PYTHON_PATHSPECS, PYTHON_INTERPRETERS)
        expected = ["_scripts/both.py", "_scripts/tool", "a.py", "sub/b.py", "x/bin/tool"]
        self.assertEqual(paths, [ProjectPath(path) for path in expected])

    def test_shell(self):
        git(self.tmp, "init", "-q")
        os.chdir(self.tmp)
        for path, content in {
            "x.sh": "",
            "x.zsh": "",
            "home/.bashrc": "",
            "home/.profile": "",
            "x/bin/sh": "#!/bin/sh\n",
            "x/bin/env": "#!/usr/bin/env bash\n",
            "x/bin/opts": "#!/bin/bash -e\n",
            "x/bin/py": "#!/usr/bin/env python3\n",
            "x/bin/run.sh.j2": "#!/bin/sh\n",  # Template.
            "ignored.sh": "",
            ".gitignore": "ignored.sh\n",
        }.items():
            self.write(path, content)

        paths = git_ls_files_with_interpreters(SHELL_PATHSPECS, SHELL_INTERPRETERS)
        expected = ["home/.bashrc", "home/.profile", "x/bin/env", "x/bin/opts", "x/bin/sh", "x.sh", "x.zsh"]
        self.assertEqual(paths, [ProjectPath(path) for path in expected])


class TestGitRelease(TempDirTestCase):
    def commit(self, path: str, tag: str = "") -> None:
        self.write(path)
        git(self.tmp, "add", "--", path)
        git(self.tmp, "commit", "-q", "-m", path)
        if tag:
            git(self.tmp, "tag", tag)

    def test_previous_release(self):
        git(self.tmp, "init", "-q")
        os.chdir(self.tmp)
        self.commit("a")
        self.assertIsNone(git_previous_release_with_changes())  # No release tag.

        git(self.tmp, "tag", "1.0.0")
        self.commit("b", tag="v2")  # Not a release tag.
        self.assertEqual(git_previous_release_with_changes(), ("1.0.0", [ProjectPath("b")]))

        git(self.tmp, "tag", "1.1.0")
        # Pristine HEAD release rewinds to the previous release.
        self.assertEqual(git_previous_release_with_changes(), ("1.0.0", [ProjectPath("b")]))

        self.write("a", "changed")
        self.write("c")
        # Uncommitted and untracked changes since the HEAD release.
        self.assertEqual(git_previous_release_with_changes(), ("1.1.0", [ProjectPath("a"), ProjectPath("c")]))


class TestSelectGiven(TempProjectTestCase):
    def test_select_given(self):
        for given in (["oszi.utils", "oszi.general"], [ProjectPath("b"), ProjectPath("a")]):
            with self.subTest(given=given):
                self.assertEqual(select_given(given, False, "item"), Selection(given))  # Order kept.
                with self.assertRaises(SystemExit) as cm:
                    select_given(given, True, "item")
                self.assertEqual(cm.exception.code, RC.USAGE)
        self.assertEqual(select_given([], True, "item"), Selection.all())
        self.assertEqual(select_given([], False, "item"), Selection())  # Nothing given, not everything.


class TestSelectChangedPaths(TempProjectTestCase):
    def test_select_changed_paths(self):
        self.assertEqual(select_changed_paths(["fw/"]), Selection.all())  # No release tag.
        with self.assertRaises(SystemExit):
            select_changed_paths(["fw/"], require_release=True)

        self.release("1.0.0")
        self.release("1.1.0")
        self.assertEqual(select_changed_paths(["fw/"]), Selection())  # Nothing changed, not everything.

        self.write("a")
        self.write("fw/x")
        self.assertEqual(select_changed_paths(["fw/"]), Selection.all())  # Framework changes.
        self.assertEqual(select_changed_paths(["fw/"], ignore_framework=True), Selection([ProjectPath("a")]))
        self.assertEqual(
            select_changed_paths(["fw/"], ignore_framework=True, require_release=True), Selection([ProjectPath("a")])
        )
