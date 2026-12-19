"""Resolve one verified target, initialize access, or deploy through existing keys."""

import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from vps_settings import fingerprint, output, parse_fingerprint, verify_host


INVENTORY = Path(__file__).resolve().parents[1] / "inventories/development/hosts.yml"


def public_key(private_key):
    with tempfile.NamedTemporaryFile(mode="w", prefix="ansible-public-key-") as key_file:
        key_file.write(private_key.rstrip("\n") + "\n")
        key_file.flush()
        result = subprocess.run(
            ["ssh-keygen", "-y", "-P", "", "-f", key_file.name],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
        )
    if result.returncode or not result.stdout.strip():
        raise ValueError("The deployment SSH key is invalid or requires a passphrase.")
    return " ".join(result.stdout.split()[:2])


def personal_public_key(value):
    if isinstance(value, str) and not value.strip():
        return None, None
    # Install only the key itself. A pasted comment is unnecessary in Ansible inventory.
    match = re.fullmatch(
        r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh\.com|"
        r"sk-ecdsa-sha2-nistp256@openssh\.com)[ \t]+([A-Za-z0-9+/]+={0,2})(?:[ \t]+[^\r\n\0]*)?(?:\r?\n)?",
        value if isinstance(value, str) else "",
    )
    if not match:
        raise ValueError("Provide one OpenSSH public key in user_public_key.")
    key = " ".join(match.groups())
    check = subprocess.run(["ssh-keygen", "-l", "-E", "sha256", "-f", "-"], input=key + "\n", text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
    if check.returncode:
        raise ValueError("Provide a valid OpenSSH public key in user_public_key.")
    return key, check.stdout.split()[1]


def validate_sudo_user(user):
    if not isinstance(user, str) or not re.fullmatch(r"[a-z_][a-z0-9_-]*", user) or user == "root":
        raise ValueError("Provide a valid non-root sudo username.")
    return user


def password_hash(password):
    if any(character in password for character in "\r\n\0"):
        raise ValueError("SUDO_PASSWORD must be a single line without null characters.")
    # OpenSSL's passwd command otherwise truncates its input to 256 bytes.
    if len(password.encode("utf-8")) > 256:
        raise ValueError("SUDO_PASSWORD must be at most 256 UTF-8 bytes.")
    result = subprocess.run(
        ["openssl", "passwd", "-6", "-stdin"], input=password + "\n",
        encoding="utf-8", stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
    )
    if result.returncode or not result.stdout.startswith("$6$"):
        raise ValueError("Could not derive the development account password hash.")
    return result.stdout.strip()


def workflow_inputs(event):
    if not isinstance(event, dict) or not isinstance(event.get("inputs"), dict):
        raise ValueError("The workflow event must contain deployment inputs.")
    return event["inputs"]


def server_address(address):
    if not isinstance(address, str) or not address:
        raise ValueError("Provide the server IP address or hostname.")
    if "%" in address and not re.fullmatch(r"[0-9a-fA-F:.]+%[A-Za-z0-9_.-]+", address):
        raise ValueError("Provide a valid IPv6 scope identifier.")
    try:
        ipaddress.ip_address(address)
    except ValueError:
        labels = address.removesuffix(".").split(".")
        valid_labels = all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in labels
        )
        if len(address) > 253 or not valid_labels:
            raise ValueError("Provide one IP address or hostname, without a port or SSH options.")
    return address


def validate_bootstrap_password(password):
    if not isinstance(password, str):
        raise ValueError("Bootstrap password must be text.")
    if password != password.strip() or any(char in password for char in "\0\r\n"):
        raise ValueError("Bootstrap password must be one line without surrounding whitespace or null characters.")


def load_inventory():
    if not INVENTORY.is_file():
        raise ValueError("The development inventory is missing.")
    result = subprocess.run(
        ["ansible-inventory", "-i", str(INVENTORY), "--list"],
        text=True, capture_output=True, timeout=30, check=False,
        env={name: os.environ[name] for name in (
            "PATH", "HOME", "LANG", "ANSIBLE_CONFIG", "ANSIBLE_COLLECTIONS_PATH", "ANSIBLE_LOCAL_TEMP",
        ) if name in os.environ},
    )
    if result.returncode:
        raise ValueError("Could not resolve the development inventory.")
    inventory = json.loads(result.stdout)
    if not isinstance(inventory, dict):
        raise ValueError("The inventory must define the development group.")
    if "development" not in inventory:
        # Ansible omits empty groups but keeps their names in parent children.
        declared = any("development" in group.get("children", [])
                       for name, group in inventory.items() if name != "_meta" and isinstance(group, dict))
        if not declared:
            raise ValueError("The inventory must define the development group.")
        inventory["development"] = {}
    return inventory


def resolve_target(address, user):
    matches = [
        (name, variables) for name, variables in inventory_targets(load_inventory()).values()
        if address in (name, variables["ansible_host"])
    ]
    if len(matches) > 1:
        account_matches = [match for match in matches if match[1]["sudo_user"] == user]
        if len(account_matches) != 1:
            raise ValueError("The server address matches multiple inventory entries; use a unique hostname and sudo user.")
        return account_matches[0]
    return matches[0] if matches else ("dev01", {"ansible_host": server_address(address)})


def development_hosts(inventory):
    hosts = set()
    visited = set()
    pending = ["development"]
    while pending:
        group = pending.pop()
        if group not in visited:
            visited.add(group)
            hosts.update(inventory.get(group, {}).get("hosts", []))
            pending.extend(inventory.get(group, {}).get("children", []))
    return sorted(hosts)


def inventory_targets(inventory):
    hostvars = inventory.get("_meta", {}).get("hostvars", {})
    targets = {}
    for entry in development_hosts(inventory):
        user, separator, name = entry.partition("@")
        if not separator:
            raise ValueError("Use sudo_user@hostname for each development inventory entry.")
        validate_sudo_user(user)
        variables = hostvars.get(entry, {})
        # An alias may contain underscores when ansible_host provides the address.
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
            server_address(name)
        address = server_address(variables.get("ansible_host", name))
        targets[entry] = (name, {**variables, "ansible_host": address, "sudo_user": user})
    return targets


def ssh_port(value):
    if not re.fullmatch(r"[0-9]{1,5}", str(value)):
        raise ValueError("SSH port must be an integer from 1 to 65535.")
    port = int(value)
    if not 1 <= port <= 65535:
        raise ValueError("ANSIBLE_SSH_PORT must be an integer from 1 to 65535.")
    return port


def target_port(inputs, variables, environment):
    return ssh_port(inputs.get("ssh_port") or variables.get("ansible_port", environment.get("DEPLOY_SSH_PORT") or "22"))


def prepare_environment(event, environment):
    inputs = workflow_inputs(event)
    address = server_address(inputs.get("server_address"))

    bootstrap_user = inputs.get("bootstrap_user") or "debian"
    if not isinstance(bootstrap_user, str) or not re.fullmatch(r"[a-z_][a-z0-9_-]*", bootstrap_user):
        raise ValueError("Provide a valid initial administrator username.")
    validate_bootstrap_password(inputs.get("bootstrap_password", ""))
    port = ssh_port(environment.get("DEPLOY_SSH_PORT") or "22")

    env = environment.copy()
    sudo_user = validate_sudo_user(inputs.get("sudo_user", "dev"))
    sudo_password = env.pop("SUDO_PASSWORD", "")
    env.pop("ANSIBLE_BECOME_PASS", None)
    if not env.get("DEPLOY_SSH_PRIVATE_KEY"):
        raise ValueError("Missing ANSIBLE_SSH_PRIVATE_KEY. Run Deploy VPS with the console fingerprint.")
    if not env.get("DEPLOY_KNOWN_HOSTS"):
        raise ValueError("Missing ANSIBLE_KNOWN_HOSTS. Run Deploy VPS with the console fingerprint.")

    # Do not forward unused credentials or the event-file path to Ansible.
    for name in ("BOOTSTRAP_PASSWORD", "GH_BOOTSTRAP_TOKEN", "DOPPLER_TOKEN", "DEPLOY_DOPPLER_TOKEN",
                 "GITHUB_EVENT_PATH", "GITHUB_OUTPUT", "DEPLOY_BOOTSTRAP_PASSWORD", "DEPLOY_FINISH_HANDOFF",
                 "DEPLOY_BOOTSTRAP_SECRET", "DEPLOY_BOOTSTRAP_BECOME_PASSWORD",
                 "SUDO_PASSWORD_HASH", "DEPLOY_PLAYBOOK"):
        env.pop(name, None)
    if sudo_password:
        env["ANSIBLE_BECOME_PASS"] = sudo_password
    if environment.get("DOPPLER_TOKEN"):
        env["DEPLOY_DOPPLER_TOKEN"] = environment["DOPPLER_TOKEN"]

    personal_key, fingerprint = personal_public_key(inputs.get("user_public_key", ""))
    runner_key = public_key(env["DEPLOY_SSH_PRIVATE_KEY"])
    host = {
        "ansible_host": address,
        "ansible_port": port,
        "sudo_user": sudo_user,
        "dev_host_bootstrap_user": bootstrap_user,
        "dev_host_ssh_port": port,
        "dev_host_authorized_keys": [runner_key],
    }
    if personal_key:
        host.update(user_public_key=personal_key, user_key_fingerprint=fingerprint)
    inventory = {"all": {"children": {"development": {"hosts": {"dev01": host}}}}}
    env.update({"DEPLOY_HOST": "dev01", "DEPLOY_INVENTORY": json.dumps(inventory)})
    return env


def run_playbook(env, playbook, capture_output=False):
    child_env = {**env, "DEPLOY_PLAYBOOK": playbook}
    token = child_env.pop("DEPLOY_DOPPLER_TOKEN", "")
    child_env.pop("DOPPLER_TOKEN", None)
    if playbook == "site" and token:
        child_env["DOPPLER_TOKEN"] = token
    return subprocess.run(
        [str(Path(__file__).with_name("deploy"))],
        env=child_env,
        text=True, capture_output=capture_output, check=False,
    )


def validate_initial_login(password, admin, user, sudo_password):
    validate_bootstrap_password(password)
    if not isinstance(admin, str) or not re.fullmatch(r"[a-z_][a-z0-9_-]*", admin):
        raise ValueError("Provide a valid initial administrator username.")
    if password and admin == user:
        raise ValueError("Password bootstrap requires separate initial and development accounts.")
    if password and password == sudo_password:
        raise ValueError("Use different initial and sudo passwords. Rotate the exposed password.")


def resolve_endpoint(inputs, variables, environment):
    address = variables["ansible_host"]
    port = variables["ansible_port"]
    expected = inputs.get("host_fingerprint", "")
    if inputs.get("user_public_key") and not personal_public_key(inputs["user_public_key"])[0]:
        raise ValueError("Provide a personal public key or leave the field empty.")
    key = environment.get("DEPLOY_SSH_PRIVATE_KEY")
    if key:
        public_key(key)
    elif environment.get("LEGACY_KEY"):
        raise ValueError("Migrate the same SUDO_PRIVATE_KEY to development → ANSIBLE_SSH_PRIVATE_KEY first.")
    output("address", address)
    output("port", str(port))
    output("user", inputs["sudo_user"])
    output("existing", "true" if key else "false")
    known = environment.get("DEPLOY_KNOWN_HOSTS", "")
    if expected:
        output("digest", hashlib.sha256(known.encode()).hexdigest())
        try:
            verified = verify_host(address, port, expected)
        except ValueError as error:
            # Host verification errors contain only fixed, actionable messages.
            output("error", str(error))
            raise
        output("verified", verified)
    elif not key or not known:
        raise ValueError("First setup requires the Ed25519 host fingerprint from the provider console.")
    else:
        output("saved", "true")
    return 0


def bootstrap_credentials(env, password, admin, user):
    sudo_password = env.get("ANSIBLE_BECOME_PASS")
    validate_initial_login(password, admin, user, sudo_password)
    bootstrap = {**env, "DEPLOY_BOOTSTRAP_PASSWORD": password}
    bootstrap.pop("ANSIBLE_BECOME_PASS", None)
    if password:
        bootstrap.pop("DEPLOY_SSH_PRIVATE_KEY", None)
    if sudo_password:
        bootstrap["SUDO_PASSWORD_HASH"] = password_hash(sudo_password)
        if env.get("GITHUB_ACTIONS") == "true":
            print("::add-mask::" + bootstrap["SUDO_PASSWORD_HASH"], flush=True)
    return bootstrap


def initial_login_error(result, password_supplied):
    # The bootstrap trace can contain credentials. Emit only fixed guidance.
    diagnostic = (result.stdout + result.stderr).lower()
    if "host key verification failed" in diagnostic or "host identification has changed" in diagnostic:
        return "SSH host key changed. Verify the current Ed25519 fingerprint in the provider console."
    if any(text in diagnostic for text in ("password has expired", "password change required",
                                             "password change is required", "required to change your password")):
        return ("Complete the required password change in KVM. Sign in again, then start a new Deploy VPS "
                "run with the new password in bootstrap_password and the verified fingerprint.")
    if result.returncode == 4:
        if "permission denied" in diagnostic:
            if not password_supplied:
                return "The administrator rejected the deployment key. Enter the current bootstrap_password and fingerprint."
            if "permission denied (publickey)." in diagnostic:
                return "SSH offers only public key login. Check the initial administrator's SSH policy in KVM."
            return "SSH rejected the initial login. Check bootstrap_user and the current password in KVM."
        return "Check the SSH address, port, firewall and service in the provider console."
    if "sudo" in diagnostic or "privilege escalation" in diagnostic:
        return "Check the initial administrator's sudo privileges and password in KVM."
    return "Check the initial administrator's privileges and the development account setup in KVM."


def initialize_access(env, initial_password, inputs):
    # An unreachable result alone also covers DNS, transport and host verification failures.
    probe = {**env, "DEPLOY_FINISH_HANDOFF": "true"}
    access = run_playbook(probe, "access", capture_output=True)
    used = False
    account = "Existing"
    diagnostic = access.stdout + access.stderr
    denied = re.search(r"Permission denied \(publickey(?:,[a-z-]+)*\)\.", diagnostic)
    personal_added = "Personal key added" in access.stdout
    first_login_failed = "Require development access before configuring" not in diagnostic
    if (inputs.get("host_fingerprint") and access.returncode == 4 and denied and first_login_failed
            and "Host key verification failed" not in diagnostic):
        print("Establishing development access through the initial administrator.", flush=True)
        credentials = bootstrap_credentials(env, initial_password, inputs["bootstrap_user"], inputs["sudo_user"])
        bootstrap = run_playbook(credentials, "bootstrap", capture_output=True)
        if bootstrap.returncode:
            message = initial_login_error(bootstrap, bool(initial_password))
            output("error", message)
            print("Initial login or account setup failed.", message, file=sys.stderr)
            return bootstrap.returncode
        personal_added = "Personal key added" in bootstrap.stdout
        used = bool(initial_password)
        if "Development account created" in bootstrap.stdout:
            account = "Created"
        output("account", account)
        if used:
            probe["DEPLOY_FINISH_HANDOFF"] = "required"
        access = run_playbook(probe, "access", capture_output=True)
    if access.returncode:
        diagnostic = access.stdout + access.stderr
        if "Host key verification failed" in diagnostic or "HOST IDENTIFICATION HAS CHANGED" in diagnostic:
            output("host_rejected", "true")
            output("error", "Host key rejected. Check DNS and the current Ed25519 fingerprint in KVM before retrying.")
        elif denied and not inputs.get("host_fingerprint"):
            output("error", "For first setup supply the verified console fingerprint and initial credentials.")
        elif access.returncode == 4:
            output("error", "Check SSH address, firewall, port and deployment key.")
        elif "Verify privilege escalation" in diagnostic and "Require administrative access" not in diagnostic:
            output("ssh", "Verified")
            output("error", "Check the current development sudo password and sudo policy.")
        elif "Lock pending bootstrap passwords" in diagnostic:
            output("ssh", "Verified")
            output("sudo", "Verified")
            output("error", "Inspect the pending lock and account UID before retrying.")
        print(access.stdout + access.stderr, file=sys.stderr)
        print("Check SSH and sudo. For first setup or a reinstall, supply the verified console fingerprint.",
              file=sys.stderr)
        return access.returncode
    output("used", "true" if used else "false")
    if not denied:
        output("account", account)
    if inputs.get("user_public_key", "").strip():
        output("personal", "Added" if personal_added else "Existing")
    output("lock", "Locked" if used or "Pending password locked" in access.stdout else "No pending handoff")
    return 0


def prepare_inventory_environment(name, variables, environment, inputs=None):
    # A temporary inventory contains one host. IPv6 colons are Ansible pattern syntax.
    alias = "dev01" if ":" in name else name
    host_inputs = {"sudo_user": variables["sudo_user"]} if inputs is None else inputs.copy()
    host_inputs["server_address"] = variables.get("ansible_host", name)
    env = prepare_environment({"inputs": host_inputs}, {
        **environment,
        "DEPLOY_SSH_PORT": str(variables.get("ansible_port", environment.get("DEPLOY_SSH_PORT") or "22")),
    })
    configured = json.loads(env["DEPLOY_INVENTORY"])["all"]["children"]["development"]["hosts"]["dev01"]
    host = {**variables, **configured,
            "ansible_user": configured["sudo_user"], "dev_host_user": configured["sudo_user"]}
    if "dev_host_passwordless_sudo" not in variables:
        # A late change to SUDO_PASSWORD cannot set an existing account's password.
        # Keep any installed sudo rule until the operator explicitly changes policy.
        host["dev_host_passwordless_sudo"] = not bool(env.get("ANSIBLE_BECOME_PASS"))
        host["dev_host_keep_sudo_rule"] = True
    elif not variables["dev_host_passwordless_sudo"] and not env.get("ANSIBLE_BECOME_PASS"):
        raise ValueError("This host requires SUDO_PASSWORD because passwordless sudo is disabled.")
    if inputs is None:
        host.pop("dev_host_bootstrap_user", None)
    host.pop("bootstrap_password_secret", None)
    env["DEPLOY_HOST"] = alias
    env["DEPLOY_INVENTORY"] = json.dumps({"all": {"children": {"development": {"hosts": {alias: host}}}}})
    return env


def update_inventory(environment):
    inventory = inventory_targets(load_inventory())
    if not inventory:
        message = "No enabled servers in the development inventory; nothing to configure."
        print(f"::notice::{message}", flush=True)
        if environment.get("GITHUB_STEP_SUMMARY"):
            with open(environment["GITHUB_STEP_SUMMARY"], "a") as report:
                report.write(message + "\n")
        return 0
    # Validate all targets and required settings before changing any server.
    targets = [(entry, prepare_inventory_environment(name, variables, environment))
               for entry, (name, variables) in inventory.items()]
    results = []
    for name, env in targets:
        print(f"Checking SSH and sudo access for {name}.", flush=True)
        access = run_playbook(env, "access", capture_output=True)
        if access.returncode:
            print(access.stdout + access.stderr, file=sys.stderr)
            # These are failed access tasks or unreachable hosts, respectively.
            # Syntax, inventory, and runner errors remain failures.
            if access.returncode in (2, 4):
                message = (f"Skipped {name}: development-account SSH/sudo access is unavailable. "
                           "Check access, or run Deploy VPS manually with the console fingerprint for first setup.")
                print(f"::warning::{message}", flush=True)
                results.append((name, "Skipped: SSH/sudo access unavailable"))
            else:
                print(f"::error::Access check could not run for {name} (exit {access.returncode}).", flush=True)
                results.append((name, "Failed: access check error"))
            continue

        print(f"Configuring {name} through existing development access.", flush=True)
        result = run_playbook(env, "site")
        if result.returncode:
            print(f"::error::Configuration failed for {name} (exit {result.returncode}).", flush=True)
            results.append((name, "Failed: configuration error"))
        else:
            results.append((name, "Updated"))

    summary = "### Inventory results\n\n| Server | Result |\n| --- | --- |\n"
    summary += "".join(f"| {name} | {result} |\n" for name, result in results)
    summary += "\nSkipped servers were left unchanged. First setup must be run manually.\n"
    print(summary, flush=True)
    if environment.get("GITHUB_STEP_SUMMARY"):
        with open(environment["GITHUB_STEP_SUMMARY"], "a") as report:
            report.write(summary)
    return int(any(result.startswith("Failed:") for _, result in results))


def upload_public_key(inputs, environment):
    user = inputs.get("username")
    if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\$?", user):
        raise ValueError("Provide the SSH username for the existing account.")
    key, fingerprint = personal_public_key(inputs.get("user_public_key", ""))
    if not key:
        raise ValueError("The upload requires a public key in user_public_key.")
    _, target = resolve_target(inputs.get("server_address"), user)
    host = {
        "ansible_host": target["ansible_host"],
        "ansible_user": user,
        "ansible_port": target_port(inputs, target, environment),
        "user_public_key": key,
        "user_key_fingerprint": fingerprint,
    }
    env = {name: environment[name] for name in (
        "PATH", "HOME", "LANG", "RUNNER_TEMP", "ANSIBLE_CONFIG", "ANSIBLE_COLLECTIONS_PATH",
        "ANSIBLE_LOCAL_TEMP", "DEPLOY_SSH_PRIVATE_KEY", "DEPLOY_KNOWN_HOSTS",
    ) if name in environment}
    env["DEPLOY_HOST"] = "upload_target"
    env["DEPLOY_INVENTORY"] = json.dumps({"development": {"hosts": {"upload_target": host}}})
    return run_playbook(env, "upload-public-key").returncode


def manual_environment(environment, variables, expected):
    # Secrets and variables are snapshotted at job start. Use only the freshly
    # verified endpoint and the private runner file when this run created a key.
    env = environment.copy()
    if expected:
        address = variables["ansible_host"].lower()
        port = variables["ansible_port"]
        host = address if port == 22 else f"[{address}]:{port}"
        verified = env.get("VERIFIED_HOST", "")
        if (not verified.startswith(host + " ssh-ed25519 ") or len(verified.splitlines()) != 1
                or fingerprint(verified.split(" ", 1)[1]) != parse_fingerprint(expected)):
            raise ValueError("Endpoint or host key changed. Recheck the console fingerprint and restart Deploy VPS.")
        env["DEPLOY_KNOWN_HOSTS"] = verified
        if env.get("GENERATED_KEY") == "true":
            key = Path(env["RUNNER_TEMP"]) / "vps-deploy-key" / "id"
            if env.get("DEPLOY_SSH_PRIVATE_KEY") or key.is_symlink() or key.stat().st_mode & 0o077:
                raise ValueError("Unexpected deployment key state. Restart Deploy VPS.")
            env["DEPLOY_SSH_PRIVATE_KEY"] = key.read_text()
    return env


def main(*, update_only=False, upload_key=False, stage="access"):
    try:
        if update_only:
            return update_inventory(dict(os.environ))
        with open(os.environ["GITHUB_EVENT_PATH"]) as event_file:
            inputs = workflow_inputs(json.load(event_file))
        if upload_key:
            return upload_public_key(inputs, os.environ)

        inputs.setdefault("sudo_user", "dev")
        inputs["bootstrap_user"] = inputs.get("bootstrap_user") or "debian"
        user = validate_sudo_user(inputs["sudo_user"])
        expected = inputs.get("host_fingerprint", "")
        password = inputs.pop("bootstrap_password", "")
        if stage != "site":
            validate_initial_login(password, inputs["bootstrap_user"], user, os.environ.get("SUDO_PASSWORD"))
            if password and not expected:
                raise ValueError("Supply the verified console fingerprint with the initial password.")
        name, variables = resolve_target(inputs.get("server_address"), user)
        port = target_port(inputs, variables, os.environ)
        variables = {**variables, "ansible_port": port}
        if stage == "resolve":
            return resolve_endpoint(inputs, variables, os.environ)

        environment = manual_environment(dict(os.environ), variables, expected)
        if stage == "site":
            inputs.pop("user_public_key", None)
        env = prepare_inventory_environment(name, variables, environment, inputs=inputs)
        if stage == "access":
            return initialize_access(env, password, inputs)
        print("Configuring the server through development-user SSH key access.", flush=True)
        return run_playbook(env, "site").returncode
    except (OSError, KeyError, json.JSONDecodeError, subprocess.TimeoutExpired):
        print("Could not prepare deployment inputs or run the deployment tools.", file=sys.stderr)
        return 1
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    args = sys.argv[1:]
    if args in (["--resolve"], ["--access"], ["--site"]):
        raise SystemExit(main(stage=args[0][2:]))
    if args not in (["--update-inventory"], ["--upload-public-key"]):
        raise SystemExit("Unsupported workflow runner argument.")
    raise SystemExit(main(update_only=args == ["--update-inventory"], upload_key=args == ["--upload-public-key"]))
