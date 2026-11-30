# pylint: disable=line-too-long,missing-function-docstring,missing-module-docstring
import importlib.util
import os
import subprocess as sp

from pathlib import Path
from types import ModuleType

TESTS_DIR = Path(__file__).resolve().parent.parent

# Throwaway repositories must never resolve to the caller's repository, e.g. when run from a git hook.
for key in [key for key in os.environ if key.startswith("GIT_")]:
    del os.environ[key]

# Apply to every Git subprocess, including those spawned by testlib and shell scripts.
# core.excludesFile also disables Git's default XDG ignore file.
os.environ.update(
    {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.excludesFile",
        "GIT_CONFIG_VALUE_0": os.devnull,
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
)


def load_script(name: str) -> ModuleType:
    """A test script, e.g. ansible-vault.py, imported as a module without running its main."""
    spec = importlib.util.spec_from_file_location(name.replace("-", "_").removesuffix(".py"), TESTS_DIR / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(cwd: Path | str, *args: str) -> str:
    """Run git in a throwaway repository, isolated from the user's and system git configuration."""
    return sp.check_output(["git", *args], cwd=cwd, text=True)
