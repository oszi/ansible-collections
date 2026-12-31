# Ansible Collection - oszi.utils

Ansible collection for ansible plugins and utility roles.

## Collection Rules

* All custom [filter](plugins/filter) and [lookup](plugins/lookup) plugins are in the utils collection.
* Plugins must have pytest unit tests in [tests/unit/plugins](tests/unit/plugins) and pass `_scripts/tests/ansible-test.py`.
* Molecule framework playbooks and base config also belong here; see [MOLECULE.md](../../../_scripts/tests/MOLECULE.md).
* Utility playbooks target **all** hosts or the ansible controller and do not alter hosts.
* Utility roles mainly target the ansible controller and do not alter hosts.

## Filter examples

**Nested dict to list pattern** - Combine multiple dicts into a nested dict before making a list:
```yaml
podman_quadlets_list: "{{ {} | oszi.utils.update_nested_dict(podman_quadlets, 'quadlet')
  | oszi.utils.update_nested_dict(podman_quadlets_copy_files, 'files')
  | oszi.utils.nested_dict_to_list('name') }}"  # key_attribute:name = dict key
```

**Login users** - Select login users from a list of users for ansible.builtin.user:
```yaml
gnome_users: "{{ users_list | default([]) | oszi.utils.login_users_list
  | map(attribute='name') | reject('equalto', 'root') | list }}"
```

**Shell-quoted tilde path** - Quote a path while keeping a leading `~` expandable, e.g. `~/'path'`:

```yaml
rolename_tilde_path: "{{ '"$HOME/.config"' | oszi.utils.home_var_to_quoted_tilde_path }}"
rolename_tilde_path: "{{ '~/.config' | oszi.utils.quote_tilde_path }}"
```

**SSH keys** - Parse public keys, authorized_keys and known_hosts lines like sshd, with an `error` per line:

```yaml
_host_key_argv: "{{ ({'path': '/etc/ssh/ssh_host_ecdsa_384_key', 'type': 'ecdsa', 'bits': 384}
  | oszi.utils.ssh_host_key_spec(ansible_facts.ssh_algorithms['key-plain'])).keygen_argv }}"
_rsa_key_bits: "{{ ssh_authorized_keys.alice | oszi.utils.ssh_authorized_keys_parse
  | rejectattr('error') | selectattr('type', 'equalto', 'ssh-rsa') | map(attribute='bits') }}"
_malformed_lines: "{{ ssh_authorized_keys.alice | oszi.utils.ssh_authorized_keys_parse
  | selectattr('error') | map(attribute='line') }}"
_host_key_norm_path: "{{ ('/etc/ssh/./host_key' | oszi.utils.ssh_host_key_path).path }}"
```

## Lookup examples

**Escape paths in systemd template units**

```yaml
podman_kube_service: "{{ lookup('oszi.utils.systemd_escape', podman_kube_spec_path,
  template=podman_kube_template_service) }}"
```

## Utility role examples

Use **facts** and **assert** as dependencies in `meta/main.yml`:

```yaml
dependencies:
  - role: oszi.utils.facts  # default facts, deduplicated
  - role: oszi.utils.facts
    vars:
      facts_subset: [network]
  - role: oszi.utils.assert  # only in oszi.environments.baselinux
    vars:
      assert_task_msg: "Assert root privileges"
      assert_that:
        - "ansible_facts.user_uid | int == 0"
```
