# pylint: disable=line-too-long,missing-module-docstring
import os

# Throwaway repositories must never resolve to the caller's repository, e.g. when run from a git hook.
for key in [key for key in os.environ if key.startswith("GIT_")]:
    del os.environ[key]

# Apply to every Git subprocess, including those spawned by testlib and shell scripts.
# core.excludesFile also disables Git's default XDG ignore file.
os.environ.update(
    {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.excludesFile",
        "GIT_CONFIG_VALUE_0": os.devnull,
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
)

# testlib.console evaluates these on import; assertions match uncolored output without debug lines.
os.environ.update({"TESTLIB_COLORS_ENABLED": "False", "TESTLIB_DEBUG": "False"})
