# Configure your development host

## Inventory and shared defaults

Put settings for every server under `development.vars`. Put exceptions under the server's entry in `development.hosts`. A host setting takes priority over a group setting or [role default](../roles/dev_host/defaults/main.yml). Lists replace the entire default list.

### GitHub Actions

Edit the [development inventory](../inventories/development/hosts.yml). Name each server `user@hostname`, such as `dev@dev.alx4j.com`. For an alias, add `ansible_host` with the actual address. In **Deploy VPS**, enter just the address or alias and use the matching development account. [Add another server](github-deployment.md#add-another-server)

For SSH, the workflow uses the first available value from the form's `ssh_port`, the server's `ansible_port`, the `ANSIBLE_SSH_PORT` environment variable or port 22. It uses that port for both SSH and the firewall rule. A form override lasts one run. Choose a port where SSH already listens.

### Local Ansible

Copy the [example inventory](../inventories/example/hosts.yml) to the ignored `inventories/local/hosts.yml`. Replace the address and supply at least one approved **public** key. Keep passwords, password hashes and private keys out of inventory.

```yaml
all:
  children:
    development:
      vars:
        sudo_user: dev
        dev_host_authorized_keys:
          - "ssh-ed25519 REPLACE_WITH_YOUR_PUBLIC_KEY workstation"
      hosts:
        dev01:
          ansible_host: 192.0.2.10
          ansible_port: 2222
          dev_host_ssh_port: 2222
          dev_host_projects_dir: code
```

This example assumes SSH already listens on port 2222. For the standard port 22, omit both port settings. [Run locally](development.md#bootstrap-and-apply)

## Sudo authentication

Keep provider rescue access available. **Passwordless sudo gives anyone who controls the development account full root access.**

| Task | What to set |
| --- | --- |
| Create the account with Actions | Omit `SUDO_PASSWORD` for passwordless sudo. For password-based sudo, set this secret in `development` before the first run. Use a different password from the [temporary administrator password](github-deployment.md#run-deploy-vps). |
| Create the account locally | Supply a SHA-512 crypt or yescrypt hash through `SUDO_PASSWORD_HASH` from your secret manager. Keep it out of command arguments and shell history. For passwordless sudo, set `dev_host_passwordless_sudo: true`. |
| Update a server with password-based sudo | Use the account's existing password in `SUDO_PASSWORD` for Actions or enter it at the `--ask-become-pass` prompt locally. |

Ansible sets a Linux password only when it creates the account. Changing `SUDO_PASSWORD` later leaves the existing password and managed passwordless sudo rule in place. Set and test the account's Linux password before removing passwordless sudo.

## Common host overrides

| Task | Setting |
| --- | --- |
| Choose accounts for local runs | `sudo_user` sets the development user. `dev_host_bootstrap_user` selects the initial administrator, usually `root`. |
| Enable the firewall | Set `dev_host_enable_firewall: true`. For local runs, match `dev_host_ssh_port` to `ansible_port`. |
| Allow unattended upgrades to reboot | Set `dev_host_automatic_reboot: true`. The default is `false`. |
| Change the [projects folder](#projects-directory) | Set `dev_host_projects_dir` for one host or `PROJECTS_DIR` for the deployment. |
| Keep a tool at one release | Set its version under that host. [Hold or roll back a tool](updates.md#hold-or-roll-back-a-tool-on-one-vps) |
| Supply a Codex config | Set `dev_host_codex_config_source` to create the file only if missing. |
| Supply your own Codex instructions | Disable `agent_toolkit_manage_instructions` and set `dev_host_codex_instructions_source`. [Toolkit settings](agent-toolkit.md#inventory-settings) |

For Codex files, use absolute paths in the controller's ignored `private/` directory. A GitHub runner needs its own copies. Ansible applies private permissions and hides contents and diffs.

## Managed state and ownership

- **SSH** — Before disabling password login, Ansible checks a new development-user key login and sudo. It preserves unrelated keys and groups. By default, `00-hardening.conf` disables root, password and keyboard-interactive SSH login. Ansible checks global settings with `sshd -T` and tests a new login after reloading a changed policy. Review any existing `Match` rules separately.
- **Updates and firewall** — Daily APT timers use the distribution's unattended upgrade policy. Ansible manages `20auto-upgrades`, `52ansible-unattended-upgrades` and a Mosh rule for UDP ports 60000–61000. Enabling UFW is optional.
- **Account and services** — Ansible manages the optional `90-<user>-ansible` sudoers rule, clears `/etc/motd`, enables user lingering and starts the managed `moshi-hook.service`.

## Projects directory

Set `PROJECTS_DIR` in GitHub's `development` environment to a folder name such as `code`. Blank uses `projects`. Use letters, digits, underscores, hyphens and dots, with no leading dot. The folder must be a real directory inside the user's home. Ansible creates it with mode `0700`.

On the VPS, `cd "$PROJECTS_DIR"` opens the full path. Changing the name leaves the old folder and sync state in place. [Choose projects and recover older archives](work-repositories.md)

## Java selection

SDKMAN installs Gradle and the newest Zulu 25 LTS build by default. jenv selects Java and sets `JAVA_HOME`. In a project checkout, run these commands to choose the managed JDK.

```bash
jenv versions
jenv local zulu-25
java -version
```

`jenv local` writes `.java-version` for this directory and its children. Projects using `zulu-25` follow updates to that alias. Ansible keeps existing project files and other registered JDKs. SDKMAN project switching stays off.

For another major version, set `dev_host_java_version` to the full Zulu identifier from `sdk list java` and choose a matching `dev_host_jenv_java_alias`. Restart services that need the new JDK.

## Go, Rust, and command lookup

Open a new Bash session after deployment. To load the same tools in an existing shell or a Bash script, run the following.

```bash
source "$HOME/.config/dev-environment/environment.sh"
go version
rustc --version
cargo --version
```

- Go uses `~/.local/share/go/current`. With `GOTOOLCHAIN=local`, Go uses that compiler even if a project requests a newer one. The build may then require a Go update.
- Rustup installs Rust, Cargo and the standard library. Project overrides such as `rust-toolchain.toml` still apply.
- Bash includes `~/go/bin` and `~/.cargo/bin` on PATH. Noninteractive SSH also includes `~/.local/bin` so Moshi can find Herdr. Give services and scheduled jobs an explicit environment.

### Keep Moshi sessions associated with their terminals

In interactive Bash, `codex` and `codex resume` use `--no-daemon` so Moshi can associate them with the right terminal. Use `command codex` for the shared server. [Using Herdr with Moshi](herdr.md)

## Account onboarding

After deployment, follow [first login](first-login.md) or go straight to a task.

- <a name="authorize-clickup-mcp"></a>[Authorize ClickUp MCP](first-login.md#authorize-clickup-mcp)
- <a name="pair-moshi-with-the-qr-code"></a>[Pair Moshi with the QR code](first-login.md#pair-moshi-with-the-qr-code)
- <a name="approve-tokeneconomizer-hooks"></a>[Approve TokenEconomizer hooks](first-login.md#approve-tokeneconomizer-hooks)
