# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import os
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory

from testlib import ProjectPath, chdir_project, git_previous_release_with_changes, has_shebang, match_paths

from . import git


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        tempdir = TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(tempdir.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.tmp = Path(tempdir.name).resolve()

    def write(self, path: str, content: str = "") -> Path:
        path = self.tmp / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path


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
