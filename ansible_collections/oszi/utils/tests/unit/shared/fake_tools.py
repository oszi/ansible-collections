# pylint: disable=line-too-long,missing-function-docstring,missing-module-docstring
"""
Fake gpg, sq and age on a hermetic PATH for the unit tests of role scripts; shared by the collections
through ansible_collections.oszi.utils.tests.unit.shared, which ansible-test ships alongside every collection.
"""

import os
import shutil
import subprocess as sp
import sys

from pathlib import Path
from typing import Callable, Dict, List, Sequence

FAKE_TOOLS = ("gpg", "sq", "age")

# A clear text the fake tools refuse to encrypt.
FAIL_INPUT = "fake tool failure\n"

# Stands in for gpg, sq and age with the arguments the scripts use: every invocation is logged, encryption
# wraps the clear text with its format and recipients, and decryption needs one of the keys held.
# gpg and sq share the OpenPGP format and the keys of FAKE_HELD_KEYS; encrypting to self uses FAKE_SELF_KEY.
# An age identity AGE-SECRET-KEY-X decrypts for the recipient age1X.
FAKE_TOOL = f"""#!{sys.executable}
import base64, os, shlex, sys

tool, args = os.path.basename(sys.argv[0]), sys.argv[1:]
with open(os.environ["FAKE_TOOL_LOG"], "a", encoding="utf-8") as log:
    log.write(shlex.join([tool, *args]) + "\\n")

self_key = os.environ.get("FAKE_SELF_KEY", "SELF")
held = set(os.environ.get("FAKE_HELD_KEYS", self_key).split(","))
mode, recipients, files, fmt = None, [], [], "OPENPGP"

def read_lines(path):
    with open(path, encoding="utf-8") as fp:
        return [line.strip() for line in fp if line.strip() and not line.startswith("#")]

args = iter(args)
for arg in args:
    if tool == "gpg" and arg in ("-e", "-es", "-d"):
        mode = "decrypt" if arg == "-d" else "encrypt"
    elif tool == "gpg" and arg == "-r":
        recipients.append(next(args))
    elif tool == "gpg" and arg == "--default-recipient-self":
        recipients.append(self_key)
    elif tool == "gpg" and arg == "-o":
        assert next(args) == "-", "fake gpg writes to stdout only"
    elif tool == "gpg" and arg == "--":
        files.extend(args)
    elif tool == "gpg" and arg in ("--batch", "-q", "-a"):
        pass
    elif tool == "sq" and arg in ("encrypt", "decrypt"):
        mode = arg
    elif tool == "sq" and arg.startswith("--for="):
        recipients.append(arg.removeprefix("--for="))
    elif tool == "sq" and arg == "--for-self":
        recipients.append(self_key)
    elif tool == "sq" and arg in ("--quiet", "--signer-self", "--without-signature", "--binary"):
        pass
    elif tool == "sq" and mode and not arg.startswith("-"):
        files.append(arg)
    elif tool == "age" and arg in ("-e", "-d"):
        mode, fmt = {{"-e": "encrypt", "-d": "decrypt"}}[arg], "AGE"
    elif tool == "age" and arg == "-R":
        recipients.extend(read_lines(next(args)))
    elif tool == "age" and arg == "-i":
        held.update(line.replace("AGE-SECRET-KEY-", "age1", 1) for line in read_lines(next(args)))
    else:
        sys.exit(f"fake {{tool}}: unexpected argument {{arg!r}}")

data = open(files[0], "rb").read() if files else sys.stdin.buffer.read()
if mode == "encrypt":
    if data.decode(errors="replace") == {FAIL_INPUT!r}:
        sys.exit(f"fake {{tool}}: encryption failed")
    sys.stdout.write(f"FAKE {{fmt}} {{','.join(recipients)}}\\n{{base64.b64encode(data).decode()}}\\n")
elif mode == "decrypt":
    header, _, body = data.decode().partition("\\n")
    tag, msg_fmt, msg_recipients = header.split(" ")
    if tag != "FAKE" or msg_fmt != fmt or held.isdisjoint(msg_recipients.split(",")):
        sys.exit(f"fake {{tool}}: no secret key")
    sys.stdout.buffer.write(base64.b64decode(body))
else:
    sys.exit(f"fake {{tool}}: no mode")
"""


class ScriptRunner:
    """Runs a script from scripts_path with the fake tools and the given system commands on a hermetic PATH,
    and reports what the fake tools were called with."""

    FAIL_INPUT = FAIL_INPUT

    def __init__(self, tmp_path: Path, scripts_path: Path, system_commands: Sequence[str]):
        self.tmp_path = tmp_path
        self.scripts_path = scripts_path
        self.bin_path = tmp_path / "fakebin"
        self.bin_path.mkdir()
        self.log_path = tmp_path / "fake-tools.log"
        self.log_path.touch()

        for name in FAKE_TOOLS:
            tool = self.bin_path / name
            tool.write_text(FAKE_TOOL, encoding="utf-8")
            tool.chmod(0o755)
        for name in system_commands:
            (self.bin_path / name).symlink_to(shutil.which(name))

    def uninstall(self, *names: str) -> None:
        for name in names:
            (self.bin_path / name).unlink()

    def calls(self) -> List[str]:
        """The fake tool invocations so far, one shell-quoted command line each."""
        return self.log_path.read_text(encoding="utf-8").splitlines()

    def run(self, script: str, *args: str, stdin: str = "", env: Dict[str, str] | None = None) -> sp.CompletedProcess:
        run_env = {
            "PATH": str(self.bin_path),
            "HOME": str(self.tmp_path / "home"),
            "TMPDIR": str(self.tmp_path),
            "FAKE_TOOL_LOG": str(self.log_path),
            **(env or {}),
        }
        return sp.run(
            [str(self.scripts_path / script), *args],
            input=stdin,
            env=run_env,
            capture_output=True,
            text=True,
            check=False,
        )


def python_script_runner(scripts_path: Path) -> Callable[..., sp.CompletedProcess]:
    """Runs a Python script from scripts_path under the test interpreter, which has the collection requirements."""

    def run(script: str, *args: str, stdin: str = "") -> sp.CompletedProcess:
        return sp.run(
            [sys.executable, str(scripts_path / script), *args],
            input=stdin,
            env={"PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=False,
        )

    return run
