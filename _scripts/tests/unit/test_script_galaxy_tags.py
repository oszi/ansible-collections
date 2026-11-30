# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import shutil
import sys

from unittest import mock

import yaml

from testlib import NAMESPACE_PATH, RC

from .fixtures import TempProjectTestCase, load_script

ROLES = f"{NAMESPACE_PATH}/general/roles"


class TestGalaxyTagsMain(TempProjectTestCase):
    def main(self) -> int:
        with mock.patch.object(sys, "argv", ["galaxy-tags.py"]), self.assertRaises(SystemExit) as cm:
            load_script("galaxy-tags.py").main()
        return cm.exception.code

    def test_main(self):
        self.assertEqual(self.main(), RC.OK)  # No roles.
        self.write(f"{ROLES}/ok/meta/main.yml", "galaxy_info:\n  galaxy_tags: [general, toolbox]\n")
        self.assertEqual(self.main(), RC.OK)

        for name, tags, error in (
            ("collection", ["toolbox"], "the tag: general"),
            ("none", ["general"], "one of the tags"),
            ("two", ["general", "toolbox", "workstation"], "one of the tags"),
            ("empty", None, "galaxy tags, there are none"),
            ("invalid", "[", "a valid meta/main.yml file"),
        ):
            with self.subTest(name=name):
                meta = tags if isinstance(tags, str) else yaml.safe_dump({"galaxy_info": {"galaxy_tags": tags}})
                self.write(f"{ROLES}/{name}/meta/main.yml", meta)
                self.stderr.seek(0)
                self.stderr.truncate()
                self.assertEqual(self.main(), RC.ERROR)
                self.assertIn(f"oszi.general.{name} must have {error}", self.stderr.getvalue())
                shutil.rmtree(self.tmp / ROLES / name)
