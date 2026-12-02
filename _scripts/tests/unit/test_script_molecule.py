# pylint: disable=line-too-long,missing-class-docstring,missing-function-docstring,missing-module-docstring
import io
import sys
import unittest

from contextlib import redirect_stderr, redirect_stdout
from typing import Tuple
from unittest import mock

from testlib import NAMESPACE_PATH, RC, OutputMode, ProjectPath

from .fixtures import TempDirTestCase, TempProjectTestCase, load_script

GENERAL = f"{NAMESPACE_PATH}/general"
UTILS = f"{NAMESPACE_PATH}/utils"
SCENARIOS = "extensions/molecule"

GENERAL_ROLES = {"oszi.general.base", "oszi.general.app", "oszi.general.tool", "oszi.general.lone"}
ALL_ROLES = GENERAL_ROLES | {"oszi.utils.util", "oszi.environments.env"}


class TestGetSubcommandArg(unittest.TestCase):
    def test_get_subcommand_arg(self):
        get_subcommand_arg = load_script("molecule.py").get_subcommand_arg
        self.assertEqual(get_subcommand_arg(["test"]), "test")
        self.assertEqual(get_subcommand_arg(["--debug", "-c", "base.yml", "converge", "-s", "x"]), "converge")
        self.assertEqual(get_subcommand_arg(["--base-config", "test", "--env-file", "x", "reset"]), "reset")
        self.assertEqual(get_subcommand_arg(["-e", "env.yml"]), "")
        self.assertEqual(get_subcommand_arg([]), "")


class TestDetectWorkers(TempDirTestCase):
    def test_detect_workers(self):
        script = load_script("molecule.py")
        inotify_path = self.tmp / "max_user_instances"
        for transient_store, max_user_instances, workers in (
            ("true", "1024", 6),
            ("true", "300", 2),
            ("true", "100", 1),
            ("true", None, 1),  # Defaults to 128.
            ("false", "1024", 2),
            ("false", "100", 1),
            (None, "1024", 2),  # Podman is missing.
        ):
            with self.subTest(transient_store=transient_store, max_user_instances=max_user_instances):
                if max_user_instances is None:
                    inotify_path.unlink(missing_ok=True)
                else:
                    inotify_path.write_text(f"{max_user_instances}\n", encoding="utf-8")
                podman_info = [transient_store] if transient_store else []
                with (
                    mock.patch.object(script, "run_shell_get_lines", return_value=podman_info),
                    mock.patch.object(script, "INOTIFY_MAX_USER_INSTANCES_PATH", inotify_path),
                    redirect_stderr(io.StringIO()),
                ):
                    self.assertEqual(script.detect_workers(), workers)


class TestSelection(TempProjectTestCase):
    def setUp(self):
        super().setUp()
        # Loaded per test, as the script caches the roles and scenarios of the project.
        self.script = load_script("molecule.py")

        self.role("oszi.general.base")
        self.role("oszi.general.app", ["oszi.general.base"])
        self.role("oszi.general.tool", [{"role": "oszi.general.app"}])
        self.role("oszi.general.lone")
        self.role("oszi.utils.util", [{"name": "oszi.general.lone"}])
        self.role("oszi.environments.env", ["oszi.general.base"])
        self.write(f"{GENERAL}/roles/_private/tasks/main.yml")
        self.write(f"{GENERAL}/playbooks/app.yml")
        self.write(f"{GENERAL}/playbooks/other.yml")
        self.write(f"{GENERAL}/{SCENARIOS}/config.yml")
        self.scenario("general", "base")
        self.scenario("general", "base-variant")
        self.scenario("general", "baseline")  # Not a scenario of base.
        self.scenario("general", "app")
        self.scenario("utils", "util", ["oszi.general.tool", {"name": "oszi.utils.util"}])
        self.scenario("utils", "lone")  # Not a scenario of oszi.general.lone.
        self.scenario("environments", "env")

    def scenario_dirs(self, *names: str):
        return [ProjectPath(f"{NAMESPACE_PATH}/{name.replace('/', f'/{SCENARIOS}/')}") for name in names]

    def select_roles(self, *fqcns: str, select_all: bool = False, ignore_framework: bool = False):
        return self.script.select_roles(list(fqcns), select_all, ignore_framework)

    def main(self, *argv: str, build_rc: int = RC.OK, molecule_rc: int = RC.OK) -> Tuple[int, mock.Mock, mock.Mock]:
        """The exit code of main and the stubs of the build playbook and molecule runs; detected workers are 3."""
        with (
            mock.patch.object(sys, "argv", ["molecule.py", *argv]),
            mock.patch.object(self.script, "require_commands"),
            mock.patch.object(self.script, "detect_workers", return_value=3),
            mock.patch.object(self.script, "run_test_cmd", return_value=build_rc) as build,
            mock.patch.object(self.script, "run_tests_parallel", return_value=molecule_rc) as molecule,
            self.assertRaises(SystemExit) as cm,
        ):
            self.script.main()
        return cm.exception.code, build, molecule

    def test_scenario_converged_roles(self):
        converged_roles = self.script._scenario_converged_roles  # pylint: disable=protected-access
        path = ProjectPath(f"{UTILS}/{SCENARIOS}/util/molecule.yml")
        self.assertEqual(converged_roles(path), {"oszi.general.tool", "oszi.utils.util"})

        groups = "provisioner:\n  inventory:\n    group_vars:\n"
        self.write("empty.yml", groups)
        self.write("groups.yml", groups + "      a:\n        molecule_converge_roles: [x]\n      b:\n      c: {}\n")
        self.assertEqual(converged_roles(self.tmp / "empty.yml"), frozenset())
        self.assertEqual(converged_roles(self.tmp / "groups.yml"), {"x"})

        for name, content in {
            "list": "- x\n",
            "provisioner": "provisioner: [x]\n",
            "group_vars": groups + "      - x\n",
            "group": groups + "      all: [x]\n",
            "roles": groups + "      all:\n        molecule_converge_roles: x\n",
            "entry": groups + "      all:\n        molecule_converge_roles: [{role: x}]\n",
            "invalid": "provisioner: [\n",
        }.items():
            with self.subTest(name=name):
                self.assertEqual(converged_roles(self.write(f"{name}.yml", content)), frozenset())
                self.assertIn(f"Ignoring molecule_converge_roles of {self.tmp / name}.yml", self.stderr.getvalue())
        self.assertEqual(converged_roles(self.tmp / "missing.yml"), frozenset())

    def test_role_scenarios(self):
        role_scenarios = self.script._role_scenarios  # pylint: disable=protected-access
        for fqcn, scenarios in {
            "oszi.general.base": ["general/base", "general/base-variant"],
            "oszi.general.tool": ["utils/util"],  # Converged by another collection's scenario.
            "oszi.utils.util": ["utils/util"],
            "oszi.general.lone": [],
        }.items():
            with self.subTest(fqcn=fqcn):
                role_meta = self.script.ProjectRoleMeta.from_fqcn(fqcn)
                self.assertEqual(role_scenarios(role_meta), self.scenario_dirs(*scenarios))

    def test_dependent_roles(self):
        dependent_roles = self.script._dependent_roles  # pylint: disable=protected-access
        # Transitive, through name and role keys; environments never depend.
        self.assertEqual(
            dependent_roles({"oszi.general.base"}), {"oszi.general.base", "oszi.general.app", "oszi.general.tool"}
        )
        self.assertEqual(dependent_roles({"oszi.general.lone"}), {"oszi.general.lone", "oszi.utils.util"})
        self.assertEqual(dependent_roles({"oszi.environments.env"}), {"oszi.environments.env"})
        self.assertEqual(dependent_roles(set()), set())

    def test_affected_roles(self):
        affected_roles = self.script._affected_roles  # pylint: disable=protected-access
        app_and_tool = {"oszi.general.app", "oszi.general.tool"}
        for path, roles in {
            f"{GENERAL}/roles/base/tasks/main.yml": {"oszi.general.base", *app_and_tool},
            f"{GENERAL}/roles/tool/deleted.yml": {"oszi.general.tool"},
            f"{GENERAL}/roles/tool": {"oszi.general.tool"},
            f"{GENERAL}/{SCENARIOS}/app/molecule.yml": app_and_tool,
            f"{GENERAL}/{SCENARIOS}/app-variant/converge.yml": app_and_tool,
            f"{GENERAL}/playbooks/app.yml": app_and_tool,
            f"{GENERAL}/playbooks/other.yml": set(),
            f"{GENERAL}/playbooks/deleted.yml": set(),
            f"{GENERAL}/{SCENARIOS}/config.yml": set(),
            f"{GENERAL}/{SCENARIOS}/app": set(),
            f"{GENERAL}/roles/_private/tasks/main.yml": set(),
            f"{GENERAL}/README.md": set(),
            f"{GENERAL}/roles": set(),
            "ansible_collections/oszi/environments/roles/env/tasks/main.yml": {"oszi.environments.env"},
            "ansible_collections/other/general/roles/base/tasks/main.yml": set(),
            "README.md": set(),
        }.items():
            with self.subTest(path=path):
                self.assertEqual(affected_roles([ProjectPath(path)]), roles)

    def test_given_roles(self):
        given_roles = self.script._given_roles  # pylint: disable=protected-access
        self.assertEqual(given_roles(["oszi.utils"]), {"oszi.utils.util"})
        self.assertEqual(given_roles(["oszi.general.lone", "oszi.utils"]), {"oszi.general.lone", "oszi.utils.util"})
        self.assertEqual(given_roles(["oszi.general"]), GENERAL_ROLES)  # Without the private role.
        self.assertEqual(given_roles([]), set())
        for fqcn in ("oszi.general.missing", "oszi.general.base.x", "oszi.missing", "oszi", "oszi.general.app-x"):
            with self.subTest(fqcn=fqcn), self.assertRaises(SystemExit) as cm:
                given_roles([fqcn])
            self.assertEqual(cm.exception.code, RC.USAGE)

    def test_select_given_roles(self):
        self.assertEqual(self.select_roles("oszi.general.base"), {"oszi.general.base"})  # No dependents.
        self.assertEqual(self.select_roles(select_all=True), ALL_ROLES)
        with self.assertRaises(SystemExit) as cm:
            self.select_roles("oszi.general.base", select_all=True)
        self.assertEqual(cm.exception.code, RC.USAGE)

    def test_select_changed_roles(self):
        with self.assertRaises(SystemExit):
            self.select_roles()  # No release tag.

        self.release()
        self.release("1.1.0")
        self.assertEqual(self.select_roles(), set())  # Nothing changed since the previous release.
        self.write(f"{UTILS}/roles/util/tasks/main.yml", "changed")
        self.assertEqual(self.select_roles(), {"oszi.utils.util"})

        for path in (
            "_scripts/tests/molecule.py",
            "requirements.yml",
            f"{UTILS}/playbooks/molecule/build.yml",
            f"{GENERAL}/plugins/filter/f.py",
            f"{GENERAL}/{SCENARIOS}/config.yml",
        ):
            with self.subTest(path=path):
                self.write(path, "changed")
                try:
                    self.assertEqual(self.select_roles(), ALL_ROLES)  # Framework changes.
                    self.assertEqual(self.select_roles(ignore_framework=True), {"oszi.utils.util"})
                finally:
                    self.discard(path)

    def test_select_scenarios(self):
        roles = {"oszi.general.base", "oszi.general.lone", "oszi.general.tool", "oszi.utils.util"}
        self.assertEqual(
            self.script.select_scenarios(roles),
            self.scenario_dirs("general/base", "general/base-variant", "utils/util"),
        )
        self.assertIn("Roles without molecule scenarios: oszi.general.lone", self.stderr.getvalue())
        self.assertEqual(self.script.select_scenarios(set()), [])

    def test_main_list(self):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            rc, build, molecule = self.main("--list", "oszi.general.base")
        self.assertEqual(rc, RC.OK)
        self.assertEqual(stdout.getvalue(), "oszi.general: base\noszi.general: base-variant\n")
        build.assert_not_called()
        molecule.assert_not_called()

    def test_main_nothing_to_test(self):
        self.release()
        self.release("1.1.0")
        rc, build, molecule = self.main()
        self.assertEqual(rc, RC.OK)
        build.assert_not_called()
        molecule.assert_not_called()
        self.assertIn("molecule: nothing to test!", self.stderr.getvalue())

    def test_main_build(self):
        rc, build, molecule = self.main("oszi.general.base", build_rc=RC.ERROR)
        self.assertEqual(rc, RC.ERROR)
        build.assert_called_once_with(
            ["ansible-playbook", "-i", "localhost,"],
            ["oszi.utils.molecule.build"],
            "oszi.utils.molecule.build",
            env=mock.ANY,
            output=OutputMode.LIVE_QUIET,
        )
        expected_env = {
            "ANSIBLE_ASK_PASS": "False",
            "ANSIBLE_ASK_VAULT_PASS": "False",
            "ANSIBLE_BECOME_ASK_PASS": "False",
            "ANSIBLE_BECOME": "False",
            "ANSIBLE_DEPRECATION_WARNINGS": "False",
            "ANSIBLE_PIPELINING": "True",
            "ANSIBLE_PYTHON_INTERPRETER": "auto_silent",
            "ANSIBLE_VERBOSITY": "0",
        }
        env = build.call_args.kwargs["env"]
        self.assertEqual({key: env.get(key) for key in expected_env}, expected_env)
        molecule.assert_not_called()  # Stops after a failed build.

        for molecule_args, built in ((["converge"], True), (["-e", "env.yml", "test"], True), (["destroy"], False)):
            with self.subTest(molecule_args=molecule_args):
                rc, build, molecule = self.main("oszi.general.base", "--", *molecule_args)
                self.assertEqual(rc, RC.OK)
                self.assertEqual(build.called, built)
                molecule.assert_called_once()

    def test_main_molecule_failure(self):
        # Scenario runs; only reset with --all runs molecule --all per collection.
        for argv, first_arg in (
            (("oszi.general.base",), "-s"),
            (("--all", "--", "test"), "-s"),
            (("--all", "--", "reset"), "--all"),
        ):
            with self.subTest(argv=argv):
                rc, _, molecule = self.main(*argv, molecule_rc=3)
                self.assertEqual(rc, 3)
                molecule.assert_called_once()
                self.assertEqual(molecule.call_args.args[1][0]["args"][0], first_arg)

    def test_main_workers(self):
        targets = [{"args": ["-s", name], "cwd": ProjectPath(GENERAL)} for name in ("base", "base-variant")]
        for workers, max_workers in (("1", 1), ("4", 4), ("0", 3)):
            with self.subTest(workers=workers):
                _, _, molecule = self.main("--workers", workers, "oszi.general.base")
                self.assertEqual(molecule.call_args.args, (["molecule", "test"], targets))
                self.assertEqual(molecule.call_args.kwargs["max_workers"], max_workers)
                self.assertEqual(molecule.call_args.kwargs["output"], OutputMode.ON_FAILURE_PRINT_STATUS)

    def test_main_output(self):
        # Live with one worker or one scenario, otherwise buffered; test is checked in test_main_workers.
        for argv, output in (
            (("--workers", "1", "oszi.general.base", "--", "converge"), OutputMode.LIVE_PRINT_STATUS),
            (("--workers", "4", "oszi.general.app", "--", "converge"), OutputMode.LIVE_PRINT_STATUS),
            (("--workers", "4", "oszi.general.base", "--", "converge"), OutputMode.BUFFERED_PRINT_STATUS),
        ):
            with self.subTest(argv=argv):
                _, _, molecule = self.main(*argv)
                self.assertEqual(molecule.call_args.kwargs["output"], output)

    def test_main_molecule_parallel(self):
        for option in ("--workers=2", "--parallel"):
            with self.subTest(option=option):
                rc, build, molecule = self.main("oszi.general.base", "--", "test", option)
                self.assertEqual(rc, RC.USAGE)
                build.assert_not_called()
                molecule.assert_not_called()
