"""Test rendered preferences against isolated APT metadata, without installing packages."""

# pylint: disable=line-too-long,missing-function-docstring
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory


def run(argv, env):
    return subprocess.run(argv, env=env, check=True, capture_output=True, text=True).stdout


def package(name, version, architecture):
    return (
        f"Package: {name}\nVersion: {version}\nArchitecture: {architecture}\n"
        "Maintainer: Test <test@example.invalid>\nDescription: APT candidate fixture\n\n"
    )


def release_layouts(distribution, codename):
    """Mirror the real archives as (dist, Suite, Codename) for the normal and the backports suite.

    Debian aliases Suite and names the pocket in Codename (stable-backports / trixie-backports),
    Ubuntu names the pocket in Suite and keeps the release codename (noble-backports / noble).
    """
    pocket = f"{codename}-backports"
    if distribution == "Debian":
        return (codename, "stable", codename), (pocket, "stable-backports", pocket)
    return (codename, codename, codename), (pocket, pocket, codename)


def write_archive(root, layout, version, architecture, backports=False):
    dist, suite, codename = layout
    archive = root / "archive" / "dists" / dist
    packages = archive / "main" / f"binary-{architecture}" / "Packages"
    packages.parent.mkdir(parents=True)
    names = ["openssh-client", "unrelated-package"] if version else []
    packages.write_text("".join(package(name, version, architecture) for name in names))
    release = (
        f"Origin: Policy fixture\nLabel: Policy fixture\nSuite: {suite}\nCodename: {codename}\n"
        f"Architectures: {architecture}\nComponents: main\n"
    )
    if backports:
        release += "NotAutomatic: yes\nButAutomaticUpgrades: yes\n"
    (archive / "Release").write_text(release)


def verify_case(preferences, layouts, architecture, versions):  # pylint: disable=too-many-locals
    normal, backport, installed, expected = versions
    normal_layout, backports_layout = layouts
    with TemporaryDirectory(prefix="molecule-apt-policy-") as temporary:
        root = Path(temporary)
        for directory in (
            "etc/apt/preferences.d",
            "etc/apt/sources.list.d",
            "var/lib/apt/lists/partial",
            "var/cache/apt",
        ):
            (root / directory).mkdir(parents=True)
        (root / "etc/apt/preferences.d/backports").write_text(preferences)
        status = ""
        if installed:
            status = package("openssh-client", installed, architecture).replace(
                "Package: openssh-client\n", "Package: openssh-client\nStatus: install ok installed\n"
            )
        (root / "status").write_text(status)
        config = root / "apt.conf"
        config.write_text(
            f'Dir "{root}";\nDir::State::status "{root}/status";\n'
            f'APT::Architecture "{architecture}";\nAPT::Architectures {{ "{architecture}"; }};\n'
            'Acquire::Languages "none";\nAPT::Sandbox::User "root";\n'
        )
        env = dict(os.environ, APT_CONFIG=str(config))
        write_archive(root, normal_layout, normal, architecture)
        write_archive(root, backports_layout, backport, architecture, backports=True)
        # Only the generated file: URIs are trusted, inside the isolated APT configuration.
        (root / "etc/apt/sources.list").write_text(
            f"deb [trusted=yes] file:{root}/archive {normal_layout[0]} main\n"
            f"deb [trusted=yes] file:{root}/archive {backports_layout[0]} main\n"
        )
        run(["apt-get", "update"], env)
        selected = run(["apt-cache", "policy", "openssh-client"], env)
        unrelated = run(["apt-cache", "policy", "unrelated-package"], env)
        assert re.search(rf"Candidate: {re.escape(expected)}\s", selected), selected
        assert re.search(rf"Candidate: {re.escape(normal)}\s", unrelated), unrelated
        if backport:
            assert re.search(rf"(?:\*\*\* )?{re.escape(backport)} 500\s", selected), selected
            assert re.search(rf"{re.escape(backport)} 100\s", unrelated), unrelated


def main():
    preferences_path, distribution, codename = sys.argv[1:4]
    preferences = Path(preferences_path).read_text(encoding="utf-8")
    layouts = release_layouts(distribution, codename)
    architecture = run(["dpkg", "--print-architecture"], os.environ).strip()
    for versions in (
        ("1.0", "2.0", None, "2.0"),
        ("1.0", None, None, "1.0"),
        ("3.0", "2.0", None, "3.0"),
        ("1.0", "2.0", "4.0", "4.0"),
    ):
        verify_case(preferences, layouts, architecture, versions)
    print("APT candidate and priority checks passed")


if __name__ == "__main__":
    main()
