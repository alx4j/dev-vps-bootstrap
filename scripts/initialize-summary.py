"""Render only the allowlisted non-secret results of Initialize VPS."""

import json
import os

jobs = json.loads(os.environ["RESULTS"])
target = jobs["resolve"]["outputs"]
settings = jobs["prepare"]["outputs"]
access = jobs["initialize"]["outputs"]
ready = bool(access.get("lock"))
cleanup = jobs["cleanup"]["result"]
deploy = jobs["deploy"]["result"]

if not target.get("verified"):
    next_step = "Check inputs, environment settings, connectivity and the console fingerprint."
elif not settings.get("hosts"):
    next_step = "Review the bootstrap token and saved host keys before retrying."
elif not ready:
    next_step = access.get("error") or "Check SSH, sudo and the pending handoff. Retry Initialize VPS."
elif access.get("used") == "true" and cleanup != "success":
    next_step = "Access verified. Check development and remove only the used temporary secret manually."
    if deploy != "success":
        next_step += " Fix deployment errors and run Deploy VPS."
elif jobs["initialize"]["result"] != "success":
    next_step = "Access verified. Retry Upload public SSH key and run Deploy VPS."
elif deploy != "success":
    next_step = "Access verified. Fix configuration errors and retry Deploy VPS."
else:
    next_step = "Access verified and deployment completed."

skipped = "Not completed — see guidance above"
rows = {
    "Server address": target.get("address"),
    "SSH port": target.get("port"),
    "Development username": target.get("user"),
    "Host fingerprint verification": "Verified" if target.get("verified") else None,
    "Deployment SSH key": settings.get("key"),
    "Known hosts": settings.get("hosts"),
    "Development account": access.get("account"),
    "Personal SSH key": access.get("personal") if os.environ["PERSONAL"] == "true" else "Not provided",
    "SSH access verification": "Verified" if ready else access.get("ssh"),
    "Sudo verification": "Verified" if ready else access.get("sudo"),
    "Initial password lock": access.get("lock"),
    "Temporary secret cleanup": ("Deleted" if cleanup == "success" else
                                 "Unused — check for a leftover secret after interruption" if access.get("used") == "false"
                                 else None),
    "Deployment result": deploy.capitalize(),
}
with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
    print(f"### Initialize VPS\n\n{next_step}\n\n| Stage | Result |\n| --- | --- |", file=summary)
    for name, result in rows.items():
        print(f"| {name} | {result or skipped} |", file=summary)
