# pylint: disable=missing-class-docstring,missing-function-docstring,missing-module-docstring,line-too-long
import binascii
import re
from base64 import b64decode
from typing import Any, Dict, List, Optional

# Do not use path functions that use the filesystem, filters run on the ansible controller.
from posixpath import isabs, normpath

# Parsers for OpenSSH public keys, authorized_keys and known_hosts lines, close to the parsing rules of sshd and ssh.
# They catch editing mistakes such as missing fields, truncated or joined keys and misspelled options; the key data
# is decoded, but not checked cryptographically. Malformed input is reported in the "error" field of the results;
# only invalid arguments raise ValueError.

BLANKS = " \t"
BLANKS_RE = re.compile(r"[ \t]+")

# Certificates also hold fixed-size integers, so only their leading length-prefixed fields are read.
CERT_RE = re.compile(r"-cert(?:-v01@openssh\.com)?$")

# A key type followed by key data in a comment, as left by joined lines.
JOINED_KEY_RE = re.compile(r"(?:^|[ \t])[a-z][a-z0-9@._+-]*[ \t]+AAAA[A-Za-z0-9+/]{16,}")

# authorized_keys options end at the first blank outside double quotes; names are case-insensitive.
# Within values, \" is an escaped quote and never closes the value; other backslashes are literal, like sshd.
QUOTED_VALUE = r'(?:\\"|\\(?!")|[^"\\])*'
OPTIONS_RE = re.compile(rf'(?:"{QUOTED_VALUE}"|[^ \t"])+')
OPTION_RE = re.compile(rf'([^,="]+)(?:="({QUOTED_VALUE})")?(?:,|$)')

NEGATABLE_FLAG_OPTIONS = (
    "port-forwarding",
    "agent-forwarding",
    "x11-forwarding",
    "touch-required",
    "verify-required",
    "pty",
    "user-rc",
)

FLAG_OPTIONS = {
    "restrict",
    "cert-authority",
    *NEGATABLE_FLAG_OPTIONS,
    *("no-" + flag for flag in NEGATABLE_FLAG_OPTIONS),
}

VALUE_OPTIONS = {"command", "principals", "from", "expiry-time", "environment", "permitopen", "permitlisten", "tunnel"}
KNOWN_HOSTS_MARKERS = ("@cert-authority", "@revoked")

# Hashed host names are "|1|" followed by the base64 salt and hash of 20 bytes each.
HASHED_HOST_RE = re.compile(r"\|1\|[A-Za-z0-9+/]{27}=\|[A-Za-z0-9+/]{27}=")

# command expands environment variables in arguments and paths; creates and removes also expand glob patterns.
HOST_KEY_PATH_EXPANSION_RE = re.compile(r"[$*?\[\]]")
# sshd_config takes blanks, quotes and backslashes as syntax.
HOST_KEY_PATH_UNSAFE_RE = re.compile(r"[\s\"'\\]")

# Host key types are ssh-keygen types; other types than these are "ssh-<type>" public key types.
HOST_KEY_CLASSICAL_TYPES = {"ed25519": "ssh-ed25519", "rsa": "ssh-rsa", "ecdsa": "ecdsa-sha2-nistp{bits}"}

ECDSA_BITS_RE = re.compile(r"-nistp([0-9]+)")


class _ParseError(Exception):
    pass


def _key_error(error: str) -> Dict[str, Any]:
    return {"type": None, "bits": None, "comment": None, "error": error}


def _key_fields(data: bytes, limit: Optional[int] = None) -> List[bytes]:
    fields: List[bytes] = []
    while data and len(fields) != limit:
        size = int.from_bytes(data[:4], "big")
        if len(data) < 4 + size:
            raise _ParseError("key data is truncated")
        fields.append(data[4 : 4 + size])
        data = data[4 + size :]
    return fields


def _key_bits(key_type: str, fields: List[bytes]) -> Optional[int]:
    # The RSA modulus or ECDSA curve size.
    if key_type == "ssh-rsa":
        if len(fields) < 3:
            raise _ParseError("key data is truncated")
        return int.from_bytes(fields[2], "big").bit_length()
    if (curve := ECDSA_BITS_RE.search(key_type)) is not None:
        return int(curve.group(1))
    return None


def _parse_key(value: str) -> Dict[str, Any]:
    key_type, key_data, comment = (BLANKS_RE.split(value.strip(BLANKS), maxsplit=2) + ["", ""])[:3]
    try:
        if not key_type or key_type.startswith("AAAA"):
            raise _ParseError("missing key type")
        if not key_data:
            raise _ParseError("missing key data")
        try:
            fields = _key_fields(b64decode(key_data, validate=True), 2 if CERT_RE.search(key_type) else None)
        except binascii.Error as err:
            raise _ParseError("key data is truncated or not valid base64") from err

        # Only one field after the type is required; type-specific fields are not checked, so key data cut at a
        # field boundary passes, e.g. ECDSA without its public point. sshd rejects such keys, edits do not cause them.
        if len(fields) < 2:
            raise _ParseError("key data is truncated")
        if fields[0] != key_type.encode():
            raise _ParseError(
                f"key type '{key_type}' does not match the key data of type '{fields[0].decode(errors='replace')}'"
            )
        if JOINED_KEY_RE.search(comment):
            raise _ParseError("comment contains another key; put each key on its own line")
        bits = _key_bits(key_type, fields)
    except _ParseError as err:
        return _key_error(str(err))
    return {"type": key_type, "bits": bits, "comment": comment, "error": None}


def ssh_public_key_parse(value: str) -> Dict[str, Any]:
    if not isinstance(value, str):
        raise ValueError("ssh_public_key_parse: 'value' is not a string")
    return _parse_key(value)


def _parse_options(options: str) -> List[Dict[str, Any]]:
    result = []
    pos = 0
    while pos < len(options):
        if (option := OPTION_RE.match(options, pos)) is None:
            raise _ParseError(f"malformed options '{options[pos:]}'")
        name, value = option.group(1).lower(), option.group(2)
        if name not in (FLAG_OPTIONS if value is None else VALUE_OPTIONS):
            raise _ParseError(f"unknown or malformed option '{option.group(1)}'")
        result.append({"name": name, "value": None if value is None else value.replace('\\"', '"')})
        pos = option.end()
    return result


def _parse_authorized_key_line(line: str) -> Dict[str, Any]:
    entry: Dict[str, Any] = {"line": line, "options": [], "cert_authority": False}
    fields = BLANKS_RE.split(line, maxsplit=2)

    # Key data in the second field means there are no options, unless the first field has option syntax,
    # whose quoted values may contain blanks.
    if len(fields) > 1 and fields[1].startswith("AAAA") and not set(fields[0]) & set(',="'):
        return entry | _parse_key(line)

    options = OPTIONS_RE.match(line)
    end = options.end() if options is not None else 0
    try:
        entry["options"] = _parse_options(line[:end])
    except _ParseError as err:
        return entry | _key_error(str(err))
    entry["cert_authority"] = any(option["name"] == "cert-authority" for option in entry["options"])
    return entry | _parse_key(line[end:])


def _parse_known_hosts_line(line: str) -> Dict[str, Any]:
    entry: Dict[str, Any] = {"line": line, "marker": None, "hosts": []}
    hosts, key = (BLANKS_RE.split(line, maxsplit=1) + [""])[:2]
    if hosts.startswith("@"):
        entry["marker"] = hosts
        hosts, key = (BLANKS_RE.split(key, maxsplit=1) + [""])[:2]

    if entry["marker"] not in (None, *KNOWN_HOSTS_MARKERS):
        error = f"unknown marker '{entry['marker']}'"
    elif not hosts or hosts.startswith("@") or key.startswith("AAAA"):
        error = "missing host patterns"
    elif hosts.startswith("|") and HASHED_HOST_RE.fullmatch(hosts) is None:
        error = "invalid hashed host name"
    elif "" in hosts.split(","):
        error = "empty host pattern"
    else:
        return entry | {"hosts": hosts.split(",")} | _parse_key(key)
    return entry | _key_error(error)


def _parse_lines(value: str, parse_line) -> List[Dict[str, Any]]:
    # Blank lines and comments are skipped, like sshd and ssh do.
    lines = (line.strip(BLANKS) for line in value.splitlines())
    return [parse_line(line) for line in lines if line and not line.startswith("#")]


def ssh_authorized_keys_parse(value: str) -> List[Dict[str, Any]]:
    if not isinstance(value, str):
        raise ValueError("ssh_authorized_keys_parse: 'value' is not a string")
    return _parse_lines(value, _parse_authorized_key_line)


def ssh_known_hosts_parse(value: str) -> List[Dict[str, Any]]:
    if not isinstance(value, str):
        raise ValueError("ssh_known_hosts_parse: 'value' is not a string")
    return _parse_lines(value, _parse_known_hosts_line)


def ssh_algorithm_key_type(algorithm: str) -> str:
    # Signature algorithms name the key type that makes them: RSA SHA-2 and WebAuthn signatures; others are key types.
    if not isinstance(algorithm, str):
        raise ValueError("ssh_algorithm_key_type: 'algorithm' is not a string")
    key_type = algorithm.removeprefix("webauthn-") if algorithm.startswith("webauthn-sk-") else algorithm
    return re.sub(r"^rsa-sha2-(?:256|512)(?=$|-cert-v01@openssh\.com$)", "ssh-rsa", key_type)


def ssh_host_key_path(path: str) -> Dict[str, Optional[str]]:
    if not isinstance(path, str):
        raise ValueError("ssh_host_key_path: 'path' is not a string")

    # Lexically normalized, so duplicates are found; normpath keeps a leading "//", which is "/" on Linux.
    norm_path = "/" + normpath(path).lstrip("/") if isabs(path) else path
    error = None
    if not isabs(path):
        error = f"host key path '{path}' is not absolute"
    elif HOST_KEY_PATH_EXPANSION_RE.search(norm_path):
        error = f"host key path '{path}' contains glob characters or dollar signs"
    elif norm_path.endswith(".pub"):
        # Generation and removal append .pub to the private key path.
        error = f"host key path '{path}' ends with .pub"
    return {"path": norm_path, "error": error}


def _host_key_bits(bits: Any) -> Any:
    # Role argument validation checks but does not convert the value, so digit strings arrive as strings.
    return int(bits) if isinstance(bits, str) and re.fullmatch(r"[0-9]+", bits) else bits


def _host_key_bits_valid(keygen_type: str, bits: Any) -> bool:
    if bits is not None and (not isinstance(bits, int) or isinstance(bits, bool)):
        return False
    if keygen_type == "rsa":
        return bits is not None and 1024 <= bits <= 16384  # ssh-keygen limits.
    if keygen_type == "ecdsa":
        return bits in (256, 384, 521)
    return bits is None


def ssh_host_key_spec(key: Dict[str, Any], key_types: List[str]) -> Dict[str, Any]:
    if not isinstance(key, dict) or not isinstance(key.get("path"), str) or not isinstance(key.get("type"), str):
        raise ValueError("ssh_host_key_spec: 'key' is not a dict with 'path' and 'type' strings")
    if not isinstance(key_types, list) or not all(isinstance(key_type, str) for key_type in key_types):
        raise ValueError("ssh_host_key_spec: 'key_types' is not a list of strings")

    path, keygen_type, bits = key["path"], key["type"], _host_key_bits(key.get("bits"))
    spec: Dict[str, Any] = {
        **ssh_host_key_path(path),
        "type": None,
        "bits": None,
        "key_type": None,
        "keygen_argv": [],
    }
    if spec["error"]:
        return spec

    # Other types, such as ML-DSA, are known only when ssh supports them.
    key_type = HOST_KEY_CLASSICAL_TYPES.get(keygen_type, f"ssh-{keygen_type}")
    if HOST_KEY_PATH_UNSAFE_RE.search(spec["path"]):
        spec["error"] = f"host key path '{path}' contains whitespace, quotes or backslashes"
    elif keygen_type not in HOST_KEY_CLASSICAL_TYPES and key_type not in key_types:
        spec["error"] = f"host key '{path}' has a type not supported by ssh: {keygen_type}"
    elif not _host_key_bits_valid(keygen_type, bits):
        spec["error"] = (
            f"host key '{path}' has invalid bits for {keygen_type}: "
            "RSA needs 1024 to 16384 bits, ECDSA 256, 384 or 521 bits, other types no bits"
        )
    else:
        spec.update(
            type=keygen_type,
            bits=bits,
            key_type=key_type.format(bits=bits),
            keygen_argv=["-t", keygen_type] + (["-b", str(bits)] if bits else []),
        )
    return spec


# pylint: disable=too-few-public-methods
class FilterModule:
    def filters(self):
        return {
            "ssh_public_key_parse": ssh_public_key_parse,
            "ssh_authorized_keys_parse": ssh_authorized_keys_parse,
            "ssh_known_hosts_parse": ssh_known_hosts_parse,
            "ssh_algorithm_key_type": ssh_algorithm_key_type,
            "ssh_host_key_path": ssh_host_key_path,
            "ssh_host_key_spec": ssh_host_key_spec,
        }
