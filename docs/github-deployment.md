# Set up a VPS with GitHub Actions

Use **Initialize VPS** for first access and installation, **Deploy VPS** for configuration changes and **Upload public SSH key** for a new device. A browser with access to GitHub and the provider console is enough, including on a phone. Ansible, Python, OpenSSH and GitHub CLI run on GitHub-hosted runners.

Use a repository you administer, enable Actions and protect the default branch (`main` here). Review changes to workflows, inventory and scripts as privileged code. Limit write and manual dispatch access to trusted administrators. Someone who can choose a server and assert its fingerprint can direct a password login to that server. Consider environment reviewers. Never put passwords, tokens or private keys in form fields, issues or commits.

## Choose what to install

The default setup includes two integrations that use private GitHub access. Choose them before the first run.

| Feature | Default | For your own account |
| --- | --- | --- |
| Project workspaces | Clone `alx4j` repositories tagged `work` and open them in Herdr. | Set `work_repositories_owner` to your GitHub username and tag the repositories you want. Or set `work_repositories_enabled: false`. |
| Codex toolkit | Install plugins and global instructions from `alx4j/alx4j-agent-toolkit`. | Use a compatible toolkit repository and its owner, or set `agent_toolkit_enabled: false`. The Codex CLI remains available. |

Both integrations fetch `GITHUB_TOKEN` from the VPS's Doppler service and use SSH for Git. On a fresh server, configure Doppler if you enable either one. You can turn both off and still use the language tools, containers, Codex, Herdr, and Moshi. [GitHub permissions](work-repositories.md#github-access) · [Toolkit settings](agent-toolkit.md#inventory-settings) · [Doppler setup](doppler.md)

## 1. Configure the environments

1. Open **Repository → Settings → Environments → New environment**. Create `bootstrap` and `development`. For **both**, choose **Deployment branches and tags → Selected branches and tags**. Add only a branch rule for the exact trusted default branch. Allow no tags. Check that the repository plan supports these protections. Required approvals apply to each job using the environment, including automatic updates.
2. In your GitHub account open **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**. Choose the repository owner, a short expiration and **Only select repositories**. Select just this repository. Grant **Repository permissions → Environments → Read and write**. GitHub includes read-only Metadata. Leave other optional permissions off. Obtain organization approval if required. Avoid classic tokens.
3. Save the token immediately as the **environment secret** `GH_BOOTSTRAP_TOKEN` in `bootstrap`. This permission can manage environments across that repository. GitHub cannot scope it to individual names. Only the settings and cleanup steps use it. It is separate from any GitHub credential in Doppler.
4. Add the following settings under **development**. Avoid duplicate repository or organization settings with the same names. Do not copy deployment secrets into `bootstrap`.

| Name | Kind | How to set it |
| --- | --- | --- |
| `SUDO_PASSWORD` | Secret | Choose a strong permanent password for the new development account. For an existing account use its current password. One line, at most 256 UTF-8 bytes. |
| `DOPPLER_TOKEN` | Secret | Read-only Doppler service token for provisioning the default integrations. Optional when both are disabled. |
| `BOOTSTRAP_PASSWORD` | Temporary secret | Set before each new password-based initialization using the current initial administrator password from step 2 below. It must differ from `SUDO_PASSWORD`. |
| `PROJECTS_DIR`, `PROJECTS_TOPIC` | Optional variables | Folder inside the development home and topic filter. Defaults are `projects` and `work`. |
| `ANSIBLE_SSH_PORT` | Optional variable | Shared existing listener, default `22`. Use inventory for exceptions. |
| `ANSIBLE_SSH_PRIVATE_KEY` | Automatic secret | The first run generates an unencrypted Ed25519 key. Later runs reuse it. Keep this secret for all servers. |
| `ANSIBLE_KNOWN_HOSTS` | Automatic variable | Verified public host keys. Each endpoint has its own entry, such as `[vps.example.com]:2222`. |

Only one initial password is available at a time. **Wait for the entire run to finish before changing settings or preparing another server.** The workflows serialize their changes. GitHub's [REST API](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api#use-conditional-requests-if-appropriate) lacks conditional writes for these endpoints. Another administrator or external API client could still change a setting between the final read and write. The workflow rechecks metadata, refuses ambiguous responses and rejects password updates from the start of the first job. Exclusive access to settings during the run is essential.

See GitHub's [environment secrets](https://docs.github.com/en/rest/actions/secrets#create-or-update-an-environment-secret), [environment variables](https://docs.github.com/en/rest/actions/variables#update-an-environment-variable) and [secret availability](https://docs.github.com/en/actions/reference/security/secrets#when-github-actions-reads-secrets).

## 2. Establish access

### OVHcloud Debian 13

1. Order a Debian 13 VPS with initial password access. Confirm that SSH is reachable from GitHub-hosted runners. Keep provider rescue access available. Use the username and password link in the delivery email. The Debian username is usually `debian`.
2. In OVHcloud Control Panel, select **Bare Metal Cloud → Virtual private servers → your VPS**. In the overview or **General information** tab, open **…** beside the VPS name and select **KVM**. Log in to the installed system. Complete any mandatory first-login password change here. OVHcloud may close the session. Reconnect in KVM with the new password. [OVHcloud first connection](https://github.com/ovh/docs/blob/develop/pages/bare_metal_cloud/virtual_private_servers/starting_with_a_vps/guide.en-gb.md) · [KVM guide](https://github.com/ovh/docs/blob/develop/pages/bare_metal_cloud/virtual_private_servers/using_kvm_for_vps/guide.en-gb.md)
3. In this trusted console run the following command and copy the entire `SHA256:…` field, including the prefix. Keep a record for future reinstalls.

   ```bash
   ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256
   ```

4. In GitHub, save the **current** password for `debian` as `development` → `BOOTSTRAP_PASSWORD`. Use one line without surrounding whitespace. Ansible uses it for the initial SSH login and, when needed, sudo. The account must have administrative rights. An expired password or an SSH service that rejects passwords requires provider-side attention. For separate initial SSH and sudo passwords use [local bootstrap](development.md#bootstrap-and-apply).
5. If you need custom integrations or port settings, register the host first as described below. An unlisted manual address uses role defaults. The workflow never edits inventory.

### Run Initialize VPS

Open **Actions → Initialize VPS → Run workflow** on the default branch.

| Field | Example or instruction |
| --- | --- |
| `server_address` | One IPv4 address, unbracketed IPv6 address, DNS name or inventory alias. Omit the user, port and SSH options. |
| `ssh_port` | Leave blank for inventory → `ANSIBLE_SSH_PORT` → 22. Enter 1–65535 to override this run only. |
| `bootstrap_user` | `debian` by default. Other providers may use `ubuntu` or `root`. |
| `sudo_user` | `dev` by default. Choose a non-root user distinct from the initial password login. |
| `host_fingerprint` | The Ed25519 SHA256 value from KVM. Never use an unverified network scan as the source. |
| `user_public_key` | Optional OpenSSH public key from your SSH app or workstation. Supply only the public part. |
| `previous_host_fingerprint` | Leave blank except when confirming a reinstall. |

Run the workflow and check its summary. The runner verifies the scanned host key before changing settings, then checks the development key and sudo. Only explicit key rejection permits bootstrap. Without a temporary password, the initial administrator must already accept the deployment key and have administrative access. The workflow preserves existing keys and sets a development password only on account creation.

After a fresh development login verifies `id -un` and sudo returns UID 0, the runner locks the recorded initial administrator's **local Linux password**. This affects console and password-based sudo access for that account. The account and its SSH keys remain. The workflow deletes the used temporary secret after the verified handoff and starts regular configuration. The default SSH policy disables root and password login. Tool installation can fail independently of access setup.

With a personal key authorized, connect using your SSH app or `ssh dev@vps.example.com` (for another port, `ssh -p 2222 dev@vps.example.com`). Compare the client fingerprint with KVM and complete [first login](first-login.md). Without a personal key, use **Upload public SSH key** first. GitHub does not expose the runner's private key for interactive login.

## Add another server

Wait for the previous run to finish. Verify the new host in its own console, set only its temporary password and run **Initialize VPS** with its address and fingerprint. All servers share the deployment key and permanent sudo password. Keep the existing known hosts and global port. Different users and host-specific settings are supported.

For automatic updates, explicitly register each target in [development inventory](../inventories/development/hosts.yml) using GitHub's file editor and your usual review process. Public inventory reveals addresses and usernames. Replace the empty `hosts: {}` with a mapping. For example, to disable the two personal integrations for your hosts and use an existing port 2222 on just the second server, use this inventory.

```yaml
all:
  children:
    development:
      vars:
        agent_toolkit_enabled: false
        work_repositories_enabled: false
      hosts:
        dev@first:
          ansible_host: vps.example.com
        dev@second:
          ansible_host: 2001:db8::2
          ansible_port: 2222
```

Select `second` in the form and use `dev` as the permanent account. Leave `ssh_port` blank. Register the same connection address you verified. DNS and IP names have separate host entries. An empty inventory disables automatic updates. [Host overrides](configuration.md#inventory-and-shared-defaults)

## Upload a public SSH key

Open **Actions → Upload public SSH key → Run workflow**. Enter all three required fields.

| Field | Value |
| --- | --- |
| `username` | Existing account that accepts the runner's SSH key. |
| `server_address` | Hostname, IP address, or registered inventory alias. |
| `ssh_port` | Optional override for this upload, useful for an unlisted server. |
| `user_public_key` | One OpenSSH public key from your workstation’s `.pub` file. |

The action authenticates as that user with `ANSIBLE_SSH_PRIVATE_KEY`, checks the host against `ANSIBLE_KNOWN_HOSTS`, and adds the key to `~/.ssh/authorized_keys` using the user's own permissions. Uploading an existing key preserves its comment and login restrictions. Without an override the action uses the inventory port when configured, then `ANSIBLE_SSH_PORT`, then port 22.

## 3. Apply later changes

For one host, open **Actions → Deploy VPS → Run workflow** on the default branch. Provide the server address or alias, permanent username and any port override. This workflow uses the existing key and sudo password. It cannot create initial access.

Open a PR and review its validation results. After a merge, a successful **Validate playbooks** run for the current `main` push triggers **Deploy VPS**. The workflow processes inventory servers one at a time.

| Summary | What happened | What to do |
| --- | --- | --- |
| Updated | The development account had working SSH and sudo, and the playbook completed. | Use the updated host. |
| Skipped | The access check failed. The automatic run left that server alone and continued. | Check connectivity and credentials. Run Initialize VPS for a new host. |
| Failed | The inputs, runner, or configuration step failed. | Fix the reported cause and rerun. |

A successful job can contain skipped servers. PR validation uses test environments. Only the current, successfully validated `main` push can trigger inventory deployment. Manual and automatic deployments share one concurrency group. An active deployment runs to completion, and a newer pending run may replace an older pending one. Standard GitHub Actions usage and billing apply.

## Recover a run

| Where it stopped | Safe action |
| --- | --- |
| Fingerprint or network check | Confirm the address, DNS, port, firewall and installed system's Ed25519 key in KVM. Never accept a key from the failed scan. |
| GitHub settings | Check token expiration, organization approval, permissions and environment scope. Inspect secret names and the known-hosts variable. Start a fresh Initialize VPS run. Already saved keys are reused. |
| Initial login or account creation | Verify the current initial password, SSH password access and sudo privileges. Retry Initialize VPS with the same account. Existing passwords are preserved even when key installation was interrupted. |
| Development SSH works but sudo fails | Supply the existing development password. Repair sudo through a trusted administrator or rescue console if necessary. Updating a GitHub secret alone cannot rotate a Linux password. There is no password fallback on sudo failure. |
| Login works but locking was interrupted | Retry Initialize VPS. A private marker on the VPS identifies the actual initial login, UID and replacement user. A verified key login can finish the lock without reusing the password. If the UID changed, inspect the account and marker through the console first. |
| Password locked but cleanup failed or was interrupted | Check the summary and the account in KVM, for example with `sudo passwd -S debian` as the development user. Confirm status `L`. Remove `BOOTSTRAP_PASSWORD` manually only if it still belongs to this server. A new run leaves an unused secret alone. Never re-enable the old password just to retry cleanup. |
| Installation failed after access verification | Check the deployment log, fix integration settings or other configuration and run **Deploy VPS**. The access transition is independent of Java, Docker and other tools. |

Start a **new** run after changing inputs or settings. Re-running individual failed jobs can reuse earlier outputs. GitHub allows reading only secret metadata. Cleanup requires a password actually used in that run, a verified lock and unchanged creation and update timestamps. If you cannot identify a leftover password, coordinate with the repository administrator before replacing or deleting it.

### Reinstalled VPS

Confirm the reinstall and address through OVHcloud. Get the new fingerprint from KVM, save the new temporary password and run **Initialize VPS**. Set `host_fingerprint` to the new value and `previous_host_fingerprint` to your saved old fingerprint. Without both matches the workflow refuses replacement. Review conflicting, wildcard or marked entries manually. Reuse the deployment key. Do not clear the variable or change the shared port.

### Migration and token rotation

- Existing **Bootstrap VPS** users can run **Deploy VPS** with the same `development` settings. Keep the existing private key, verified hosts, sudo and Doppler secrets. Set up `bootstrap` for initialization. Rotate any still-valid password previously entered into an Actions form because event data can retain it.
- If only `SUDO_PRIVATE_KEY` exists, restore the same unencrypted private key from your secure original as `development` → `ANSIBLE_SSH_PRIVATE_KEY`. GitHub cannot show you its value. If the original is unavailable, recover access and coordinate a separate key migration across all hosts. Verify every host before retiring the legacy secret.
- Replace `GH_BOOTSTRAP_TOKEN` with a new fine-grained token using the permissions above, then revoke the old one under **Developer settings → Personal access tokens → Fine-grained tokens**. You can revoke it and remove the bootstrap secret between initializations. Deploy and upload continue without it.

## What runs on the controller

[Initialize VPS](../.github/workflows/initialize.yml) validates inputs and playbooks, verifies one host, prepares settings, establishes access, attempts cleanup and invokes the same [deployment adapter](../scripts/github-deploy.py) as [Deploy VPS](../.github/workflows/deploy.yml). Cleanup failure is visible even when configuration succeeds. Jobs exchange public endpoint information, settings metadata and statuses. The runner uses a private temporary inventory and credential files, strict host checking and separate SSH control paths. Only routine configuration receives the Doppler token. [Test coverage](development.md#verification)
