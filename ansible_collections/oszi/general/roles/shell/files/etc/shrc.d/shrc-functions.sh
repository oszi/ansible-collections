# shellcheck shell=sh

if command -v python3 >/dev/null 2>&1; then
    py() {
        if python3 -c "import importlib.util, sys; \
sys.exit(int(importlib.util.find_spec('IPython') is None))" >/dev/null 2>&1; then
            python3 -m IPython "$@"
        else
            python3 "$@"
        fi
    }
fi

if command -v sort >/dev/null 2>&1; then
    _sort_u_file() {
        if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then
            echo 'Usage: sort-u-file <file>' >&2
            return 2
        fi

        sort -u -o "$1" -- "$1"
    }

    alias sort-u-file='_sort_u_file'
fi

_answer_yes() {
    printf '# %s [y/N]' "${1:-Answer yes}" >&2
    read -r answer
    printf '%s' "$answer" | grep -iq '^Y'
}

if command -v find >/dev/null 2>&1; then
    _find_latest() {
        find "$@" -type f -printf '%T@\0%p\0' \
            | awk '{if($0>max){max=$0;getline last} else getline} END{print last}' RS='\0'
    }

    alias find-latest='_find_latest'

    _FIND_ENCRYPTED_REGEX='.*\.\(aes\|age\|asc\|gpg\|enc\|encrypted\|kdbx?\)$'

    _find_not_encrypted() {
        find "$@" -type f -not -iregex "$_FIND_ENCRYPTED_REGEX"
    }

    alias find-not-encrypted='_find_not_encrypted'

    _find_encrypted() {
        find "$@" -type f -iregex "$_FIND_ENCRYPTED_REGEX"
    }

    alias find-encrypted='_find_encrypted'
fi

if command -v gpg-connect-agent >/dev/null 2>&1; then
    _gpg_reload_agent() {
        gpg-connect-agent reloadagent /bye
        gpg-connect-agent updatestartuptty /bye
    }

    alias gpg-reload-agent='_gpg_reload_agent'
fi
