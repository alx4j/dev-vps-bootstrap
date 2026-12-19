"""Summarize only public step results for a manual Deploy VPS run."""

import json
import os

target = json.loads(os.environ["TARGET"] or "{}") or {}
settings = json.loads(os.environ.get("SETTINGS") or "{}") or {}
access = json.loads(os.environ.get("ACCESS") or "{}") or {}
deploy = os.environ.get("DEPLOYMENT") or "skipped"
ready = bool(access.get("lock"))
saved = target.get("saved") == "true"

if not saved and not target.get("verified"):
    next_step = target.get("error") or "Check inputs and connectivity. First setup requires the console fingerprint."
elif not saved and not settings.get("hosts"):
    next_step = "Check GH_BOOTSTRAP_TOKEN in the bootstrap environment and the saved host keys in development."
elif not ready:
    next_step = access.get("error") or "Check SSH, sudo and the pending password lock."
elif deploy != "success":
    next_step = "Access verified. Fix configuration errors and retry Deploy VPS with the address alone."
else:
    next_step = "Access verified and deployment completed."

if os.environ["PASSWORD_PROVIDED"] == "true" and access.get("used") != "true":
    next_step += " GitHub retains the input. Change the supplied password in KVM if it is still active."

host_status = "Verified" if target.get("verified") else ("Use saved key" if saved else None)
if target.get("error") or access.get("host_rejected"):
    host_status = "Failed"

rows = {
    "Server address": target.get("address"),
    "SSH port": target.get("port"),
    "Development username": target.get("user"),
    "Host fingerprint": host_status,
    "Deployment SSH key": "Reused" if saved else settings.get("key"),
    "Known hosts": "Unchanged" if saved else settings.get("hosts"),
    "Development account": access.get("account"),
    "Personal SSH key": access.get("personal") if os.environ["PERSONAL"] == "true" else "Not provided",
    "SSH access verification": "Verified" if ready else access.get("ssh"),
    "Sudo verification": "Verified" if ready else access.get("sudo"),
    "Initial password lock": access.get("lock"),
    "Deployment result": deploy.capitalize(),
}
with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
    print(f"### Deploy VPS\n\n{next_step}\n\n| Stage | Result |\n| --- | --- |", file=summary)
    for name, result in rows.items():
        print(f"| {name} | {result or 'Not completed — see guidance above'} |", file=summary)
