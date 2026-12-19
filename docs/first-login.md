# Your first login after bootstrap

## Connect over SSH

Use the device whose public key you supplied to **Deploy VPS**. If you skipped that field or are on a new device, [upload its public key](github-deployment.md#upload-a-public-ssh-key) first. GitHub keeps its own deployment key private.

1. In your SSH app, enter the server address, the development username (default `dev`) and the SSH port (default `22`). Select your personal key. From a terminal, replace the example hostname in this command.

   ```bash
   ssh dev@vps.example.com
   ```

   For a server listening on port 2222, use `ssh -p 2222 dev@vps.example.com`.

2. Before accepting a new host key, compare its Ed25519 fingerprint with the one from the [provider console](github-deployment.md#ovhcloud-debian-13). Stop if they differ.
3. Run `whoami` on the VPS. You should see your development username. If SSH rejects your key, [check the account and key](github-deployment.md#my-device-cannot-sign-in).

## Open a project

Start Herdr in the projects folder on the VPS.

```bash
cd "$PROJECTS_DIR"
herdr
```

Pick a project in the sidebar. If you disabled project sync, clone a repository and [create its workspace](herdr.md#open-a-project-workspace). Start a build, then press **Ctrl-B, Q** to detach. Run `herdr` again to return to the same terminal.

Continue with any tools you use — [Codex](#sign-in-to-codex), [TokenEconomizer](#approve-tokeneconomizer-hooks), [ClickUp](#authorize-clickup-mcp) or [Moshi](#pair-moshi-with-the-qr-code).

## Sign in to Codex

Run this in your project terminal and follow the device authorization instructions in your browser.

```bash
codex login --device-auth
```

Start `codex`. Enter `/mcp` to check that [Serena](development.md#navigate-a-project-with-serena) is available for this checkout.

## Approve TokenEconomizer hooks

Review the hooks when Codex prompts you, or open `/hooks`. After approving them, exit Codex and start a new session so the startup hook runs. Enter `$tokeneconomizer:status` at the Codex prompt. [Plugin settings and usage](tokeneconomizer.md)

## Authorize ClickUp MCP

1. If `~/.codex/config.toml` has no `[mcp_servers.clickup]` section, add it.

   ```toml
   [mcp_servers.clickup]
   url = "https://mcp.clickup.com/mcp"
   ```

2. From the VPS shell, start authorization.

   ```bash
   codex mcp login clickup --no-browser
   ```

3. Open the printed URL in your browser. Select the intended ClickUp Workspace and approve access. Paste the callback URL into the waiting VPS terminal. Keep it private.
4. Start Codex and ask it to identify the signed-in user through ClickUp MCP. Codex reuses this authorization independently of any API token in Doppler.

## Pair Moshi with the QR code

1. Run `moshi-hook host setup` in a private SSH session and review the proposed changes. Keep the terminal open on a screen you can scan with your phone.
2. In Moshi, choose **Easy Pair** and scan the QR code. **Anyone who scans it before it expires can gain SSH access.** Keep it out of screenshots, logs and workflow output.
3. Run `moshi-hook doctor`. If it reports missing hook pairing, complete **Agent Hooks** pairing in the app to receive agent events.
4. Open Moshi's **Herdr** tab and select your workspace. [Find a missing session](herdr.md#find-a-missing-session)

Easy Pair keeps the private key on the phone and adds its public key to `~/.ssh/authorized_keys` on the VPS. Existing keys and pairing survive routine deployments. [Moshi Easy Pair](https://getmoshi.app/docs/install#easy-pair-the-host) · [Host readiness](https://getmoshi.app/docs/skill#host-readiness)
