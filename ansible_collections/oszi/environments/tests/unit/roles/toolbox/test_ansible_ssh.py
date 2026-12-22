# pylint: disable=missing-function-docstring,missing-module-docstring


def test_help(run_python_script):
    result = run_python_script("ansible-ssh", "--help")
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("usage: ansible-ssh")
