# Examples

The example [inventory](inventory) directory targets localhost in the workstations group.
It showcases common role configurations for workstations and containerhosts.

The workstation playbook already includes the containerhost and toolbox *roles*,
but we can also target workstation hosts via the containerhost and toolbox *playbooks*,
by making workstations part of the containerhosts and toolbox *groups*.

* Copy and adapt `activate` and `ansible.cfg` to your requirements.
* See the [\_scripts](../_scripts) for utilities and integrations.

## Run some playbooks

```bash
# cd examples
ansible-playbook --list-tags oszi.environments.workstation
ansible-playbook -K --check --diff oszi.environments.workstation
make workstation ANSIBLE_TAGS=shell,dotfiles
```

```bash
ansible-playbook --list-tags oszi.environments.update
ansible-playbook -K oszi.environments.update
make update
```

## Use ansible-vault-id-client with ansible-vault

```bash
# Interactively store a GnuPG or Sequoia encrypted password
# export ANSIBLE_VAULT_OPENPGP=gpg|sq
../_scripts/ansible-vault-id-client --create --vault-id=inventory/example

# Use it with environment variables...
export ANSIBLE_VAULT_IDENTITY_LIST="$(../_scripts/ansible-vault-id-client --check --vault-id=inventory/example)"
ansible-vault create inventory/group_vars/workstations/vault.yml

# Or with the CLI arguments
ansible-vault view --vault-id=inventory/example@../_scripts/ansible-vault-id-client \
  inventory/group_vars/workstations/vault.yml
```
