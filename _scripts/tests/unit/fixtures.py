# pylint: disable=line-too-long,missing-function-docstring,missing-module-docstring
import importlib.util
import io
import os
import subprocess as sp
import unittest

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from typing import Iterable

import yaml

from testlib import NAMESPACE_PATH, TESTS_PATH


def load_script(name: str) -> ModuleType:
    """A test script, e.g. ansible-vault.py or __main__.py, imported as a module without running its main."""
    module_name = name.removesuffix(".py").replace("-", "_").strip("_")
    spec = importlib.util.spec_from_file_location(module_name, TESTS_PATH / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def captured():
    """Captured stdout bytes, as the runner writes subprocess output to sys.stdout.buffer, and stderr text."""
    stdout_bytes, stderr = io.BytesIO(), io.StringIO()
    stdout = io.TextIOWrapper(stdout_bytes, encoding="utf-8")
    with redirect_stdout(stdout), redirect_stderr(stderr):
        yield stdout_bytes, stderr
    stdout.detach()  # Keep the buffer readable after the wrapper is collected.


def git(cwd: Path | str, *args: str) -> str:
    """Run git in a throwaway repository, isolated from the user's and system git configuration."""
    return sp.check_output(["git", *args], cwd=cwd, text=True)


class TempDirTestCase(unittest.TestCase):
    """A temporary directory as self.tmp; the current directory is restored after each test."""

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


class TempProjectTestCase(TempDirTestCase):
    """A throwaway git project as the current directory, with stderr of hints and warnings in self.stderr."""

    def setUp(self):
        super().setUp()
        self.write("ansible.cfg")
        git(self.tmp, "init", "-q")
        os.chdir(self.tmp)
        self.stderr = io.StringIO()
        self.enterContext(redirect_stderr(self.stderr))

    def release(self, tag: str = "1.0.0") -> None:
        """Commit everything and tag it as a release."""
        git(self.tmp, "add", "-A")
        git(self.tmp, "commit", "-q", "--allow-empty", "-m", tag)
        git(self.tmp, "tag", tag)

    def discard(self, path: str) -> None:
        """Discard the uncommitted changes of a path: restore it if tracked, otherwise remove it."""
        if git(self.tmp, "ls-files", "--", path):
            git(self.tmp, "checkout", "-q", "--", path)
        else:
            (self.tmp / path).unlink()

    def role(self, fqcn: str, dependencies: Iterable[str | dict] = ()) -> None:
        """A role of the namespace with its meta/main.yml dependencies."""
        _, collection, name = fqcn.split(".")
        meta = yaml.safe_dump({"dependencies": list(dependencies)})
        self.write(f"{NAMESPACE_PATH}/{collection}/roles/{name}/meta/main.yml", meta)

    def scenario(self, collection: str, name: str, converge_roles: Iterable[str | dict] = ()) -> None:
        """A molecule scenario of a collection, converging the given roles."""
        config = {
            "provisioner": {"inventory": {"group_vars": {"all": {"molecule_converge_roles": list(converge_roles)}}}}
        }
        self.write(f"{NAMESPACE_PATH}/{collection}/extensions/molecule/{name}/molecule.yml", yaml.safe_dump(config))
