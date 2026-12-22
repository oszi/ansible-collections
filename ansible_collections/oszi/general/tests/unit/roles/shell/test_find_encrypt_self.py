# pylint: disable=line-too-long,missing-function-docstring,missing-module-docstring,redefined-outer-name
import base64
import re

from pathlib import Path
from typing import Dict, List, Tuple

import pytest

SCRIPT = "find-encrypt-self"

# The probe encrypts to self and decrypts the result before any file is touched; the two run as a pipeline,
# so their order in the call log varies.
PROBE = {
    "gpg": ["gpg --batch -es --default-recipient-self", "gpg --batch -q -d"],
    "sq": ["sq --quiet encrypt --for-self --signer-self --binary", "sq --quiet decrypt"],
}

# Clear text to encrypt, and names the encrypted pattern excludes.
CLEAR_TEXT = {"note.txt": "molecule\n", "sub/other.conf": "other\n"}
ENCRYPTED = ("old.gpg", "old.txt.age", "keys.kdbx", "KEYS.KDB", "x.asc", "x.enc", "x.encrypted", "x.aes")


@pytest.fixture
def data(shell_scripts) -> Path:
    data = shell_scripts.tmp_path / "data"
    for name, content in CLEAR_TEXT.items():
        (data / name).parent.mkdir(parents=True, exist_ok=True)
        (data / name).write_text(content, encoding="utf-8")
    for name in ENCRYPTED:
        (data / name).write_text("ciphertext\n", encoding="utf-8")
    return data


@pytest.fixture
def age_env(shell_scripts) -> Dict[str, str]:
    config = shell_scripts.tmp_path / "config" / "age"
    config.mkdir(parents=True)
    (config / "recipients.txt").write_text("age1alice\n", encoding="utf-8")
    (config / "identity.txt").write_text("# created: today\nAGE-SECRET-KEY-alice\n", encoding="utf-8")
    return {"XDG_CONFIG_HOME": str(shell_scripts.tmp_path / "config")}


def run(shell_scripts, *args: str, stdin: str = "y\ny\n", env: Dict[str, str] | None = None):
    return shell_scripts.run(SCRIPT, *args, stdin=stdin, env=env)


def files(path: Path) -> List[str]:
    return sorted(str(file.relative_to(path)) for file in path.rglob("*") if not file.is_dir())


def temporary_files(path: Path) -> List[str]:
    return [name for name in files(path) if re.search(r"\.[A-Za-z0-9]{8}$", name)]


def fake_message(path: Path) -> Tuple[str, str]:
    """The recipients and the clear text of a message written by a fake tool."""
    header, body = path.read_text(encoding="utf-8").split("\n")[:2]
    tag, _format, recipients = header.split(" ")
    assert tag == "FAKE"
    return recipients, base64.b64decode(body).decode()


def assert_untouched(data: Path):
    assert files(data) == sorted([*CLEAR_TEXT, *ENCRYPTED])
    for name, content in CLEAR_TEXT.items():
        assert (data / name).read_text(encoding="utf-8") == content


def assert_encrypted(data: Path, suffix: str, recipients: str, clear_text_kept: bool = False):
    expected = [f"{name}.{suffix}" for name in CLEAR_TEXT] + ([*CLEAR_TEXT] if clear_text_kept else [])
    assert files(data) == sorted([*expected, *ENCRYPTED])
    for name, content in CLEAR_TEXT.items():
        assert fake_message(data / f"{name}.{suffix}") == (recipients, content)
    for name in ENCRYPTED:
        assert (data / name).read_text(encoding="utf-8") == "ciphertext\n"


@pytest.mark.parametrize("tool", ["gpg", "sq"])
@pytest.mark.parametrize("option", ["--tool {tool}", "--tool={tool}", ""])
def test_encrypt_to_self(shell_scripts, data, tool, option):
    if not option:
        if tool == "sq":
            shell_scripts.uninstall("gpg")  # sq is the default without gpg.
        args = []
    else:
        args = option.format(tool=tool).split()

    result = run(shell_scripts, *args, str(data))
    assert result.returncode == 0, result.stderr
    assert_encrypted(data, "gpg", "SELF")
    assert not temporary_files(data)
    assert sorted(shell_scripts.calls()) == sorted(PROBE[tool] + [PROBE[tool][0]] * len(CLEAR_TEXT))


def test_keep_clear_text(shell_scripts, data):
    result = run(shell_scripts, str(data), stdin="y\nn\n")
    assert result.returncode == 0, result.stderr
    assert_encrypted(data, "gpg", "SELF", clear_text_kept=True)


def test_declined(shell_scripts, data):
    result = run(shell_scripts, str(data), stdin="n\n")
    assert result.returncode == 1
    assert_untouched(data)
    assert not shell_scripts.calls()


def test_lists_files_before_asking(shell_scripts, data):
    # The prompts of read -p are shown on a terminal only.
    result = run(shell_scripts, str(data), stdin="n\n")
    assert sorted(result.stderr.splitlines()) == sorted(str(data / name) for name in CLEAR_TEXT)


def test_find_args(shell_scripts, data):
    result = run(shell_scripts, str(data), "-name", "*.txt")
    assert result.returncode == 0, result.stderr
    assert files(data) == sorted(["note.txt.gpg", "sub/other.conf", *ENCRYPTED])


def test_probe_failure(shell_scripts, data):
    result = run(shell_scripts, str(data), env={"FAKE_HELD_KEYS": "OTHER"})
    assert result.returncode == 1
    assert "does not decrypt what is encrypted to self, nothing encrypted" in result.stderr
    assert_untouched(data)
    assert sorted(shell_scripts.calls()) == sorted(PROBE["gpg"])


def test_age(shell_scripts, data, age_env):
    result = run(shell_scripts, "--tool", "age", str(data), env=age_env)
    assert result.returncode == 0, result.stderr
    assert_encrypted(data, "age", "age1alice")
    assert not temporary_files(data)
    config = f"{age_env['XDG_CONFIG_HOME']}/age"
    encrypt = f"age -e -R {config}/recipients.txt"
    assert sorted(shell_scripts.calls()) == sorted(
        [encrypt, f"age -d -i {config}/identity.txt"] + [encrypt] * len(CLEAR_TEXT)
    )


def test_age_identity_mismatch(shell_scripts, data, age_env):
    Path(age_env["XDG_CONFIG_HOME"], "age", "identity.txt").write_text("AGE-SECRET-KEY-bob\n", encoding="utf-8")
    result = run(shell_scripts, "--tool", "age", str(data), env=age_env)
    assert result.returncode == 1
    assert "does not decrypt what is encrypted to self, nothing encrypted" in result.stderr
    assert_untouched(data)


def test_age_without_identity(shell_scripts, data, age_env):
    Path(age_env["XDG_CONFIG_HOME"], "age", "identity.txt").unlink()
    result = run(shell_scripts, "--tool", "age", str(data), env=age_env)
    assert result.returncode == 0, result.stderr
    assert "clear-text files will be kept" in result.stderr
    assert_encrypted(data, "age", "age1alice", clear_text_kept=True)
    assert not any(" -d " in call for call in shell_scripts.calls())


def test_age_without_recipients(shell_scripts, data, age_env):
    Path(age_env["XDG_CONFIG_HOME"], "age", "recipients.txt").write_text("", encoding="utf-8")
    result = run(shell_scripts, "--tool", "age", str(data), env=age_env)
    assert result.returncode == 1
    assert "no recipients in" in result.stderr
    assert_untouched(data)
    assert not shell_scripts.calls()


@pytest.mark.parametrize("tool", ["gpg", "sq", "age"])
@pytest.mark.parametrize(
    "directory", [".gnupg", ".config/age", ".config/sequoia", ".local/share/sequoia", ".local/share/pgp.cert.d"]
)
def test_protected_directories(shell_scripts, data, age_env, tool, directory):
    key = data / directory / "key"
    key.parent.mkdir(parents=True)
    key.write_text("private key fixture\n", encoding="utf-8")
    before = {name: (data / name).read_bytes() for name in files(data)}

    result = run(shell_scripts, "--tool", tool, str(data), env=age_env)
    assert result.returncode == 1
    assert "protected key directory selected" in result.stderr
    assert not shell_scripts.calls()
    assert {name: (data / name).read_bytes() for name in files(data)} == before


@pytest.mark.parametrize(
    "variable, subdir",
    [
        ("GNUPGHOME", ""),
        ("XDG_CONFIG_HOME", "age"),
        ("XDG_CONFIG_HOME", "sequoia"),
        ("XDG_DATA_HOME", "sequoia"),
        ("SEQUOIA_HOME", ""),
    ],
)
def test_protected_environment_paths(shell_scripts, data, variable, subdir):
    directory = data / "custom store\n"
    key = directory / subdir / "key"
    key.parent.mkdir(parents=True)
    key.write_text("private key fixture\n", encoding="utf-8")
    before = {name: (data / name).read_bytes() for name in files(data)}

    result = run(shell_scripts, str(data), env={variable: str(directory)})
    assert result.returncode == 1
    assert "protected key directory selected" in result.stderr
    assert not shell_scripts.calls()
    assert {name: (data / name).read_bytes() for name in files(data)} == before


# Public certificate stores hold no secrets; sq's home placeholders name no directory.
@pytest.mark.parametrize(
    "env", [{"PGP_CERT_D": "{data}/certs"}, {"SEQUOIA_CERT_STORE": "{data}/certs"}, {"SEQUOIA_HOME": "none"}]
)
def test_unprotected_environment_paths(shell_scripts, data, env):
    (data / "certs").mkdir()
    (data / "certs" / "cert").write_text("public certificate fixture\n", encoding="utf-8")
    result = run(shell_scripts, str(data), env={key: value.format(data=data) for key, value in env.items()})
    assert result.returncode == 0, result.stderr
    assert "certs/cert.gpg" in files(data)


def test_age_identity_in_selection(shell_scripts, data, age_env):
    config = Path(age_env["XDG_CONFIG_HOME"])
    before = {name: (config / name).read_bytes() for name in files(config)}
    result = run(shell_scripts, "--tool", "age", str(data), str(config), env=age_env)
    assert result.returncode == 1
    assert "protected key directory selected" in result.stderr
    assert not shell_scripts.calls()
    assert_untouched(data)
    assert {name: (config / name).read_bytes() for name in files(config)} == before


@pytest.mark.parametrize("link", ["input_directory", "input_file", "protected_directory"])
def test_protected_symlink_paths(shell_scripts, data, link):
    protected = shell_scripts.tmp_path / "home" / ".gnupg"
    protected.parent.mkdir()
    if link == "protected_directory":
        directory = data / "keys"
        directory.mkdir()
        protected.symlink_to(directory)
    else:
        protected.mkdir()
        directory = protected
        (data / "alias").symlink_to(directory if link == "input_directory" else directory / "key")
    key = directory / "key"
    key.write_text("private key fixture\n", encoding="utf-8")

    result = run(shell_scripts, "-L", str(data))
    assert result.returncode == 1
    assert "protected key directory selected" in result.stderr
    assert not shell_scripts.calls()
    assert key.read_text(encoding="utf-8") == "private key fixture\n"
    for name, content in CLEAR_TEXT.items():
        assert (data / name).read_text(encoding="utf-8") == content
    assert not temporary_files(data)


def test_explicitly_excluded_key_directory(shell_scripts, data):
    key = data / ".gnupg" / "key"
    key.parent.mkdir()
    key.write_text("private key fixture\n", encoding="utf-8")
    result = run(shell_scripts, str(data), "-not", "-path", "*/.gnupg/*")
    assert result.returncode == 0, result.stderr
    assert key.read_text(encoding="utf-8") == "private key fixture\n"
    assert files(data) == sorted([".gnupg/key", *ENCRYPTED, *(f"{name}.gpg" for name in CLEAR_TEXT)])
    for name, content in CLEAR_TEXT.items():
        assert fake_message(data / f"{name}.gpg") == ("SELF", content)


def test_protected_path_requires_directory_boundary(shell_scripts, data):
    result = run(shell_scripts, str(data), env={"GNUPGHOME": str(data / "sub" / "othe")})
    assert result.returncode == 0, result.stderr
    assert_encrypted(data, "gpg", "SELF")


@pytest.mark.parametrize("previous", ["file", "symlink"])
def test_existing_destination_is_replaced(shell_scripts, previous):
    data = shell_scripts.tmp_path / "data"
    data.mkdir()
    (data / "note.txt").write_text("molecule\n", encoding="utf-8")
    if previous == "file":
        (data / "note.txt.gpg").write_text("stale ciphertext\n", encoding="utf-8")
    else:
        (data / "note.txt.gpg").symlink_to("/nonexistent")  # The symlink is replaced, not followed.

    result = run(shell_scripts, str(data))
    assert result.returncode == 0, result.stderr
    assert files(data) == ["note.txt.gpg"]
    assert not (data / "note.txt.gpg").is_symlink()
    assert fake_message(data / "note.txt.gpg") == ("SELF", "molecule\n")


def test_encryption_failure_keeps_clear_text(shell_scripts):
    data = shell_scripts.tmp_path / "data"
    data.mkdir()
    (data / "note.txt").write_text(shell_scripts.FAIL_INPUT, encoding="utf-8")

    result = run(shell_scripts, str(data))
    assert result.returncode == 1
    assert "encryption failed, clear-text files kept" in result.stderr
    assert files(data) == ["note.txt"]  # No destination, no temporary file.
    assert (data / "note.txt").read_text(encoding="utf-8") == shell_scripts.FAIL_INPUT


def test_no_files(shell_scripts):
    data = shell_scripts.tmp_path / "data"
    data.mkdir()
    (data / "old.gpg").write_text("ciphertext\n", encoding="utf-8")
    result = run(shell_scripts, str(data))
    assert result.returncode == 1
    assert "no files found" in result.stderr
    assert not shell_scripts.calls()


# Without PATH, find would search the working directory; a --tool without a value must not swallow the path.
@pytest.mark.parametrize("args", [[], ["--help"], ["-h"], ["--tool", "gpg"], ["--tool=age"], ["--tool"]])
def test_usage(shell_scripts, args):
    result = run(shell_scripts, *args)
    assert result.returncode == 2
    assert "[--tool gpg|sq|age] PATH [FIND ARGS ...]" in result.stderr
    assert not shell_scripts.calls()


def test_tool_errors(shell_scripts, data):
    result = run(shell_scripts, "--tool", "openssl", str(data))
    assert result.returncode == 1
    assert "unknown tool openssl" in result.stderr

    shell_scripts.uninstall("age")
    result = run(shell_scripts, "--tool", "age", str(data))
    assert result.returncode == 1
    assert "age is not installed" in result.stderr
    assert_untouched(data)
    assert not shell_scripts.calls()
