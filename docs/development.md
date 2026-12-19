# Run the playbooks locally

Run Ansible from your own machine to enter passwords interactively or test a change. For a hosted deployment, follow the [GitHub Actions walkthrough](github-deployment.md).

## Prepare the controller

1. Install Python 3.13 with `venv` support, Bash and an SSH client. From the repository root, install the same Ansible dependencies as CI and copy the inventory template.

   ```bash
   scripts/setup
   mkdir -p inventories/local
   cp -i inventories/example/hosts.yml inventories/local/hosts.yml
   ```

2. Edit [your local inventory](configuration.md#local-ansible). Replace the example addresses, remove unused servers and add your **public** keys. Choose [how sudo will work](configuration.md#sudo-authentication) and configure or disable the [GitHub integrations](github-deployment.md#choose-what-to-install).
3. Verify the SSH host key through the provider console or another trusted channel. Keep the console available while changing access.

## Bootstrap and apply

Replace `dev01` with your inventory alias. Check the target before connecting.

```bash
.venv/bin/ansible-inventory -i inventories/local/hosts.yml --graph
```

### Create the development account

Skip this step if the development user's SSH key and sudo already work. The initial administrator defaults to `root`. For another login, set `dev_host_bootstrap_user` in inventory.

```bash
.venv/bin/ansible-playbook -i inventories/local/hosts.yml bootstrap.yml --limit dev01
```

Add `--ask-pass` for an initial SSH password and `--ask-become-pass` if the initial administrator needs a sudo password. This play installs your approved public keys and leaves the SSH policy unchanged.

### Configure or update the server

Use an SSH agent or add `--private-key` with the path to your key. For passwordless sudo, omit `--ask-become-pass`.

First preview the changes. Check mode runs some read-only checks. On a new server, a check may need a file or command that a simulated installation skipped. Investigate failures before continuing.

```bash
.venv/bin/ansible-playbook -i inventories/local/hosts.yml site.yml --limit dev01 --check --ask-become-pass
```

Then apply. The play checks development-user access and sudo before configuring the host.

```bash
.venv/bin/ansible-playbook -i inventories/local/hosts.yml site.yml --limit dev01 --ask-become-pass
```

Open a new SSH session as the development user. For a new host, complete [first login](first-login.md). Later runs follow the [tool update settings](updates.md).

## Verification

Run `scripts/setup` once from the repository root. Start with `scripts/check`, then choose the integration test for your change.

| Command | What it checks |
| --- | --- |
| `scripts/check` | Unit tests, Ansible lint, syntax, inventory, selected hosts and tasks, and Git whitespace. |
| `scripts/test-container` | Account creation, SSH key and password changes, sudo, host key rejection and repository sync in a disposable Debian 13 container. |
| `scripts/test-tools-container` | Real installations, Go and Cargo builds, Java selection, Bash PATH, project folders, Herdr, Serena and an unchanged second run. |

The container scripts use Podman and download dependencies. For Docker, prefix a command with `CONTAINER_ENGINE=docker`. Test containers are removed afterward. Their images remain available locally.

To lint workflows using the CI image, run this command with Podman or Docker.

```bash
podman run --rm -v "$PWD:/repo:ro" --workdir /repo docker.io/rhysd/actionlint:1.7.12
```

### What a passing CI run covers

[Validate playbooks](../.github/workflows/validate.yml) runs on pull requests and pushes to `main`. The final `validate` job requires all three checks to pass.

- **Controller checks** run the unit tests and linters, including tests for inventory selection, credentials and GitHub settings.
- **SSH container** tests real SSH transitions and verifies that an inaccessible host does not block another host's update.
- **Full host and toolchain tests** run `scripts/test-vm` on a disposable Ubuntu 24.04 GitHub runner. The job installs tools, checks SSH, UFW, APT, systemd and plugins, then applies again. The second run must report zero changes and leave services running.

The VM script changes system services and is restricted to hosted CI. CI uses AMD64 and test credentials. Provider networking, phone pairing, private account access and paid model calls need separate checks. [When deployment starts](github-deployment.md#update-all-registered-servers)

## GitHub Actions entry points

To trace a [Deploy VPS run](github-deployment.md#what-runs-on-the-controller), match the job to its controller command.

| Job | Command and purpose |
| --- | --- |
| Resolve | `scripts/github-deploy.py --resolve` selects the endpoint and checks the Ed25519 fingerprint. |
| Settings | `scripts/vps_settings.py prepare` saves the verified host and creates a deployment key if needed. |
| Deploy | `scripts/github-deploy.py --access` verifies login and sudo. `--site` configures one host. `--update-inventory` checks and updates registered hosts independently. |
| Upload public SSH key | `scripts/github-deploy.py --upload-public-key` adds a personal public key to an existing account. |

Only a manual deployment with a fingerprint runs Resolve and Settings. Deploy reads saved credentials when the job starts. Initial password login records the account name and UID so a retry can finish locking the right account after verifying replacement access.

## Navigate a project with Serena

Start `codex` inside a checkout. Enter `/mcp` to check Serena's connection, then ask “Where is this method implemented, and what calls it?” If you started elsewhere, ask Codex to activate the checkout by its full path.

- **Go** uses the managed Go toolchain and `gopls`.
- **Rust** includes `rust-analyzer` and `rust-src`. If a project selects its own toolchain, install those components for that version too.
- **Java** uses the development JDK for project analysis and Gradle import. Serena manages Eclipse JDT LS and its launch runtime on first use. Bootstrap enables project Gradle wrappers and keeps other registered JDKs and Serena settings.
