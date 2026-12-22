# pylint: disable=line-too-long,missing-function-docstring,missing-module-docstring,redefined-outer-name
import os
import stat

import pytest

SCRIPT = "ansible-vault-id-client"
FINGERPRINT = "0123456789ABCDEF0123456789ABCDEF01234567"


def create(toolbox, vault_id, password="secret", recipients=(FINGERPRINT,), env=None):
    stdin = "\n".join([password, *recipients, "", ""])
    return toolbox.run(SCRIPT, "--create", f"--vault-id={vault_id}", stdin=stdin, env=env)


@pytest.fixture
def vault_id(toolbox):
    return toolbox.tmp_path / "example"


@pytest.fixture
def vault_file(vault_id):
    return vault_id.parent / ".vault-id" / f"{vault_id.name}.asc"


def test_create_and_decrypt(toolbox, vault_id, vault_file):
    result = create(toolbox, vault_id, recipients=(FINGERPRINT, "ABCDEF01"))
    assert result.returncode == 0, result.stderr
    assert stat.S_IMODE(vault_file.stat().st_mode) == 0o600
    assert vault_file.read_text(encoding="utf-8").startswith(f"FAKE OPENPGP {FINGERPRINT},ABCDEF01\n")
    assert os.listdir(vault_file.parent) == [vault_file.name]  # No temporary file left behind.
    assert toolbox.calls() == [f"gpg --batch -e -a -r {FINGERPRINT} -r ABCDEF01"]

    result = toolbox.run(SCRIPT, f"--vault-id={vault_id}", env={"FAKE_HELD_KEYS": "ABCDEF01"})
    assert result.returncode == 0, result.stderr
    assert result.stdout == "secret\n"
    assert toolbox.calls()[-1] == f"gpg --batch -q -d -o - -- {vault_file}"


def test_create_refuses_existing_file(toolbox, vault_id, vault_file):
    assert create(toolbox, vault_id).returncode == 0
    content = vault_file.read_text(encoding="utf-8")

    result = create(toolbox, vault_id, password="other")
    assert result.returncode == 1
    assert "exists, remove it first" in result.stderr
    assert vault_file.read_text(encoding="utf-8") == content
    assert len(toolbox.calls()) == 1


def test_create_without_recipients(toolbox, vault_id, vault_file):
    result = create(toolbox, vault_id, recipients=())
    assert result.returncode == 1
    assert "No recipients given" in result.stderr
    assert not vault_file.parent.exists()
    assert not toolbox.calls()


def test_create_encryption_failure_leaves_nothing(toolbox, vault_id, vault_file):
    result = create(toolbox, vault_id, password=toolbox.FAIL_INPUT.rstrip("\n"))
    assert result.returncode != 0
    assert "encryption failed" in result.stderr
    assert os.listdir(vault_file.parent) == []  # The temporary file is removed on failure.


def test_create_with_sq(toolbox, vault_id, vault_file):
    result = create(toolbox, vault_id, env={"ANSIBLE_VAULT_OPENPGP": "sq"})
    assert result.returncode == 0, result.stderr
    assert toolbox.calls() == [f"sq encrypt --without-signature --for={FINGERPRINT}"]

    # The same OpenPGP keys serve both tools.
    for env, call in (
        ({"ANSIBLE_VAULT_OPENPGP": "sq"}, f"sq --quiet decrypt {vault_file}"),
        ({}, f"gpg --batch -q -d -o - -- {vault_file}"),
    ):
        result = toolbox.run(SCRIPT, f"--vault-id={vault_id}", env={"FAKE_HELD_KEYS": FINGERPRINT, **env})
        assert result.returncode == 0, result.stderr
        assert result.stdout == "secret\n"
        assert toolbox.calls()[-1] == call


def test_check(toolbox, vault_id):
    result = toolbox.run(SCRIPT, "--check", "--vault-id", str(vault_id))
    assert result.returncode == 1
    assert "not found" in result.stderr
    assert f"--create --vault-id={vault_id}" in result.stderr

    assert create(toolbox, vault_id).returncode == 0
    result = toolbox.run(SCRIPT, "--check", "--vault-id", str(vault_id))
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{vault_id}@{toolbox.scripts_path / SCRIPT}\n"
    assert len(toolbox.calls()) == 1  # Checks never decrypt.


def test_vault_id_from_environment(toolbox):
    vault_id = toolbox.tmp_path / "from-env"
    assert create(toolbox, vault_id).returncode == 0
    result = toolbox.run(SCRIPT, env={"ANSIBLE_VAULT_IDENTITY": str(vault_id), "FAKE_HELD_KEYS": FINGERPRINT})
    assert result.returncode == 0, result.stderr
    assert result.stdout == "secret\n"


@pytest.mark.parametrize("args", [["--check", "--create"], ["--unknown"], ["extra"]])
def test_usage(toolbox, args):
    result = toolbox.run(SCRIPT, *args)
    assert result.returncode == 2
    assert "[--check | --create] [--vault-id=VAULT_ID]" in result.stderr
    assert not toolbox.calls()


def test_tool_selection(toolbox, vault_id):
    assert create(toolbox, vault_id).returncode == 0
    assert toolbox.calls()[-1].startswith("gpg ")

    result = toolbox.run(SCRIPT, f"--vault-id={vault_id}", env={"ANSIBLE_VAULT_OPENPGP": "openssl"})
    assert result.returncode == 1
    assert "must be gpg or sq" in result.stderr

    toolbox.uninstall("gpg")
    result = toolbox.run(SCRIPT, f"--vault-id={vault_id}", env={"FAKE_HELD_KEYS": FINGERPRINT})
    assert result.returncode == 0, result.stderr  # Falls back to sq.
    assert toolbox.calls()[-1].startswith("sq ")

    result = toolbox.run(SCRIPT, f"--vault-id={vault_id}", env={"ANSIBLE_VAULT_OPENPGP": "gpg"})
    assert result.returncode == 1
    assert "gpg is not installed" in result.stderr

    toolbox.uninstall("sq")
    result = toolbox.run(SCRIPT, f"--vault-id={vault_id}")
    assert result.returncode == 1
    assert "Neither gpg nor sq is installed" in result.stderr
