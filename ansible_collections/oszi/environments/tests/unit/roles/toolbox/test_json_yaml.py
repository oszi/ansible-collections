# pylint: disable=line-too-long,missing-function-docstring,missing-module-docstring
import pytest

JSON, YAML = '{"a": [1]}', "a:\n- 1\n"


@pytest.mark.parametrize("script, stdin, stdout", [("json2yaml", JSON, YAML), ("yaml2json", YAML, JSON)])
def test_stdin_to_stdout(run_python_script, script, stdin, stdout):
    result = run_python_script(script, stdin=stdin)
    assert result.returncode == 0, result.stderr
    assert result.stdout == stdout

    result = run_python_script(script, "-", "-", stdin=stdin)
    assert result.returncode == 0, result.stderr
    assert result.stdout == stdout


def test_files(run_python_script, tmp_path):
    (tmp_path / "in.json").write_text(JSON, encoding="utf-8")
    result = run_python_script("json2yaml", str(tmp_path / "in.json"), str(tmp_path / "out.yml"))
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "out.yml").read_text(encoding="utf-8") == YAML

    result = run_python_script("yaml2json", str(tmp_path / "out.yml"))
    assert result.returncode == 0, result.stderr
    assert result.stdout == JSON
