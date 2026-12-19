# How updates work

Each deployment looks up the latest stable releases. **Rerunning the same playbook can install newer tools.** A new upstream release alone does not trigger a deployment.

## Update one VPS now

[Run Deploy VPS](github-deployment.md#update-one-server) with the server address or alias. Leave the password and fingerprint blank. Locally, [run `site.yml` with `--limit`](development.md#configure-or-update-the-server).

Open a fresh shell and check the version, for example `go version` or `gradle --version`. [Restart Herdr](herdr.md#versions) only after saving your work.

## Hold or roll back a tool on one VPS

In the [development inventory](../inventories/development/hosts.yml), put an exact version under your existing host in `development.hosts`. For example, to hold Gradle at 9.2.1, replace the host's `{}` with this indented setting.

```yaml
dev@vps.example.com:
  dev_host_gradle_version: "9.2.1"
```

- **Change or roll back** by entering a different available release and deploying again. Reverting a commit that still uses `latest` will look up the newest version again.
- **Resume updates** by setting the value to `"latest"` or removing the override. Keep the host entry, using `{}` if it has no other settings.

Use the lowercase tool name in `dev_host_<tool>_version`. [See all settings](../roles/dev_host/defaults/main.yml)

- For Gradle, Go, Rust, rustup, Serena, Codex, Herdr and Bun, use the quoted release number without a leading `v`.
- For `dev_host_gopls_version`, keep the leading `v` and choose a release compatible with your Go version.
- For `dev_host_java_version`, use the full Zulu identifier from `sdk list java`. The default tracks the newest [Zulu 25 LTS build](configuration.md#java-selection).

## Check a change before rollout

[Pull request checks](development.md#verification) use disposable machines. The second playbook run must report zero changes. CI and deployment look up releases separately.

Once the current push to `main` passes validation, **Deploy VPS** tries every registered server. The override applies only to its host. Check [each server's result](github-deployment.md#update-all-registered-servers), including skips.

## Retry or reinstall

- If a run reports `Cannot resolve` for a tool, retry when its release source recovers or [select an exact version](#hold-or-roll-back-a-tool-on-one-vps). After SSH and sudo are verified, [retry with the address alone](#update-one-vps-now).
- After an OS reinstall, [verify the new fingerprint and restore access](github-deployment.md#reinstalled-vps). A fresh install uses your inventory overrides and current releases for `latest`.

## What updates separately

- SDKMAN uses its current official installer on first setup and runs `sdk selfupdate` on later deployments. Moshi installs the current release when missing, then uses its own updater. APT follows the distribution's unattended upgrade policy.
- jenv, the Herdr title plugin and [TokenEconomizer](tokeneconomizer.md) use reviewed Git commits. The [Codex toolkit](agent-toolkit.md) follows its own `main` branch.
- Ansible and its collections use fixed versions. [Dependabot](../.github/dependabot.yml) checks Python packages and GitHub Actions weekly.

Downloads rely on upstream HTTPS. The project keeps no installer checksums. TLS certificate checks, SDKMAN's own validation and SSH host fingerprint checks stay enabled.
