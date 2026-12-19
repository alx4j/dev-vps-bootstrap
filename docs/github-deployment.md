# Set up a VPS with GitHub Actions

Use **Actions → Deploy VPS** for setup, reinstalls and updates. You can complete the OVHcloud steps in a phone browser.

- **New repository or fork** — [Configure GitHub once](#1-configure-github).
- **New VPS** — [Open the provider console](#2-establish-access) and [run Deploy VPS](#run-deploy-vps).
- **Existing VPS** — [Update](#3-apply-later-changes), [reconnect after reinstall](#reinstalled-vps) or [add a personal SSH key](#upload-a-public-ssh-key).
- **Failed run** — [Find the problem in the run summary](#recover-a-run).
- **Maintenance** — [Add a server](#add-another-server), [migrate settings or rotate a token](#migration-and-token-rotation) or [inspect the deployment jobs](#what-runs-on-the-controller).

## 1. Configure GitHub

Do this once in a repository you administer. Protect the default branch (`main` here). Restrict write access and manual workflow runs to trusted administrators. Anyone who can choose a server and approve its fingerprint can direct a deployment to it. Review changes to workflows, scripts and inventory accordingly.

### Choose what to install

**Before enabling Actions in a fork**, open the [development inventory](../inventories/development/hosts.yml). It contains a live deployment target. Replace it with your own `user@hostname` entry or remove all entries by setting `hosts: {}`. A public inventory exposes usernames and addresses. Keep credentials out of it.

For a first server without private GitHub integrations, use this inventory. Replace `vps.example.com` with your address and save it on the default branch.

```yaml
all:
  children:
    development:
      vars:
        agent_toolkit_enabled: false
        work_repositories_enabled: false
      hosts:
        dev@vps.example.com: {}
```

This keeps the development tools, containers, Codex CLI, Herdr and Moshi. In the form, enter the same address without `dev@`. **An unlisted address uses the defaults**, which enable both integrations.

To use either integration, remove its `false` setting and configure it before deploying.

- [Project sync](work-repositories.md) clones repositories owned by `alx4j` with the `work` topic by default. Set `work_repositories_owner` to your GitHub username and tag your repositories.
- The [Codex toolkit](agent-toolkit.md#inventory-settings) installs plugins and global instructions from `alx4j/alx4j-agent-toolkit` by default. Set `agent_toolkit_owner` and `agent_toolkit_repository` for a compatible toolkit.

Both use Git over SSH and a `GITHUB_TOKEN` in the VPS's Doppler application config. [Set the GitHub permissions](work-repositories.md#github-access) and [create a read-only Doppler service token](doppler.md#1-connect-the-vps-to-doppler) if you enable either on a fresh VPS.

### Create two environments

1. Open **Repository → Settings → Environments**. Create `bootstrap` and `development`.
2. In each, open **Deployment branches and tags → Selected branches and tags**. Allow only the exact default branch. Allow no tags. Required approvals on `development` also apply to automatic updates.
3. Use environment secrets and variables for the settings below. Avoid duplicate names at repository or organization level.

### Give bootstrap permission to save SSH settings

1. In your GitHub **account settings**, open **Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. Choose the repository owner, a short expiration and **Only select repositories**. Select just this repository.
3. Grant **Repository permissions → Environments → Read and write**. GitHub includes read-only Metadata. Leave other optional permissions off. Obtain organization approval if required.
4. In the repository, open **Settings → Environments → bootstrap → Environment secrets**. Save the token as `GH_BOOTSTRAP_TOKEN` **only here**, directly or through [Doppler sync](#sync-the-token-from-doppler).

The Settings job uses this token to update `development`. Its permission covers all environments in the repository. Routine updates and public key uploads work without it.

### Set development options

Open **Settings → Environments → development**. For the sample inventory with passwordless sudo and default settings, you can leave this environment empty.

- **Secrets** — Add `DOPPLER_TOKEN` for the application config if needed. Add `SUDO_PASSWORD` before first setup to give the new development user a permanent sudo password. Use one line of up to 256 UTF-8 bytes. For an existing account, use its current sudo password.
- **Variables** — `PROJECTS_DIR` selects a [folder inside the user's home](configuration.md#projects-directory) (default `projects`). `PROJECTS_TOPIC` selects the GitHub topic (default `work`). `ANSIBLE_SSH_PORT` selects an existing SSH listener across servers (default `22`).
- **Created automatically** — The first setup saves an unencrypted Ed25519 deployment key in the `ANSIBLE_SSH_PRIVATE_KEY` secret and verified public host keys in the `ANSIBLE_KNOWN_HOSTS` variable. Keep both for subsequent runs and additional servers.

Omitting `SUDO_PASSWORD` gives a new development account passwordless sudo. Anyone with access to that account can become root. A user without a password also lacks password-based console login. Keep provider rescue access available. Adding the secret later leaves existing passwords and managed sudo rules in place. [Change sudo access](configuration.md#sudo-authentication)

Enable Actions in the repository once you have reviewed the inventory and settings.

## 2. Establish access

Repeat these steps for each new or reinstalled VPS. Use Debian or Ubuntu on AMD64 or ARM64 with Python 3, OpenSSH, APT and systemd. CI tests Debian 13 and Ubuntu 24.04 on AMD64. Ensure GitHub-hosted runners can reach SSH and keep the provider console open.

### OVHcloud Debian 13

1. For a new VPS, choose Debian 13 with initial password access. In OVHcloud Control Panel, open **Bare Metal Cloud → Virtual private servers → your VPS**.
2. Under **General information**, open **…** beside the VPS name and choose **KVM**. This opens a trusted console. [OVHcloud KVM guide](https://github.com/ovh/docs/blob/develop/pages/bare_metal_cloud/virtual_private_servers/using_kvm_for_vps/guide.en-gb.md)
3. Sign in as `debian` with the temporary password from the email link. Use it only in KVM. At the change prompt, enter it again if asked. Set and confirm a **new, unique temporary password** different from `SUDO_PASSWORD`.
4. [The first session closes](https://github.com/ovh/docs/blob/develop/pages/bare_metal_cloud/virtual_private_servers/starting_with_a_vps/guide.en-gb.md). Reconnect in KVM as `debian` with the **new** password. If you already changed it, start here.
5. In KVM, run this command to identify the installed server's SSH key.

   ```bash
   ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256
   ```

6. Copy the `SHA256:…` value including the prefix. On a phone, you can copy the entire single line ending in `(ED25519)`.

### Run Deploy VPS

**GitHub retains `bootstrap_password` as plain text in the workflow event**, even though the runner masks it in logs. The password can grant administrator access until it is locked. Use [local bootstrap](development.md#bootstrap-and-apply) to keep it out of GitHub or to use separate initial SSH and sudo passwords.

Open **Actions → Deploy VPS → Run workflow** on the default branch. For OVHcloud with the default account and port, fill in three fields.

1. `server_address` — One DNS name, IPv4 address, unbracketed IPv6 address or inventory alias. Omit the username, port and SSH options.
2. `bootstrap_password` — The **new** `debian` password you just tested in KVM. Enter one line without surrounding whitespace.
3. `host_fingerprint` — The Ed25519 fingerprint or full line from KVM. An exact match authorizes saving or replacing the key for this address and port.

To sign in from your own device afterward, paste its [OpenSSH public key](#find-your-personal-public-key) into `user_public_key`. You can also [add it later](#upload-a-public-ssh-key). Keep the private key on your device.

Change the remaining fields only if needed.

- `ssh_port` overrides this run only (1–65535). Blank uses the inventory's `ansible_port`, then `ANSIBLE_SSH_PORT`, then port 22.
- `bootstrap_user` is the initial administrator, usually `debian` on this image. Other images may use `ubuntu` or `root`. The workflow uses the temporary password for SSH and sudo if needed. Without it, the administrator must already accept the deployment key and have administrative access.
- `sudo_user` is the permanent development account (default `dev`). Use a non-root account distinct from the initial password login. Match the user in inventory.

Select **Run workflow** once. Open the run's **Summary**. Look for **Verified** under SSH and sudo, **Locked** for an initial password used during setup, and **Success** for deployment. If a password you supplied remains active, [change it immediately](#recover-a-run).

The lock disables the initial administrator's local Linux password, including console login and sudo with that password. The account and its SSH keys remain. Default SSH policy disables root and password login.

**Next step** — [Sign in with your own key and open a project](first-login.md).

### Reinstalled VPS

Confirm the reinstall and address in OVHcloud. Repeat the [KVM steps](#ovhcloud-debian-13) and [run Deploy VPS](#run-deploy-vps) with the same address, the new fingerprint and the current temporary password. Add your personal public key again.

The workflow reuses the deployment key and replaces only the verified endpoint's host key. Review matching wildcard or marked host entries manually. On your own device, verify the new fingerprint in KVM before updating the saved host key.

## 3. Apply later changes

### Update one server

Open **Actions → Deploy VPS → Run workflow** on the default branch. Enter the address or alias. Adjust `sudo_user` and `ssh_port` if needed. **Leave `bootstrap_password` and `host_fingerprint` blank.** Run the workflow and check the summary.

### Update all registered servers

Review validation on the pull request. After a push to `main`, a successful **Validate playbooks** run for the current commit starts **Deploy VPS**. Pull request checks use disposable test systems. Automatic deployments check inventory servers one at a time using existing access only.

- **Updated** — SSH, sudo and configuration succeeded.
- **Skipped** — The access check failed. The workflow left that server unchanged and continued. Check SSH and sudo, or run first setup manually.
- **Failed** — A runner or configuration step failed. Open the failed step and [recover the run](#recover-a-run).

Read **Inventory results** even when the job succeeds. It can contain skipped servers. Routine manual and automatic updates run only **Deploy** in `development`. [Check which tools update](updates.md).

### Add another server

Add a `user@hostname` entry under `development.hosts` in the [inventory](../inventories/development/hosts.yml). The workflow never edits this file. For example, add this entry under `hosts` for an alias with a different SSH port.

```yaml
dev@second:
  ansible_host: 2001:db8::2
  ansible_port: 2222
```

[Establish access](#2-establish-access) using that server's own console. In the example, enter `second`, keep `sudo_user` as `dev` and leave `ssh_port` blank. Use the same connection address and port on later runs. DNS names and IP addresses have separate host entries.

All servers share the deployment key and, if set, the development sudo password. Keep the existing known hosts and global port. Use [host overrides](configuration.md#inventory-and-shared-defaults) for exceptions. Set `hosts: {}` to disable automatic inventory updates.

### Upload a public SSH key

1. Copy one [personal public key](#find-your-personal-public-key) from your SSH app or workstation.
2. Open **Actions → Upload public SSH key → Run workflow** on the default branch.
3. Set `username` to an existing account that accepts the deployment key, usually `dev`. Enter the verified address or alias in `server_address` and paste the key into `user_public_key`. The optional `ssh_port` follows the same rules as [Deploy VPS](#run-deploy-vps).
4. Run the workflow, then [test the new device](first-login.md#connect-over-ssh).

The workflow checks the saved host key and adds the public key to the user's `~/.ssh/authorized_keys` without sudo. It preserves other keys, comments and restrictions on existing entries.

### Find your personal public key

On a phone, create or select a key in your SSH app and copy its **public key** in OpenSSH format. On a laptop, open a local terminal and run `cat ~/.ssh/id_ed25519.pub` if you use the default Ed25519 key. Copy the full line starting with `ssh-ed25519`.

If you need a new key, run `ssh-keygen -t ed25519` on your device. Choose an unused filename and a passphrase. Copy only the contents of the resulting `.pub` file. Keep the matching private key on the device.

## Recover a run

**If GitHub received a password and you cannot confirm it was locked, treat it as exposed.** Change it through the trusted console if it remains active, including when the workflow found working access and skipped the password. Start a **new** run with the inputs for the server's current state. **Re-run jobs** reuses the old inputs.

### SSH cannot reach the server or the fingerprint differs

Check DNS, address, port, firewall and SSH service in the provider console. Compare the installed system's [Ed25519 fingerprint](#ovhcloud-debian-13) with your input. Stop on an unexplained mismatch. Never copy a key from a failed scan.

### GitHub cannot save settings

Check [the bootstrap token](#give-bootstrap-permission-to-save-ssh-settings), its expiry, organization approval and permission to update `development`. Check for duplicate or changed settings. Retry with the verified fingerprint. Previously saved deployment keys are reused.

### The administrator login fails or a password change is required

Complete any required password change in KVM and sign in again. Check the initial username, password login policy and sudo privileges. A new VPS usually lacks the deployment key. Supply the current administrator password and verified fingerprint. Keep the same development username if account creation was interrupted. Existing passwords are preserved.

### Development SSH works but sudo or password locking failed

For sudo errors, verify the current sudo method and `SUDO_PASSWORD`. Repair access through a trusted administrator or rescue console. A sudo failure never triggers initial login.

For an interrupted password lock, retry with the address and any username or port overrides. A private marker records the initial user, UID and replacement user. A verified login can finish the lock without the password. If the UID changed, inspect the account and marker first.

### Access was verified but installation failed

Fix the reported configuration or [integration settings](#choose-what-to-install), then [update the server](#update-one-server) without repeating password setup. The account and its SSH access survive a later tool installation failure.

### My device cannot sign in

Check the development username, address and port. Select the private key matching the public key you uploaded. If the run summary says **Personal SSH key → Not provided**, [upload the public key](#upload-a-public-ssh-key). The runner's private key is unavailable for personal login.

## Reference

### Sync the token from Doppler

Keep an existing `github` → `bootstrap` sync. This requires no extra Doppler service token.

1. In Doppler, open the project and choose **Options → Create Environment**. Name it `GitHub`. Store only `GH_BOOTSTRAP_TOKEN` in the root config `github`. Doppler syncs every secret in the selected config. Keep it separate from the application config accessible to the VPS.
2. Under **Syncs → GitHub**, authorize the Doppler GitHub app for this repository. Choose config `github`, feature **Actions**, sync target **Repository** and this repository.
3. Set **Environment** to `bootstrap` and **Sync Unmasked Secrets as Variables** to **No**. Choose **Create Sync**.
4. In GitHub, verify that `GH_BOOTSTRAP_TOKEN` appears under **Settings → Environments → bootstrap → Environment secrets**. [Doppler GitHub Actions sync](https://docs.doppler.com/docs/github-actions)

### Migration and token rotation

Wait for active deployments to finish. Keep the deployment key, known hosts, sudo settings and `DOPPLER_TOKEN` in `development`.

- **Single-job Deploy VPS** — [Create bootstrap](#create-two-environments). Save `GH_BOOTSTRAP_TOKEN` there from its original source or [sync it](#sync-the-token-from-doppler). Verify it appears, retire any sync of that token to `development` and remove the old copy there.
- **Initialize VPS and Deploy VPS** — Keep both environments and any `github` → `bootstrap` sync. Use **Deploy VPS** for both operations. Remove the old `BOOTSTRAP_PASSWORD` secret once no workflow needs it.
- **Legacy `SUDO_PRIVATE_KEY`** — Restore the same unencrypted key from your secure original as `development` → `ANSIBLE_SSH_PRIVATE_KEY`. GitHub cannot display it. If the original is unavailable, recover access and coordinate a key migration across all hosts. Verify every host before retiring the legacy secret.
- **Token rotation** — Replace `GH_BOOTSTRAP_TOKEN` at its source, verify any sync, then revoke the old token under **Developer settings → Personal access tokens → Fine-grained tokens**.

### What runs on the controller

With a fingerprint, [Deploy VPS](../.github/workflows/deploy.yml) runs three jobs.

1. **Resolve** (`development`) validates the playbooks and compares the scanned key with the console fingerprint before changing settings or attempting password login.
2. **Settings** (`bootstrap`) saves the verified host in `development`, creates the deployment key if needed and removes temporary key files.
3. **Deploy** (`development`) reads the saved key at job start. It checks development access first. Only an explicit public-key rejection during a manual run with a verified fingerprint permits initial login. A fresh key login must confirm the username and sudo UID 0 before the initial password is locked.

The [deployment adapter](../scripts/github-deploy.py) uses a one-host inventory, strict host checking and separate SSH control paths. Only routine configuration receives the Doppler service token. [Job details](development.md#github-actions-entry-points) · [Test coverage](development.md#verification)

Deployment and key uploads share a queue. The active run finishes, but a newer pending run may replace an older one. Standard GitHub Actions usage and billing apply. Wait for active runs before editing shared settings. These GitHub API endpoints lack conditional writes, so another administrator or client could overwrite a concurrent change.

[Conditional requests](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api#use-conditional-requests-if-appropriate) · [Environment secrets](https://docs.github.com/en/rest/actions/secrets#create-or-update-an-environment-secret) · [Environment variables](https://docs.github.com/en/rest/actions/variables#update-an-environment-variable) · [Secret availability](https://docs.github.com/en/actions/reference/security/secrets#when-github-actions-reads-secrets)
