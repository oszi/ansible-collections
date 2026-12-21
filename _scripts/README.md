# \_scripts

Scripts to facilitate ansible deployments and source control.

* **[ansible-ssh](../ansible_collections/oszi/environments/roles/toolbox/files/bin/ansible-ssh)**
  `[--help] [SSH_ARGS ...] [host [command ...]]`  
  SSH into a host in an ansible inventory with all configured arguments.
* **[ansible-vault-id-client](../ansible_collections/oszi/environments/roles/toolbox/files/bin/ansible-vault-id-client)**
  `[--check|--create] [--vault-id=VAULT_ID]`  
  Script to use as "vault id" for GnuPG or Sequoia encrypted vault passwords;  
  the tool can be named by `ANSIBLE_VAULT_OPENPGP=gpg|sq`.
* **[galaxy-release.sh](galaxy-release.sh)** `major|minor|patch`  
  Update the galaxy versions and git tag a new release.
* **[galaxy-tags.py](galaxy-tags.py)** `[--json] [-t TAG1,TAG2]`  
  List ansible roles grouped by galaxy tags.
* **[git-init.sh](git-init.sh)**  
  Initialize git hooks and git submodules after cloning.
* **[git-pre-commit.sh](git-pre-commit.sh)**  
  Pre-commit hook to protect sensitive files.
* **[git-reset.sh](git-reset.sh)** `[-f|--force] [[REMOTE(origin)] BRANCH(master)]`  
  Verify and reset the repository to a remote branch.
* **[git-verify.sh](git-verify.sh)** `[GIT REFS ...]`  
  Verify the signatures of all or the specified git branches and tags.
* **[run-tests.sh](run-tests.sh)** `[-h|--help] [--workers N] [--all | TEST [ '[' TEST_ARGS ... ']' ] ...]`  
  Run test scripts in [\_scripts/tests](tests); see the [README.md](tests/README.md).
* **[\_ansible.mk](_ansible.mk)** `localhost workstation update versions ... playbooks/* oszi.*`  
  `[ANSIBLE_VERBOSE=y] [ANSIBLE_CHECK=y] [ANSIBLE_LIMIT=HOST] [ANSIBLE_TAGS=TAG1,TAG2] ...`  
  Makefile fragment for a common ansible interface. See the [examples](../examples).
* **[\_scripts.mk](_scripts.mk)** `update-collections tests reset clean verify`  
  `[COLLECTIONS=path] [SCRIPTS=path] [VENV=path]`  
  Makefile fragment for venv activation and scripts integration.  
  A venv can be created in the collections repository for development and testing.

If collections is a git submodule, symlink what you need in a \_scripts directory.  
All scripts (except galaxy\*) support parent repositories.
