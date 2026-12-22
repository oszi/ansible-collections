# pylint: disable=line-too-long,missing-function-docstring,missing-module-docstring,no-name-in-module
from pathlib import Path
from typing import Callable

import pytest

from ansible_collections.oszi.utils.tests.unit.shared.fake_tools import ScriptRunner, python_script_runner

BIN_PATH = Path(__file__).resolve().parents[4] / "roles" / "toolbox" / "files" / "bin"

# System commands the toolbox scripts need; the PATH holds only these and the fake tools.
SYSTEM_COMMANDS = ("bash", "basename", "dirname", "mkdir", "mktemp", "mv", "rm")


@pytest.fixture
def toolbox(tmp_path: Path) -> ScriptRunner:
    return ScriptRunner(tmp_path, BIN_PATH, SYSTEM_COMMANDS)


@pytest.fixture
def run_python_script() -> Callable[..., object]:
    return python_script_runner(BIN_PATH)
