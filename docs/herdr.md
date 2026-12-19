# Keep a project terminal running

Herdr runs your terminal on the VPS. You can disconnect from SSH or Mosh and return from another device while your build or Codex session keeps running.

## Open a project workspace

1. [Sign in over SSH](first-login.md#connect-over-ssh) as the development user. Run these commands on the VPS.

   ```bash
   cd "$PROJECTS_DIR"
   herdr
   ```

2. Select a project in the sidebar. [Project sync](work-repositories.md#project-workspaces) opens a shell in each new checkout. Run `codex`, a test or a build there.
3. Press **Ctrl-B, Q** to detach. Run `herdr` again or open Moshi's **Herdr** tab to return.

For a manual clone, replace `my-project` with the checkout's folder name and create a workspace from a VPS shell.

```bash
herdr workspace create --cwd "$PROJECTS_DIR/my-project" --label my-project --focus
```

The managed session is `default`. If you changed `work_repositories_herdr_session`, connect with `herdr --session <name>`. Sync preserves custom names and layouts. After a reboot, open Herdr or rerun sync to restore the layout. Start your processes again.

## Pair the phone once

[Pair Moshi in a private SSH session](first-login.md#pair-moshi-with-the-qr-code). Open the **Herdr** tab on the phone and select your workspace. Start Codex inside that workspace so supported Moshi events can include the terminal context.

## Find a missing session

1. Run `herdr` on the VPS to start a session. Project sync starts one automatically when it has projects to open. The separate `moshi <directory>` command starts tmux.
2. From another device, replace `your-server` with your SSH destination. These commands check the same noninteractive shell Moshi uses.

   ```bash
   ssh your-server 'herdr --version'
   ssh your-server 'moshi-hook mux ls --json'
   ```

3. Check for the installed version and a running Herdr session in the JSON output. If either command is missing, check that `~/.local/bin` is on PATH for noninteractive SSH. [Shell settings](configuration.md#go-rust-and-command-lookup)

## Window titles

Moshi uses the outer terminal title as its session label. The title plugin refreshes it when you change workspace, tab or agent. **A recent Codex or Claude prompt can appear on your phone** as a fallback title.

To check the plugin and refresh a running session, run these commands on the VPS.

```bash
bun --version
herdr plugin list
herdr plugin action invoke rjyo.window-title-sync.refresh
```

For a named session, add `--session <name>` immediately after `herdr`. [Window title plugin](https://github.com/rjyo/herdr-window-title-sync)

## Versions

[Deployments](updates.md) update Herdr and Bun to the latest stable releases by default. Ansible keeps the title plugin at a reviewed commit and preserves live sessions, other plugins and settings. Moshi uses its own updater and keeps your pairing.

To load a new Herdr binary, **save your work and finish running jobs first**. Stopping a session ends its processes. Detach and run these commands from a separate SSH shell for the default session.

```bash
herdr session stop default
herdr
```
