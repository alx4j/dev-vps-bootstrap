"""Verify one SSH endpoint and manage development settings from isolated jobs."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.request import build_opener, HTTPRedirectHandler, Request

KEY = "ANSIBLE_SSH_PRIVATE_KEY"
PASSWORD = "BOOTSTRAP_PASSWORD"
HOSTS = "ANSIBLE_KNOWN_HOSTS"
API_ERROR = "Cannot verify GitHub settings. Check the bootstrap token, Environments permission and API availability."
RECOVERY = ("Check development → BOOTSTRAP_PASSWORD. Delete it manually only if it still belongs to "
            "the completed handoff. Do not retry password login.")


def output(name, value):
    if "\n" in value or "\r" in value:
        raise ValueError("Invalid job output.")
    with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
        print(f"{name}={value}", file=stream)


def fingerprint(key):
    result = subprocess.run(["ssh-keygen", "-lf", "-", "-E", "sha256"], input=key + "\n",
                            text=True, capture_output=True, timeout=10)
    if result.returncode or len(result.stdout.splitlines()) != 1:
        raise ValueError("Invalid OpenSSH host key. Inspect ANSIBLE_KNOWN_HOSTS.")
    return result.stdout.split()[1]


def verify_host(address, port, expected, previous):
    for value in [expected] + ([previous] if previous else []):
        if not isinstance(value, str) or not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", value):
            raise ValueError("Copy the SHA256 Ed25519 host fingerprint from the provider console.")
    scan = subprocess.run(["ssh-keyscan", "-T", "8", "-p", str(port), "-t", "ed25519", address],
                          text=True, capture_output=True, timeout=20)
    rows = [line.split() for line in scan.stdout.splitlines() if line and not line.startswith("#")]
    if scan.returncode or not rows or any(len(row) != 3 or row[1] != "ssh-ed25519" for row in rows):
        raise ValueError("Cannot scan Ed25519 host key. Check address, port, firewall and SSH service.")
    keys = {" ".join(row[1:]) for row in rows}
    if len(keys) != 1 or fingerprint(rows[0][1] + " " + rows[0][2]) != expected:
        raise ValueError("Host fingerprint mismatch. Stop and verify the VPS through the provider console.")
    host = address.lower() if port == 22 else f"[{address.lower()}]:{port}"
    return f"{host} {keys.pop()}"


def matching_lines(contents, host):
    # Let OpenSSH resolve patterns, comma-separated names and hashed hosts.
    result = subprocess.run(["ssh-keygen", "-F", host, "-f", "/dev/stdin"], input=contents,
                            text=True, capture_output=True, timeout=10)
    if result.returncode == 1 and not result.stdout and not result.stderr:
        return set()
    indices = {int(number) - 1 for number in re.findall(r"^# Host .* found: line (\d+)", result.stdout, re.M)}
    if result.returncode or result.stderr or not indices:
        raise ValueError("Cannot match OpenSSH entries. Inspect ANSIBLE_KNOWN_HOSTS.")
    return indices


def merge_hosts(contents, verified, previous):
    if not re.fullmatch(r"[^\s]+ ssh-ed25519 [a-zA-Z0-9+/]+={0,2}", verified):
        raise ValueError("Missing or invalid verification result. Restart Initialize VPS.")
    host, key = verified.split(" ", 1)
    fingerprint(key)
    lines = contents.splitlines(keepends=True)
    matches = matching_lines(contents, host) if contents else set()
    already_verified = any(" ".join(lines[i].split()[1:3]) == key for i in matches)
    status = "Added"
    for index, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        fields = line.split()
        marked = fields[0].startswith("@")
        if marked:
            fields = fields[1:]
        if len(fields) < 3:
            raise ValueError("Malformed known_hosts entry. Inspect ANSIBLE_KNOWN_HOSTS.")
        old_key = " ".join(fields[1:3])
        old = fingerprint(old_key)
        if index not in matches:
            continue
        if marked or any(c in fields[0] for c in "*?!"):
            raise ValueError("A marked or wildcard host entry matches. Review it manually before initializing.")
        if already_verified and fields[1] != "ssh-ed25519":
            continue
        if old_key == key:
            status = "Unchanged"
            continue
        if len(matches) != 1 or previous != old:
            raise ValueError("Saved host key differs. Verify the reinstall and supply the old "
                             "previous_host_fingerprint or review multiple matching entries manually.")
        names = [name for name in fields[0].split(",") if name.lower() != host]
        lines[index] = line.replace(fields[0], ",".join(names), 1) if names and not fields[0].startswith("|") else ""
        status = "Replaced"
    merged = "".join(lines)
    if status != "Unchanged":
        if merged and not merged.endswith("\n"):
            merged += "\n"
        merged += verified + "\n"
    if not matching_lines(merged, host) or len(merged.encode()) > 48 * 1024:
        raise ValueError("Check known_hosts syntax and the 48 KB environment variable limit.")
    return merged, status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Settings:
    def __init__(self):
        self.token = os.environ.pop("GH_BOOTSTRAP_TOKEN", "")
        self.repo = os.environ["GITHUB_REPOSITORY"]
        if not self.token:
            raise ValueError(API_ERROR)

    def request(self, path, method="GET", body=None, expected=200):
        url = f"https://api.github.com/repos/{self.repo}/environments/development/{path}"
        request = Request(url, method=method, data=json.dumps(body).encode() if body else None,
                          headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                                   "Content-Type": "application/json", "X-GitHub-Api-Version": "2026-03-10"})
        with build_opener(NoRedirect).open(request, timeout=20) as response:
            if response.status != expected:
                raise ValueError(API_ERROR)
            if method == "GET":
                return json.load(response)

    def entries(self, kind):
        # A missing GET-by-name could also mean denied access. Require a complete list.
        limit = 30 if kind == "variables" else 100
        entries = {}
        total = None
        page = 1
        while True:
            data = self.request(f"{kind}?per_page={limit}&page={page}")
            if not isinstance(data, dict) or not isinstance(data.get(kind), list):
                raise ValueError(API_ERROR)
            if total is None:
                total = data.get("total_count")
            if type(total) is not int or data.get("total_count") != total:
                raise ValueError(API_ERROR)
            for item in data[kind]:
                name = item["name"]
                if not isinstance(name, str) or not name or name.upper() in entries:
                    raise ValueError(API_ERROR)
                if kind == "variables" and not isinstance(item["value"], str):
                    raise ValueError(API_ERROR)
                entries[name.upper()] = item
            if len(entries) == total:
                return entries
            if len(entries) > total or len(data[kind]) != limit:
                raise ValueError(API_ERROR)
            page += 1

    def ensure_key(self, secrets, existing):
        if existing != (KEY in secrets):
            raise ValueError("Deployment secret changed or has the wrong scope. Check development and restart.")
        if existing:
            return "Reused"
        if "SUDO_PRIVATE_KEY" in secrets:
            raise ValueError("Migrate the same SUDO_PRIVATE_KEY to development → ANSIBLE_SSH_PRIVATE_KEY first.")
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / "id"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)],
                           check=True, capture_output=True, timeout=15)
            if self.entries("secrets") != secrets:
                raise ValueError("Environment secrets changed. Restart Initialize VPS.")
            with key.open("rb") as stream:
                subprocess.run(["gh", "secret", "set", KEY, "--env", "development", "--repo", self.repo],
                               env={"PATH": os.environ["PATH"], "HOME": directory, "GH_TOKEN": self.token,
                                    "GH_PROMPT_DISABLED": "1"}, stdin=stream, capture_output=True,
                               timeout=30, check=True)
        return "Generated"

    def prepare(self):
        secrets = self.entries("secrets")
        variables = self.entries("variables")
        saved = variables.get(HOSTS)
        before = saved["value"] if saved else ""
        if hashlib.sha256(before.encode()).hexdigest() != os.environ["HOSTS_DIGEST"]:
            raise ValueError("Known hosts changed or have the wrong scope. Check development and restart.")
        verified = os.environ["VERIFIED_HOST"]
        merged, status = merge_hosts(before, verified, os.environ.get("PREVIOUS", ""))
        version = password_version(secrets)
        # GitHub reports metadata to second precision. Reject a password changed
        # during this run, including an update in the same second as the cutoff.
        if version and secrets[PASSWORD]["updated_at"] >= os.environ["STARTED"]:
            raise ValueError("Temporary secret changed during initialization. Restart Initialize VPS.")
        if os.environ["EXISTING_KEY"] not in ("true", "false"):
            raise ValueError("Cannot verify deployment key presence. Restart Initialize VPS.")
        key = self.ensure_key(secrets, os.environ["EXISTING_KEY"] == "true")
        output("key", key)
        if merged != before:
            if self.entries("variables").get(HOSTS) != saved:
                raise ValueError("Known hosts changed during setup. Review the variable and restart.")
            body = {"name": HOSTS, "value": merged}
            if saved:
                self.request("variables/" + HOSTS, "PATCH", body, 204)
            else:
                self.request("variables", "POST", body, 201)
        output("hosts", status)
        output("version", version)

    def cleanup(self, version):
        if not version or password_version(self.entries("secrets")) != version:
            raise ValueError("Temporary secret missing or changed.")
        self.request("secrets/" + PASSWORD, "DELETE", expected=204)


def password_version(secrets):
    if PASSWORD not in secrets:
        return ""
    secret = secrets[PASSWORD]
    times = [secret["created_at"], secret["updated_at"]]
    if not all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", stamp) for stamp in times):
        raise ValueError(API_ERROR)
    return "/".join(times)


if __name__ == "__main__":
    cleanup = sys.argv[1:] == ["cleanup"]
    try:
        if cleanup:
            Settings().cleanup(os.environ["PASSWORD_VERSION"])
        elif sys.argv[1:] == ["prepare"]:
            Settings().prepare()
        else:
            raise ValueError("Select prepare or cleanup.")
    except (OSError, KeyError, TypeError, IndexError, subprocess.SubprocessError, json.JSONDecodeError):
        sys.exit(API_ERROR + (" " + RECOVERY if cleanup else ""))
    except ValueError as error:
        sys.exit(str(error) + (" " + RECOVERY if cleanup else ""))
