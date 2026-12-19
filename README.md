# Development VPS bootstrap

Set up a Debian or Ubuntu VPS with **GitHub Actions → Deploy VPS**. Start a build or a Codex session in Herdr, disconnect, and pick up the same terminal from your laptop or phone.

**Using a fork?** The [development inventory](inventories/development/hosts.yml) already lists a live server. [Replace or remove its entry](docs/github-deployment.md#choose-what-to-install) before enabling Actions. A validated push to `main` triggers updates for every listed server with working access.

## Set up your first server

1. [Configure GitHub once](docs/github-deployment.md#1-configure-github). Set up the `bootstrap` and `development` environments. Choose your GitHub projects and Codex toolkit or disable both integrations.
2. [Open OVHcloud KVM](docs/github-deployment.md#ovhcloud-debian-13). Use the email password to set a new, temporary password for `debian`. Sign in again and copy the server's Ed25519 fingerprint.
3. [Run Deploy VPS](docs/github-deployment.md#run-deploy-vps). Enter the address, fingerprint and **new** password. Add your personal SSH public key to sign in right away. GitHub retains the password input. Use [local Ansible](docs/development.md#prepare-the-controller) to keep it out of GitHub.
4. [Sign in and open a project](docs/first-login.md). Connect Codex, ClickUp or Moshi as needed.

## Manage an existing server

- [Apply updates](docs/github-deployment.md#3-apply-later-changes) with the address alone for the default account and port. Leave the password and fingerprint blank.
- [Reconnect after a reinstall](docs/github-deployment.md#reinstalled-vps) with a fresh fingerprint and temporary password.
- [Add a laptop or phone](docs/github-deployment.md#upload-a-public-ssh-key) using **Upload public SSH key**.
- [Recover a failed deployment](docs/github-deployment.md#recover-a-run) using the run summary.

## What you get

- **Development tools** include Zulu Java 25 LTS and Gradle through SDKMAN, jenv, Go, Rust, Cargo, Bun, Podman and Podman Compose. Deployments look for the latest stable tool releases by default. [How updates work](docs/updates.md)
- **GitHub CLI** (`gh`) is installed alongside Git through APT. Bootstrap leaves `gh` authentication to you and requests no additional token permissions.
- **Persistent terminals** use [Herdr and Moshi](docs/herdr.md) over SSH or Mosh. [Project sync](docs/work-repositories.md) clones tagged repositories and opens workspaces without disturbing local edits.
- **Codex CLI** comes with [Serena](docs/development.md#navigate-a-project-with-serena) for code navigation, [TokenEconomizer](docs/tokeneconomizer.md) and an optional [shared toolkit](docs/agent-toolkit.md).
- **Host setup** includes a sudo account, key-based SSH and daily unattended updates. [Configure reboots and the firewall](docs/configuration.md#common-host-overrides) or [connect Doppler](docs/doppler.md) for application secrets.

[Run the tests](docs/development.md#verification) · [Original setup notes](docs/history/original-host.md)
