# pylint: disable=line-too-long,missing-function-docstring,missing-module-docstring,no-name-in-module
from base64 import b64decode, b64encode

import pytest

from ansible.errors import AnsibleError
from ansible_collections.oszi.utils.plugins.filter.ssh_keys import (
    ssh_algorithm_key_type,
    ssh_authorized_keys_parse,
    ssh_host_key_path,
    ssh_host_key_spec,
    ssh_known_hosts_parse,
    ssh_public_key_parse,
)


def key(key_type: str, *fields: bytes) -> str:
    data = b"".join(len(field).to_bytes(4, "big") + field for field in (key_type.encode(), *fields))
    return f"{key_type} {b64encode(data).decode()}"


# Placeholder keys with the field layout of real keys; the parsers do not check the key material.
ED25519 = key("ssh-ed25519", b"\x01" * 32)
SK_ED25519 = key("sk-ssh-ed25519@openssh.com", b"\x01" * 32, b"ssh:")
ECDSA256 = key("ecdsa-sha2-nistp256", b"nistp256", b"\x04" + b"\x01" * 64)
ECDSA384 = key("ecdsa-sha2-nistp384", b"nistp384", b"\x04" + b"\x01" * 96)
SK_ECDSA256 = key("sk-ecdsa-sha2-nistp256@openssh.com", b"nistp256", b"\x04" + b"\x01" * 64, b"ssh:")
RSA2048 = key("ssh-rsa", b"\x01\x00\x01", b"\x00\xc1" + b"\x01" * 255)
RSA3072 = key("ssh-rsa", b"\x01\x00\x01", b"\x00\xc1" + b"\x01" * 383)
MLDSA44 = key("ssh-mldsa44-ed25519", b"\x01" * 1344)

ED25519_DATA = ED25519.split()[1]
HASH = b64encode(bytes(20)).decode()


@pytest.mark.parametrize(
    "value, key_type, bits",
    [
        (ED25519, "ssh-ed25519", None),
        (SK_ED25519, "sk-ssh-ed25519@openssh.com", None),
        (ECDSA256, "ecdsa-sha2-nistp256", 256),
        (ECDSA384, "ecdsa-sha2-nistp384", 384),
        (SK_ECDSA256, "sk-ecdsa-sha2-nistp256@openssh.com", 256),
        (RSA2048, "ssh-rsa", 2048),
        (RSA3072, "ssh-rsa", 3072),
        (MLDSA44, "ssh-mldsa44-ed25519", None),
        (key("ssh-future", b"\x01"), "ssh-future", None),
    ],
)
def test_ssh_public_key_parse(value, key_type, bits):
    assert ssh_public_key_parse(value) == {"type": key_type, "bits": bits, "comment": "", "error": None}
    assert ssh_public_key_parse(f"\t{value}  user@host  laptop ")["comment"] == "user@host  laptop"


def test_ssh_public_key_parse_certificate():
    # Certificates hold fixed-size integers after the nonce, which do not parse as length-prefixed fields.
    cert_type, cert_data = key("ssh-ed25519-cert-v01@openssh.com", b"\x01" * 32).split()
    cert_data = b64encode(b64decode(cert_data) + b"\xff" * 12).decode()
    value = f"{cert_type} {cert_data}"
    assert ssh_public_key_parse(value) == {"type": cert_type, "bits": None, "comment": "", "error": None}


@pytest.mark.parametrize(
    "value, error",
    [
        ("", "missing key type"),
        (ED25519_DATA, "missing key type"),
        ("ssh-ed25519", "missing key data"),
        (f"restrict {ED25519_DATA}", "key type 'restrict' does not match the key data of type 'ssh-ed25519'"),
        (f"ssh-rsa {ED25519_DATA}", "key type 'ssh-rsa' does not match"),
        ("ssh-ed25519 AAAA", "key data is truncated"),
        ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5", "key data is truncated"),
        (f"ssh-ed25519 {ED25519_DATA[:40]}", "key data is truncated"),
        (f"ssh-ed25519 {ED25519_DATA[:41]}", "key data is truncated or not valid base64"),
        ("ssh-ed25519 AAAA$$$$", "not valid base64"),
        (key("ssh-rsa", b"\x01\x00\x01"), "key data is truncated"),
        (f"{ED25519} a@b {ED25519} c@d", "comment contains another key"),
        (f"{ED25519} a@b {ECDSA384[:60]}", "comment contains another key"),
    ],
)
def test_ssh_public_key_parse_errors(value, error):
    result = ssh_public_key_parse(value)
    assert error in result["error"]
    assert result["type"] is None and result["bits"] is None and result["comment"] is None


@pytest.mark.parametrize("comment", ["backup AAAA-record", "ssh-ed25519 AAAAbackup"])
def test_ssh_public_key_parse_key_like_comments(comment):
    assert ssh_public_key_parse(f"{ED25519} {comment}")["error"] is None


@pytest.mark.parametrize(
    "line, options, cert_authority",
    [
        (ED25519, [], False),
        (f"restrict {ED25519}", [{"name": "restrict", "value": None}], False),
        (
            f'command="echo value AAAA",restrict {ED25519}',
            [{"name": "command", "value": "echo value AAAA"}, {"name": "restrict", "value": None}],
            False,
        ),
        (
            f"Restrict,NO-PTY,cert-authority {ED25519}",
            [
                {"name": "restrict", "value": None},
                {"name": "no-pty", "value": None},
                {"name": "cert-authority", "value": None},
            ],
            True,
        ),
        (
            f"\tcert-authority,no-pty\t{ED25519}",
            [{"name": "cert-authority", "value": None}, {"name": "no-pty", "value": None}],
            True,
        ),
        # Option names, blanks and commas within values are data.
        (
            f'command="echo ignored,cert-authority",restrict {ED25519}',
            [{"name": "command", "value": "echo ignored,cert-authority"}, {"name": "restrict", "value": None}],
            False,
        ),
        (
            f'environment="NAME=cert-authority" {ED25519}',
            [{"name": "environment", "value": "NAME=cert-authority"}],
            False,
        ),
        (f'environment="A=\\"b c\\"" {ED25519}', [{"name": "environment", "value": 'A="b c"'}], False),
        # Only \" is an escape; a backslash before another backslash stays literal.
        (f'command="a\\b" {ED25519}', [{"name": "command", "value": "a\\b"}], False),
        (f'command="a\\\\" b" {ED25519}', [{"name": "command", "value": 'a\\" b'}], False),
        (f'command="x {ED25519}" {ED25519}', [{"name": "command", "value": f"x {ED25519}"}], False),
        (f"restrict, {ED25519}", [{"name": "restrict", "value": None}], False),
        (
            f'from="192.0.2.0/24",permitopen="host:22",permitlisten="8080",expiry-time="20300101",principals="a,b",tunnel="1",'
            f"no-agent-forwarding,no-port-forwarding,no-x11-forwarding,no-user-rc,no-touch-required,verify-required {ED25519}",
            [
                {"name": "from", "value": "192.0.2.0/24"},
                {"name": "permitopen", "value": "host:22"},
                {"name": "permitlisten", "value": "8080"},
                {"name": "expiry-time", "value": "20300101"},
                {"name": "principals", "value": "a,b"},
                {"name": "tunnel", "value": "1"},
                {"name": "no-agent-forwarding", "value": None},
                {"name": "no-port-forwarding", "value": None},
                {"name": "no-x11-forwarding", "value": None},
                {"name": "no-user-rc", "value": None},
                {"name": "no-touch-required", "value": None},
                {"name": "verify-required", "value": None},
            ],
            False,
        ),
    ],
)
def test_ssh_authorized_keys_parse(line, options, cert_authority):
    [entry] = ssh_authorized_keys_parse(line)
    assert entry["error"] is None
    assert entry["type"] == "ssh-ed25519"
    assert entry["options"] == options
    assert entry["cert_authority"] is cert_authority
    assert entry["line"] == line.strip()


@pytest.mark.parametrize(
    "line, error",
    [
        (f'from="192.0.2.1 {ED25519}', "malformed options"),
        (f'command="echo trailing\\" {ED25519}', "malformed options"),
        (f'command="echo \\"quoted\\" {ED25519}', "malformed options"),
        (f"nopty {ED25519}", "option 'nopty'"),
        (f"no-restrict {ED25519}", "option 'no-restrict'"),
        (f"no-cert-authority {ED25519}", "option 'no-cert-authority'"),
        (f'pty="x" {ED25519}', "option 'pty'"),
        (f"command {ED25519}", "option 'command'"),
        (f"command=x {ED25519}", "malformed options"),
        (f'command="x"y {ED25519}', "malformed options"),
        (f"restrict,pty {ED25519_DATA}", "missing key type"),
        ("restrict", "missing key type"),
        (f"restrict {ED25519_DATA}", "key type 'restrict' does not match"),
        (f"restrict {ED25519[:40]}", "key data is truncated"),
    ],
)
def test_ssh_authorized_keys_parse_errors(line, error):
    [entry] = ssh_authorized_keys_parse(line)
    assert error in entry["error"]
    assert entry["type"] is None


def test_ssh_authorized_keys_parse_lines():
    value = (
        f"\n# {ECDSA256} retired\n  # restrict {ECDSA384}\n\t\n{ED25519} a\r\ncert-authority {RSA3072} b\nnot-a-key\n"
    )
    entries = ssh_authorized_keys_parse(value)
    assert [(entry["type"], entry["bits"], entry["comment"], entry["cert_authority"]) for entry in entries[:2]] == [
        ("ssh-ed25519", None, "a", False),
        ("ssh-rsa", 3072, "b", True),
    ]
    assert entries[2]["line"] == "not-a-key" and entries[2]["error"]
    assert not ssh_authorized_keys_parse("# comment\n\n")


@pytest.mark.parametrize(
    "line, marker, hosts",
    [
        (f"host.example {ED25519}", None, ["host.example"]),
        (f"host.example,192.0.2.1 {ED25519} comment", None, ["host.example", "192.0.2.1"]),
        (
            f"[host.example]:2222,!bad.example,*.example {ED25519}",
            None,
            ["[host.example]:2222", "!bad.example", "*.example"],
        ),
        (f"@cert-authority *.example {ED25519}", "@cert-authority", ["*.example"]),
        (f"@revoked\t* {ED25519}", "@revoked", ["*"]),
        (f"|1|{HASH}|{HASH} {ED25519}", None, [f"|1|{HASH}|{HASH}"]),
    ],
)
def test_ssh_known_hosts_parse(line, marker, hosts):
    [entry] = ssh_known_hosts_parse(line)
    assert entry["error"] is None
    assert entry["marker"] == marker
    assert entry["hosts"] == hosts
    assert entry["type"] == "ssh-ed25519"


@pytest.mark.parametrize(
    "line, error",
    [
        (f"@unknown-marker host.example {ED25519}", "unknown marker '@unknown-marker'"),
        (f"@CERT-AUTHORITY host.example {ED25519}", "unknown marker '@CERT-AUTHORITY'"),
        (f"@revoked @revoked host.example {ED25519}", "missing host patterns"),
        ("@revoked", "missing host patterns"),
        (ED25519, "missing host patterns"),
        ("host.example", "missing key type"),
        (f"a.example,,b.example {ED25519}", "empty host pattern"),
        (f"|1|salt|hash {ED25519}", "invalid hashed host name"),
        (f"|1|{HASH}|{HASH},host.example {ED25519}", "invalid hashed host name"),
        (f"host.example {ED25519[:40]} truncated", "key data is truncated"),
        (f"host.example {ED25519} a {ED25519}", "comment contains another key"),
    ],
)
def test_ssh_known_hosts_parse_errors(line, error):
    [entry] = ssh_known_hosts_parse(line)
    assert error in entry["error"]
    assert entry["type"] is None


@pytest.mark.parametrize(
    "algorithm, expected",
    [
        ("rsa-sha2-512", "ssh-rsa"),
        ("rsa-sha2-256", "ssh-rsa"),
        ("rsa-sha2-512-cert-v01@openssh.com", "ssh-rsa-cert-v01@openssh.com"),
        ("webauthn-sk-ecdsa-sha2-nistp256@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com"),
        ("webauthn-sk-ecdsa-sha2-nistp256-cert-v01@openssh.com", "sk-ecdsa-sha2-nistp256-cert-v01@openssh.com"),
        ("ssh-rsa", "ssh-rsa"),
        ("ssh-ed25519", "ssh-ed25519"),
        ("ecdsa-sha2-nistp384-cert-v01@openssh.com", "ecdsa-sha2-nistp384-cert-v01@openssh.com"),
        ("ssh-mldsa44-ed25519-cert", "ssh-mldsa44-ed25519-cert"),
        ("rsa-sha2-5120", "rsa-sha2-5120"),
    ],
)
def test_ssh_algorithm_key_type(algorithm, expected):
    assert ssh_algorithm_key_type(algorithm) == expected


KEY_TYPES = ["ssh-ed25519", "ssh-mldsa44-ed25519", "ecdsa-sha2-nistp256", "ssh-rsa"]


@pytest.mark.parametrize(
    "path, keygen_type, bits, key_type",
    [
        ("/etc/ssh/ssh_host_ecdsa_384_key", "ecdsa", 384, "ecdsa-sha2-nistp384"),
        ("/etc/ssh/ssh_host_ecdsa_key", "ecdsa", 256, "ecdsa-sha2-nistp256"),
        ("/etc/ssh/ecdsa_521", "ecdsa", 521, "ecdsa-sha2-nistp521"),
        ("/etc/ssh/ssh_host_ed25519_key", "ed25519", None, "ssh-ed25519"),
        ("/etc/ssh/ssh_host_rsa_key", "rsa", 4096, "ssh-rsa"),
        ("/srv/keys/host", "rsa", 3072, "ssh-rsa"),
        ("/etc/ssh/ssh_host_mldsa44_ed25519_key", "mldsa44-ed25519", None, "ssh-mldsa44-ed25519"),
        # sshd_config takes "#" as a comment only at the start of an argument.
        ("/etc/ssh/host#1", "ed25519", None, "ssh-ed25519"),
        # The path does not need to name the type.
        ("/etc/ssh/ssh_host_rsa_key", "ed25519", None, "ssh-ed25519"),
    ],
)
def test_ssh_host_key_spec(path, keygen_type, bits, key_type):
    keygen_argv = ["-t", keygen_type] + (["-b", str(bits)] if bits else [])
    host_key = {"path": path, "type": keygen_type} | ({"bits": bits} if bits else {})
    assert ssh_host_key_spec(host_key, KEY_TYPES) == {
        "path": path,
        "type": keygen_type,
        "bits": bits,
        "key_type": key_type,
        "keygen_argv": keygen_argv,
        "error": None,
    }


def test_ssh_host_key_spec_bits_none():
    assert ssh_host_key_spec({"path": "/k", "type": "ed25519", "bits": None}, KEY_TYPES)["error"] is None


def test_ssh_host_key_spec_bits_string():
    spec = ssh_host_key_spec({"path": "/k", "type": "rsa", "bits": "4096"}, KEY_TYPES)
    assert spec["error"] is None and spec["bits"] == 4096 and spec["keygen_argv"] == ["-t", "rsa", "-b", "4096"]


@pytest.mark.parametrize(
    "path, norm_path",
    [
        ("/etc/ssh//k", "/etc/ssh/k"),
        ("/etc/ssh/./k", "/etc/ssh/k"),
        ("/etc/ssh/../ssh/k", "/etc/ssh/k"),
        ("//etc/ssh/k", "/etc/ssh/k"),
        ("///etc/ssh/k", "/etc/ssh/k"),
        ("/etc/ssh/k/", "/etc/ssh/k"),
    ],
)
def test_ssh_host_key_path_normalized(path, norm_path):
    assert ssh_host_key_path(path) == {"path": norm_path, "error": None}
    spec = ssh_host_key_spec({"path": path, "type": "ed25519"}, KEY_TYPES)
    assert spec["error"] is None and spec["path"] == norm_path


@pytest.mark.parametrize("path", ["/etc/ssh/host", "/etc/ssh/host key", '/etc/ssh/"host"', "/etc/ssh/host\\key"])
def test_ssh_host_key_path_literal(path):
    assert ssh_host_key_path(path) == {"path": path, "error": None}


@pytest.mark.parametrize(
    "path, error",
    [
        ("", "is not absolute"),
        ("host_key", "is not absolute"),
        ("~/host_key", "is not absolute"),
        ("/etc/ssh/host_key.pub", "ends with .pub"),
        ("/etc/ssh/host_key.pub/.", "ends with .pub"),
        ("/etc/ssh/host_key*", "contains glob characters or dollar signs"),
        ("/etc/ssh/host_key?", "contains glob characters or dollar signs"),
        ("/etc/ssh/host_key[1]", "contains glob characters or dollar signs"),
        ("/etc/ssh/host_key[", "contains glob characters or dollar signs"),
        ("/etc/ssh/host_key]", "contains glob characters or dollar signs"),
        ("/etc/ssh/keys*/host_key", "contains glob characters or dollar signs"),
        ("/etc/ssh/$HOST_KEY", "contains glob characters or dollar signs"),
        ("/etc/ssh/${HOST_KEY}", "contains glob characters or dollar signs"),
        ("/etc/$KEY_DIR/host_key", "contains glob characters or dollar signs"),
        ("/etc/ssh/host_key$", "contains glob characters or dollar signs"),
    ],
)
def test_ssh_host_key_path_errors(path, error):
    result = ssh_host_key_path(path)
    assert result["error"] == f"host key path '{path}' {error}"
    spec = ssh_host_key_spec({"path": path, "type": "ed25519"}, KEY_TYPES)
    assert spec["path"] == result["path"] and spec["error"] == result["error"]
    assert spec["keygen_argv"] == []


def test_ssh_host_key_spec_pub_normalized():
    assert "ends with .pub" in ssh_host_key_spec({"path": "/etc/ssh/k.pub/", "type": "ed25519"}, KEY_TYPES)["error"]


@pytest.mark.parametrize(
    "host_key, key_types, error",
    [
        ({"type": "ecdsa"}, KEY_TYPES, "'/k' has invalid bits for ecdsa"),
        ({"type": "ecdsa", "bits": 512}, KEY_TYPES, "invalid bits for ecdsa"),
        ({"type": "rsa"}, KEY_TYPES, "invalid bits for rsa"),
        ({"type": "rsa", "bits": 512}, KEY_TYPES, "invalid bits for rsa"),
        ({"type": "rsa", "bits": 32768}, KEY_TYPES, "invalid bits for rsa"),
        ({"type": "rsa", "bits": "4096 "}, KEY_TYPES, "invalid bits for rsa"),
        ({"type": "rsa", "bits": "-4096"}, KEY_TYPES, "invalid bits for rsa"),
        ({"type": "rsa", "bits": "0x1000"}, KEY_TYPES, "invalid bits for rsa"),
        ({"type": "rsa", "bits": 4096.0}, KEY_TYPES, "invalid bits for rsa"),
        ({"type": "rsa", "bits": True}, KEY_TYPES, "invalid bits for rsa"),
        ({"type": "ed25519", "bits": ""}, KEY_TYPES, "invalid bits for ed25519"),
        ({"type": "ed25519", "bits": "0"}, KEY_TYPES, "invalid bits for ed25519"),
        ({"type": "ed25519", "bits": 256}, KEY_TYPES, "invalid bits for ed25519"),
        ({"type": "mldsa44-ed25519", "bits": 1}, KEY_TYPES, "invalid bits for mldsa44-ed25519"),
        ({"type": "mldsa44-ed25519"}, ["ssh-ed25519"], "type not supported by ssh: mldsa44-ed25519"),
        ({"type": "mldsa87-p384"}, KEY_TYPES, "type not supported by ssh"),
        ({"type": "ed25519-sk"}, KEY_TYPES, "type not supported by ssh"),
        ({"type": "ecdsa-sk", "bits": 256}, KEY_TYPES, "type not supported by ssh"),
        ({"type": "dsa"}, KEY_TYPES, "type not supported by ssh"),
        ({"type": "Ed25519"}, KEY_TYPES, "type not supported by ssh"),
        ({"type": "ssh-ed25519"}, KEY_TYPES, "type not supported by ssh"),
        ({"type": "ed25519", "path": "ssh_host_ed25519_key"}, KEY_TYPES, "'ssh_host_ed25519_key' is not absolute"),
        ({"type": "ed25519", "path": ""}, KEY_TYPES, "is not absolute"),
        ({"type": "ed25519", "path": "/etc/ssh/host key"}, KEY_TYPES, "contains whitespace, quotes or backslashes"),
        ({"type": "ed25519", "path": "/etc/ssh/host\tkey"}, KEY_TYPES, "contains whitespace"),
        ({"type": "ed25519", "path": "/etc/ssh/host\nkey"}, KEY_TYPES, "contains whitespace"),
        ({"type": "ed25519", "path": '/etc/ssh/"host"'}, KEY_TYPES, "contains whitespace, quotes"),
        ({"type": "ed25519", "path": "/etc/ssh/host'key"}, KEY_TYPES, "contains whitespace, quotes"),
        ({"type": "ed25519", "path": "/etc/ssh/host\\key"}, KEY_TYPES, "backslashes"),
        ({"type": "ed25519", "path": "/etc/ssh/host*"}, KEY_TYPES, "glob characters"),
        ({"type": "ed25519", "path": "/etc/ssh/host?"}, KEY_TYPES, "glob characters"),
        ({"type": "ed25519", "path": "/etc/ssh/host[1]"}, KEY_TYPES, "glob characters"),
        ({"type": "ed25519", "path": "/etc/ssh/host["}, KEY_TYPES, "glob characters"),
        ({"type": "ed25519", "path": "/etc/ssh/host]"}, KEY_TYPES, "glob characters"),
        ({"type": "ed25519", "path": "/etc/ssh/keys*/host"}, KEY_TYPES, "glob characters"),
        ({"type": "ed25519", "path": "/etc/ssh/ssh_host_ed25519_key.pub"}, KEY_TYPES, "ends with .pub"),
    ],
)
def test_ssh_host_key_spec_errors(host_key, key_types, error):
    spec = ssh_host_key_spec({"path": "/k"} | host_key, key_types)
    assert error in spec["error"]
    assert spec["type"] is None and spec["key_type"] is None and spec["keygen_argv"] == []


@pytest.mark.parametrize(
    "host_key, key_types",
    [
        ("/etc/ssh/ssh_host_ed25519_key", KEY_TYPES),
        (None, KEY_TYPES),
        ({"path": "/etc/ssh/ssh_host_ed25519_key"}, KEY_TYPES),
        ({"type": "ed25519"}, KEY_TYPES),
        ({"path": None, "type": "ed25519"}, KEY_TYPES),
        ({"path": "/etc/ssh/ssh_host_ed25519_key", "type": ["ed25519"]}, KEY_TYPES),
        ({"path": "/etc/ssh/ssh_host_ed25519_key", "type": "ed25519"}, None),
        ({"path": "/etc/ssh/ssh_host_ed25519_key", "type": "ed25519"}, "ssh-ed25519"),
        ({"path": "/etc/ssh/ssh_host_ed25519_key", "type": "ed25519"}, [None]),
    ],
)
def test_ssh_host_key_spec_value_errors(host_key, key_types):
    with pytest.raises(ValueError):
        ssh_host_key_spec(host_key, key_types)


@pytest.mark.parametrize(
    "parse",
    [ssh_public_key_parse, ssh_authorized_keys_parse, ssh_known_hosts_parse, ssh_algorithm_key_type, ssh_host_key_path],
)
@pytest.mark.parametrize("value", [None, 1, ["ssh-ed25519"]])
def test_value_errors(parse, value):
    with pytest.raises(ValueError):
        parse(value)


def test_template_authorized_keys(template):
    expression = """{{ keys | oszi.utils.ssh_authorized_keys_parse | rejectattr('error')
        | selectattr('cert_authority') | map(attribute='type') | list }}"""
    assert template(expression, keys=f"{ED25519}\ncert-authority {RSA3072}\nbroken") == ["ssh-rsa"]


def test_template_public_key(template):
    expression = "{{ (output | oszi.utils.ssh_public_key_parse)[attribute] }}"
    assert template(expression, output=f"{RSA3072} root@host\n", attribute="type") == "ssh-rsa"
    assert template(expression, output=f"{RSA3072} root@host\n", attribute="bits") == 3072
    assert template(expression, output="", attribute="error") == "missing key type"


def test_template_host_key_path(template):
    expression = "{{ paths | map('oszi.utils.ssh_host_key_path') | list }}"
    assert template(expression, paths=["//etc/ssh/./host_key", "/etc/ssh/host_key.pub/."]) == [
        {"path": "/etc/ssh/host_key", "error": None},
        {"path": "/etc/ssh/host_key.pub", "error": "host key path '/etc/ssh/host_key.pub/.' ends with .pub"},
    ]


def test_template_host_key_spec(template):
    expression = "{{ (host_key | oszi.utils.ssh_host_key_spec(key_types)).keygen_argv }}"
    host_key = {"path": "/etc/ssh/ssh_host_ecdsa_384_key", "type": "ecdsa", "bits": 384}
    assert template(expression, host_key=host_key, key_types=KEY_TYPES) == [
        "-t",
        "ecdsa",
        "-b",
        "384",
    ]


def test_template_algorithm_key_type(template):
    expression = "{{ algorithms | map('oszi.utils.ssh_algorithm_key_type') | unique | list }}"
    assert template(expression, algorithms=["rsa-sha2-512", "rsa-sha2-256", "ssh-ed25519"]) == [
        "ssh-rsa",
        "ssh-ed25519",
    ]


def test_template_error(template):
    with pytest.raises(AnsibleError):
        template("{{ '/etc/ssh/ssh_host_ed25519_key' | oszi.utils.ssh_host_key_spec([]) }}")
