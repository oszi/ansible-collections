#!/bin/bash
# Compatibility shim: activate a venv and run the tests runner, _scripts/tests/__main__.py
# You may symlink or copy this file into a parent repository - e.g. inventory.
# shellcheck disable=SC1091 # not following input sources
set -euo pipefail

# The project directory like testlib.chdir_project; the current directory is kept for relative path arguments.
project="$(git rev-parse --show-toplevel)"
if [[ ! -e "${project}/ansible.cfg" && -d "${project}/ansible" ]]; then
    project="${project}/ansible"  # (e.g. in a submodule)
fi
project_collections="${project}/collections"

if [[ -z "${VIRTUAL_ENV-}" ]]; then
    if [[ -d "${project}/venv" ]]; then
        . "${project}/venv/bin/activate"
    elif [[ -d "${project_collections}/venv" ]]; then
        . "${project_collections}/venv/bin/activate"
    fi
fi

tests_dir="${project}/_scripts/tests"
if [[ ! -f "${tests_dir}/__main__.py" ]]; then
    tests_dir="${project_collections}/_scripts/tests"
    if [[ ! -f "${tests_dir}/__main__.py" ]]; then
        echo "run-tests: _scripts/tests/__main__.py not found!" >&2
        exit 127
    fi
fi

# Support read-only environments.
export PYTHONDONTWRITEBYTECODE=1
exec python3 "$tests_dir" "$@"
