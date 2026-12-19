# Set up a VPS with GitHub Actions

Use the same **Actions → Deploy VPS** form for first setup and later updates. You can use a mobile browser for GitHub and the provider console. [Migrating an existing setup](#migration-and-token-rotation)

| Task | What to enter with the default account and port |
| --- | --- |
| New or reinstalled OVHcloud VPS | Address, current Ed25519 host fingerprint from KVM and the new `debian` password you set in KVM. Optionally add a personal public key. |
| Update an existing VPS | Address or inventory alias. Leave the password and fingerprint blank. |
| Authorize another device | Use [Upload public SSH key](#upload-a-public-ssh-key) with the account, address and personal public key. |

**The `bootstrap_password` field is plain text.** GitHub retains it in the workflow event even though the runner masks it in logs. Use a unique temporary password. It can still grant administrator access until the workflow locks it. Use [local bootstrap](development.md#bootstrap-and-apply) if you need to keep the password out of GitHub.

Use a repository you administer, enable Actions and protect the default branch (`main` here). Restrict write and dispatch access to trusted administrators. Anyone who can select a target and authorize its fingerprint can direct a deployment to that machine. Review workflow, inventory and script changes as privileged code.

## Choose what to install

The default setup includes two integrations that use private GitHub access. Choose them before the first run.

| Feature | Default | For your own account |
| --- | --- | --- |
| Project workspaces | Clone `alx4j` repositories tagged `work` and open them in Herdr. | Set `work_repositories_owner` to your GitHub username and tag the repositories you want. Or set `work_repositories_enabled: false`. |
| Codex toolkit | Install plugins and global instructions from `alx4j/alx4j-agent-toolkit`. | Use a compatible toolkit repository and its owner, or set `agent_toolkit_enabled: false`. The Codex CLI remains available. |

Both integrations fetch `GITHUB_TOKEN` from the VPS's Doppler service and use SSH for Git. On a fresh server, configure Doppler if you enable either one. You can turn both off and still use the language tools, containers, Codex, Herdr, and Moshi. [GitHub permissions](work-repositories.md#github-access) · [Toolkit settings](agent-toolkit.md#inventory-settings) · [Doppler setup](doppler.md)

## 1. Configure GitHub

1. Open **Repository → Settings → Environments**. Create or select `bootstrap` and `development`. For **both**, under **Deployment branches and tags → Selected branches and tags**, allow only the exact trusted default branch. Allow no tags. Required approvals on `development` also apply to automatic deployments.
2. In your GitHub account, open **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**. Choose the repository owner, a short expiration and **Only select repositories**. Select just this repository. Grant **Repository permissions → Environments → Read and write**. GitHub includes read-only Metadata. Leave other optional permissions off. Obtain organization approval if required.
3. Save `GH_BOOTSTRAP_TOKEN` as an **environment secret** only in `bootstrap`, either directly or via [Doppler sync](#sync-the-token-from-doppler). Only the settings job uses it. Its permission covers all environments in the repository, including `development`.
4. Configure the following secrets and variables in `development` only. Avoid duplicate repository and organization settings with the same names.

| Name | Kind | How to set it |
| --- | --- | --- |
| `DOPPLER_TOKEN` | Secret | Read-only service token for the VPS application config. Needed for the default integrations on a new VPS. Optional when both are disabled. |
| `SUDO_PASSWORD` | Optional secret | Omit for passwordless sudo on new development accounts. For password-based sudo, choose a permanent password before the first run. For existing accounts, keep the current password. Use one line of up to 256 UTF-8 bytes. |
| `PROJECTS_DIR`, `PROJECTS_TOPIC` | Optional variables | Folder inside the development home and topic filter. Defaults are `projects` and `work`. |
| `ANSIBLE_SSH_PORT` | Optional variable | Shared existing listener, default `22`. Use inventory for exceptions. |
| `ANSIBLE_SSH_PRIVATE_KEY` | Automatic secret | The first run generates an unencrypted Ed25519 key. Later runs reuse it. Keep this secret for all servers. |
| `ANSIBLE_KNOWN_HOSTS` | Automatic variable | Verified public host keys. Each endpoint has its own entry, such as `[vps.example.com]:2222`. |

Passwordless sudo allows anyone with development account access to become root. A new account without a password also lacks password-based console login. Keep provider rescue access available. Adding `SUDO_PASSWORD` later preserves an existing managed passwordless sudo rule. [Changing sudo access](configuration.md#sudo-authentication)

### Sync the token from Doppler

If Doppler already syncs `github` to the `bootstrap` environment, keep that sync. No extra Doppler service token is needed.

1. For a new setup, open the Doppler project and choose **Options → Create Environment**. Name it `GitHub` and use its root config `github`. Store `GH_BOOTSTRAP_TOKEN` there. Keep it separate from the application config read by the VPS's `DOPPLER_TOKEN`.
2. Under **Syncs → GitHub**, authorize the Doppler GitHub app for this repository. Choose config `github`, feature **Actions**, sync target **Repository** and the repository you deploy from. Set **Environment** to `bootstrap` and **Sync Unmasked Secrets as Variables** to **No**. Choose **Create Sync**. Doppler syncs all secrets in the selected config, so keep only `GH_BOOTSTRAP_TOKEN` there.
3. In **GitHub → Settings → Environments → bootstrap → Environment secrets**, verify that `GH_BOOTSTRAP_TOKEN` appears.

Wait for the active deployment to finish before changing shared settings. The workflows serialize deployments, but GitHub's [REST API](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api#use-conditional-requests-if-appropriate) lacks conditional writes for these endpoints. Another administrator or API client could change a setting between the final check and the write.

[Doppler GitHub Actions sync](https://docs.doppler.com/docs/github-actions) · [Environment secrets](https://docs.github.com/en/rest/actions/secrets#create-or-update-an-environment-secret) · [Environment variables](https://docs.github.com/en/rest/actions/variables#update-an-environment-variable) · [Secret availability](https://docs.github.com/en/actions/reference/security/secrets#when-github-actions-reads-secrets)

## 2. Establish access

### OVHcloud Debian 13

1. Order a Debian 13 VPS with initial password access. Confirm that SSH is reachable from GitHub-hosted runners and keep provider rescue access available.
2. In OVHcloud Control Panel, select **Bare Metal Cloud → Virtual private servers → your VPS**. In the overview or **General information** tab, open **…** beside the VPS name and select **KVM**. [KVM guide](https://github.com/ovh/docs/blob/develop/pages/bare_metal_cloud/virtual_private_servers/using_kvm_for_vps/guide.en-gb.md)
3. Sign in as `debian` with the temporary password from the email link. Use that password only in KVM. At the password change prompt, enter the current password if asked, then choose and confirm a unique new password for this setup. Keep it separate from `SUDO_PASSWORD`.
4. [OVHcloud closes the first session after the change](https://github.com/ovh/docs/blob/develop/pages/bare_metal_cloud/virtual_private_servers/starting_with_a_vps/guide.en-gb.md). Reconnect in KVM as `debian` with the **new** password. If you already changed it, start here.
5. In this trusted console run the following command and copy the `SHA256:…` field including its prefix. On mobile you can also paste the whole single line ending in `(ED25519)`.

   ```bash
   ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256
   ```

6. Enter the **new** password in `bootstrap_password` below. Ansible uses it for SSH and, when needed, sudo. This workflow cannot answer interactive password change prompts. For separate initial SSH and sudo passwords use [local bootstrap](development.md#bootstrap-and-apply).
7. If you need custom integration settings, [register the server](#add-another-server) before deploying. An unlisted manual address uses role defaults. The workflow never edits inventory.

### Run Deploy VPS

Open **Actions → Deploy VPS → Run workflow** on the default branch.

| Field | Example or instruction |
| --- | --- |
| `server_address` | One IPv4 address, unbracketed IPv6 address, DNS name or inventory alias. Omit the user, port and SSH options. |
| `ssh_port` | Leave blank for inventory → `ANSIBLE_SSH_PORT` → 22. Enter 1–65535 to override this run only. |
| `bootstrap_user` | `debian` by default. Other providers may use `ubuntu` or `root`. |
| `bootstrap_password` | Current administrator password for setup only. On OVHcloud, enter the password you set in KVM. Requires `host_fingerprint`. Use one line without surrounding whitespace. It must differ from `SUDO_PASSWORD`. GitHub retains this field in event data. |
| `sudo_user` | `dev` by default. Choose a non-root user distinct from the initial password login. |
| `host_fingerprint` | Current Ed25519 SHA256 value from the trusted console for a new or reinstalled server. Entering it authorizes replacement of the saved key for this endpoint after an exact match. |
| `user_public_key` | Optional OpenSSH public key from your SSH app or workstation. Supply only the public part. |

Submit the form once and check the run summary. With a fingerprint, three jobs run in order.

1. **Resolve** (`development`) checks the scanned host key against your fingerprint before any settings change or password login.
2. **Settings** (`bootstrap`) saves the verified host in `development` and creates the shared deployment key there if needed. It removes any newly generated key files from its runner.
3. **Deploy** (`development`) reads the saved private key when the job starts, even on the first run. It establishes access and installs the tools.

The runner tests the development login and sudo first. Only an explicit public-key rejection during a manual run with a verified fingerprint permits initial login. Without a temporary password, the initial administrator must already accept the deployment key and have administrative access. The workflow preserves existing authorized keys.

After a fresh development login verifies `id -un` and sudo returns UID 0, the runner locks the **local Linux password** of the initial administrator used for password login. This affects console and password-based sudo access for that account. The account and its SSH keys remain. Regular configuration follows. The default SSH policy disables root and password login. Tool installation can fail independently of access setup.

With a personal key authorized, connect using your SSH app or `ssh dev@vps.example.com` (for another port, `ssh -p 2222 dev@vps.example.com`). Compare the client fingerprint with KVM and complete [first login](first-login.md). Without a personal key, use **Upload public SSH key** first. GitHub does not expose the runner's private key for interactive login.

## Add another server

Verify the new host in its own console. Run **Deploy VPS** with its address, current fingerprint and temporary login password. All servers share the deployment key and, if set, the development sudo password. Keep the existing known hosts and global port. Different users and host-specific settings are supported.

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

Open **Actions → Deploy VPS → Run workflow** on the default branch. Enter the address or alias and adjust the development username and port if needed. Leave `bootstrap_password` and `host_fingerprint` empty. SSH requires the saved deployment key and a matching host entry.

For address-only and automatic updates, GitHub runs just the **Deploy** job in `development`. It skips `bootstrap` and needs no `GH_BOOTSTRAP_TOKEN`.

Open a PR and review its validation results. After a merge, a successful **Validate playbooks** run for the current `main` push triggers **Deploy VPS**. The automatic run processes inventory servers one at a time using existing access only. It never attempts initial login.

| Summary | What happened | What to do |
| --- | --- | --- |
| Updated | The development account had working SSH and sudo, and the playbook completed. | Use the updated host. |
| Skipped | The access check failed. The automatic run left that server alone and continued. | Check connectivity and credentials. Use the manual form for a new host. |
| Failed | The inputs, runner, or configuration step failed. | Fix the reported cause and rerun. |

A successful job can contain skipped servers. PR validation uses test environments. Only the current, successfully validated `main` push can trigger inventory deployment. Manual and automatic deployments share one concurrency group. An active deployment runs to completion, and a newer pending run may replace an older pending one. Standard GitHub Actions usage and billing apply.

## Recover a run

Start a **new** Deploy VPS run so you can supply the right inputs for the current state of the server. If you entered a password and the workflow stopped before confirming its lock, treat it as exposed. Change any still-active password through the trusted console before retrying. This also applies if the runner found working access and left the supplied password unused.

| Where it stopped | Safe action |
| --- | --- |
| Fingerprint or network check | Confirm the address, DNS, port, firewall and installed system's Ed25519 key in KVM. Never accept a key from the failed scan. |
| GitHub settings | Check `GH_BOOTSTRAP_TOKEN` in `bootstrap`, its expiration, organization approval and permission to update `development`. Start a fresh run with the verified fingerprint. Already saved keys are reused. |
| Password change required | Complete the change in KVM, reconnect as `debian` and start a fresh run with the new password and verified fingerprint. **Re-run jobs** reuses the old inputs. |
| Initial administrator rejected the deployment key | A newly generated key is not installed on a fresh VPS. Supply the current `bootstrap_password` for `bootstrap_user` and the verified fingerprint. The development account's `SUDO_PASSWORD` cannot log in as `debian`. |
| Initial login or account creation | Verify the current initial password, SSH password access and sudo privileges. Use the same development account. Existing passwords are preserved even when key installation was interrupted. |
| Development SSH works but sudo fails | Check the current sudo method and, if needed, `SUDO_PASSWORD`. Repair sudo through a trusted administrator or rescue console. A sudo failure never triggers initial login. |
| Login works but locking was interrupted | Retry with just the address and any username or port overrides. A private marker identifies the actual initial login, UID and replacement user. A verified key login can finish the lock without reusing the password. If the UID changed, inspect the account and marker first. |
| Installation failed after access verification | Fix integration settings or other configuration and run **Deploy VPS** with the address alone. The verified access transition is independent of Java, Docker and other tools. |

### Reinstalled VPS

Confirm the reinstall and address through OVHcloud. Get the **new** fingerprint from KVM. Run **Deploy VPS** with the same address, the new fingerprint and the current temporary password. An exact fingerprint match authorizes the new key for this address and port. Other servers retain their entries. Review wildcard or marked entries manually. Reuse the shared deployment key.

### Migration and token rotation

Keep the existing deployment key, verified hosts, sudo settings and `DOPPLER_TOKEN` in `development`. Wait for active deployments to finish before changing settings.

- **From single-job Deploy VPS** — Set up `bootstrap` as [described above](#1-configure-github). Save `GH_BOOTSTRAP_TOKEN` there from its original source or [sync it from Doppler](#sync-the-token-from-doppler). Verify it appears in `bootstrap`, retire any sync of that token to `development` and remove the old copy from `development`.
- **From Initialize VPS and Deploy VPS** — Keep both environments and any existing `github` → `bootstrap` Doppler sync. Use **Deploy VPS** for both operations. For password setup, enter the temporary password in the form. Remove the unused `BOOTSTRAP_PASSWORD` secret once no other workflow needs it.
- If only `SUDO_PRIVATE_KEY` exists, restore the same unencrypted private key from your secure original as `development` → `ANSIBLE_SSH_PRIVATE_KEY`. GitHub cannot show you its value. If the original is unavailable, recover access and coordinate a separate key migration across all hosts. Verify every host before retiring the legacy secret.
- To rotate `GH_BOOTSTRAP_TOKEN`, replace it at its source, verify the sync if applicable, then revoke the old one under **Developer settings → Personal access tokens → Fine-grained tokens**. Routine deployment with a saved host key and **Upload public SSH key** work without that token.

## What runs on the controller

[Deploy VPS](../.github/workflows/deploy.yml) validates the checked-out playbooks and runs the [deployment adapter](../scripts/github-deploy.py) with a one-host inventory, strict host checking and separate SSH control paths. Only routine configuration receives the Doppler service token. [Job details](development.md#github-actions-entry-points) · [Test coverage](development.md#verification)
