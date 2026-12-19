"""Verify workflow inputs and credential routing before invoking Ansible."""

import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import vps_settings
PUBLIC_KEY = "ssh-ed25519 " + base64.b64encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + bytes(range(32))).decode()
SPEC = importlib.util.spec_from_file_location("github_deploy", ROOT / "scripts/github-deploy.py")
DEPLOY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DEPLOY)


class GitHubDeploymentTests(unittest.TestCase):
    def setUp(self):
        self.event = {"inputs": {
            "server_address": "192.0.2.10",
            "sudo_user": "deploymenttest",
            "bootstrap_user": "ubuntu",
        }}
        self.env = {
            "SUDO_PASSWORD": "development password placeholder",
            "DEPLOY_SSH_PRIVATE_KEY": "private key placeholder",
            "DEPLOY_KNOWN_HOSTS": "verified host key placeholder",
            "DOPPLER_TOKEN": "unused token placeholder",
            "GITHUB_EVENT_PATH": "/event/path/placeholder",
        }
        self.key = patch.object(DEPLOY, "public_key", return_value="ssh-ed25519 public-key-placeholder").start()
        self.hash = patch.object(DEPLOY, "password_hash", return_value="$6$hash-placeholder").start()
        self.addCleanup(patch.stopall)

    def test_builds_single_host_inventory_and_separates_credentials(self):
        env = DEPLOY.prepare_environment(self.event, self.env)
        host = json.loads(env["DEPLOY_INVENTORY"])["all"]["children"]["development"]["hosts"]
        self.assertEqual(list(host), ["dev01"])
        self.assertEqual(host["dev01"], {
            "ansible_host": "192.0.2.10", "ansible_port": 22, "sudo_user": "deploymenttest",
            "dev_host_bootstrap_user": "ubuntu", "dev_host_ssh_port": 22,
            "dev_host_authorized_keys": ["ssh-ed25519 public-key-placeholder"],
        })
        self.assertEqual(env["DEPLOY_HOST"], "dev01")
        self.assertEqual(env["ANSIBLE_BECOME_PASS"], self.env["SUDO_PASSWORD"])
        for name in ("SUDO_PASSWORD", "DOPPLER_TOKEN", "GITHUB_EVENT_PATH", "SUDO_PASSWORD_HASH", "DEPLOY_BOOTSTRAP_PASSWORD"):
            self.assertNotIn(name, env)
        for name in ("SUDO_PASSWORD", "DEPLOY_SSH_PRIVATE_KEY", "DEPLOY_KNOWN_HOSTS", "DOPPLER_TOKEN", "GITHUB_EVENT_PATH"):
            self.assertNotIn(self.env[name], env["DEPLOY_INVENTORY"])
        self.hash.assert_not_called()
        self.key.assert_called_once_with(self.env["DEPLOY_SSH_PRIVATE_KEY"])

    def test_initial_probe_environment_drops_stale_credentials_and_playbook(self):
        self.env.update(SUDO_PASSWORD_HASH="stale hash", DEPLOY_BOOTSTRAP_PASSWORD="stale password",
                        DEPLOY_BOOTSTRAP_SECRET="saved bootstrap password placeholder",
                        DEPLOY_BOOTSTRAP_BECOME_PASSWORD="stale sudo", ANSIBLE_BECOME_PASS="stale dev",
                        DEPLOY_PLAYBOOK="bootstrap")
        env = DEPLOY.prepare_environment(self.event, self.env)
        self.assertEqual(env["ANSIBLE_BECOME_PASS"], self.env["SUDO_PASSWORD"])
        for name in ("SUDO_PASSWORD", "SUDO_PASSWORD_HASH", "DEPLOY_BOOTSTRAP_PASSWORD", "DEPLOY_PLAYBOOK",
                     "DEPLOY_BOOTSTRAP_SECRET",
                     "DEPLOY_BOOTSTRAP_BECOME_PASSWORD", "GITHUB_EVENT_PATH", "DOPPLER_TOKEN"):
            self.assertNotIn(name, env)
        self.hash.assert_not_called()

    def test_missing_doppler_token_does_not_reuse_a_stale_forwarding_variable(self):
        self.env.pop("DOPPLER_TOKEN")
        self.env["DEPLOY_DOPPLER_TOKEN"] = "stale token placeholder"
        env = DEPLOY.prepare_environment(self.event, self.env)
        self.assertNotIn("DEPLOY_DOPPLER_TOKEN", env)

    def test_projects_settings_reach_manual_and_automatic_playbooks(self):
        self.env["PROJECTS_DIR"] = "work-projects"
        self.env["PROJECTS_TOPIC"] = "server-projects"
        environments = (
            DEPLOY.prepare_environment(self.event, self.env),
            DEPLOY.prepare_inventory_environment("dev01", {"ansible_host": "192.0.2.10", "sudo_user": "tester"}, self.env),
        )
        for env in environments:
            with patch.object(DEPLOY.subprocess, "run") as run:
                DEPLOY.run_playbook(env, "site")
                self.assertEqual(run.call_args.kwargs["env"]["PROJECTS_DIR"], "work-projects")
                self.assertEqual(run.call_args.kwargs["env"]["PROJECTS_TOPIC"], "server-projects")

    def test_doppler_token_reaches_only_the_site_playbook(self):
        env = DEPLOY.prepare_environment(self.event, self.env)
        for playbook in ("access", "bootstrap", "site"):
            with self.subTest(playbook=playbook), patch.object(DEPLOY.subprocess, "run") as run:
                DEPLOY.run_playbook(env, playbook)
                child = run.call_args.kwargs["env"]
                self.assertNotIn("DEPLOY_DOPPLER_TOKEN", child)
                self.assertNotIn(self.env["DOPPLER_TOKEN"], child["DEPLOY_INVENTORY"])
                if playbook == "site":
                    self.assertEqual(child["DOPPLER_TOKEN"], self.env["DOPPLER_TOKEN"])
                else:
                    self.assertNotIn("DOPPLER_TOKEN", child)

    def test_valid_addresses_and_nondefault_port(self):
        self.env["DEPLOY_SSH_PORT"] = "2222"
        for address in ("2001:db8::10", "vps.example.com", "vps.example.com."):
            with self.subTest(address=address):
                self.event["inputs"]["server_address"] = address
                env = DEPLOY.prepare_environment(self.event, self.env)
                host = json.loads(env["DEPLOY_INVENTORY"])["all"]["children"]["development"]["hosts"]["dev01"]
                self.assertEqual(host["ansible_host"], address)
                self.assertEqual(host["ansible_port"], 2222)
                self.assertEqual(host["dev_host_ssh_port"], 2222)

    def test_manual_and_automatic_runs_preserve_the_same_host_configuration(self):
        variables = {
            "ansible_host": "192.0.2.10", "ansible_port": 2222,
            "dev_host_projects_dir": "work", "dev_host_go_version": "1.27.3",
            "dev_host_bootstrap_user": "staleuser", "bootstrap_password_secret": "UNUSED",
            "ansible_user": "staleuser", "dev_host_user": "staleuser", "sudo_user": "deploymenttest",
        }
        self.env["DEPLOY_SSH_PORT"] = "22"
        automatic = DEPLOY.prepare_inventory_environment("demo", variables, self.env)
        manual = DEPLOY.prepare_inventory_environment("demo", variables, self.env, inputs=self.event["inputs"])
        hosts = [json.loads(env["DEPLOY_INVENTORY"])["all"]["children"]["development"]["hosts"]["demo"]
                 for env in (automatic, manual)]
        self.assertEqual(hosts[1].pop("dev_host_bootstrap_user"), "ubuntu")
        self.assertEqual(hosts[0], hosts[1])
        self.assertEqual(hosts[1]["ansible_port"], 2222)
        self.assertEqual(hosts[1]["dev_host_projects_dir"], "work")
        self.assertEqual(hosts[1]["dev_host_go_version"], "1.27.3")
        self.assertEqual(hosts[1]["ansible_user"], "deploymenttest")
        self.assertEqual(hosts[1]["dev_host_user"], "deploymenttest")
        self.assertNotIn("bootstrap_password_secret", hosts[1])

    def test_missing_bootstrap_fields_default_to_debian(self):
        del self.event["inputs"]["bootstrap_user"]
        del self.event["inputs"]["sudo_user"]
        env = DEPLOY.prepare_environment(self.event, self.env)
        self.assertNotIn("DEPLOY_BOOTSTRAP_PASSWORD", env)
        host = json.loads(env["DEPLOY_INVENTORY"])["all"]["children"]["development"]["hosts"]["dev01"]
        self.assertEqual(host["dev_host_bootstrap_user"], "debian")
        self.assertEqual(host["sudo_user"], "dev")

    def test_manual_form_selects_account_even_when_inventory_names_another_user(self):
        variables = {"ansible_host": "192.0.2.10", "sudo_user": "registered"}
        for inputs, expected in (({}, "dev"), ({"sudo_user": "operator"}, "operator")):
            env = DEPLOY.prepare_inventory_environment("demo", variables, self.env, inputs=inputs)
            host = json.loads(env["DEPLOY_INVENTORY"])["all"]["children"]["development"]["hosts"]["demo"]
            self.assertEqual((host["ansible_user"], host["dev_host_user"], host["sudo_user"]),
                             (expected, expected, expected))

    def test_personal_key_is_added_separately_and_deduplicated_by_key_material(self):
        self.event["inputs"]["user_public_key"] = PUBLIC_KEY + " workstation\n"
        for runner_key in ("ssh-ed25519 runner", PUBLIC_KEY + " runner"):
            self.key.return_value = runner_key
            env = DEPLOY.prepare_environment(self.event, self.env)
            host = json.loads(env["DEPLOY_INVENTORY"])["all"]["children"]["development"]["hosts"]["dev01"]
            self.assertEqual(host["dev_host_authorized_keys"], [runner_key])
            self.assertEqual(host["user_public_key"], PUBLIC_KEY)
            self.assertEqual(host["user_key_fingerprint"], vps_settings.fingerprint(PUBLIC_KEY))

    def test_password_handoff_requires_separate_accounts_and_passwords(self):
        for admin, password in (("dev", "initial"), ("root", self.env["SUDO_PASSWORD"]),
                                ("root", " padded "), ("root", "bad\0value"), ("root", "bad\nline")):
            with self.subTest(admin=admin), self.assertRaises(ValueError):
                DEPLOY.bootstrap_credentials({"ANSIBLE_BECOME_PASS": self.env["SUDO_PASSWORD"]}, password, admin, "dev")
        self.hash.assert_not_called()
        self.key.assert_not_called()

    def test_rejects_unsafe_or_malformed_inputs_before_key_processing(self):
        cases = {
            "server_address": ["", "user@host", "host:22", "$(id)", "host\nother", "--help", [], "a" * 64,
                               "host..", "fe80::1%eth0\nother"],
            "bootstrap_user": ["--help", "root; id", ["root"]],
            "bootstrap_password": [" padded ", "bad\0value", []],
            "user_public_key": [[], "key file", "ssh-ed25519 YmFk", PUBLIC_KEY + "\n" + PUBLIC_KEY,
                                'command="false" ' + PUBLIC_KEY, "-----BEGIN OPENSSH PRIVATE KEY-----"],
        }
        for name, values in cases.items():
            for value in values:
                with self.subTest(name=name):
                    event = {"inputs": {**self.event["inputs"], name: value}}
                    with self.assertRaises(ValueError):
                        DEPLOY.prepare_environment(event, self.env)
        self.key.assert_not_called()

    def test_missing_saved_settings_and_invalid_ports_fail_early(self):
        for name in ("DEPLOY_SSH_PRIVATE_KEY", "DEPLOY_KNOWN_HOSTS"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                DEPLOY.prepare_environment(self.event, {**self.env, name: ""})
        for port in ("0", "65536", "bad", "22; id"):
            with self.subTest(port=port), self.assertRaises(ValueError):
                DEPLOY.prepare_environment(self.event, {**self.env, "DEPLOY_SSH_PORT": port})
        self.key.assert_not_called()

    def test_passwordless_sudo_uses_no_hash_and_preserves_a_managed_rule_on_later_runs(self):
        target = {"ansible_host": "192.0.2.10", "sudo_user": "dev"}
        env = DEPLOY.prepare_inventory_environment("demo", target, {
            **self.env, "SUDO_PASSWORD": "", "SUDO_PASSWORD_HASH": "stale", "ANSIBLE_BECOME_PASS": "stale",
        })
        host = json.loads(env["DEPLOY_INVENTORY"])["all"]["children"]["development"]["hosts"]["demo"]
        self.assertTrue(host["dev_host_passwordless_sudo"])
        self.assertNotIn("ANSIBLE_BECOME_PASS", env)
        bootstrap = DEPLOY.bootstrap_credentials(env, "initial", "debian", "dev")
        self.assertNotIn("SUDO_PASSWORD_HASH", bootstrap)
        self.assertNotIn("DEPLOY_SSH_PRIVATE_KEY", bootstrap)
        self.hash.assert_not_called()
        env = DEPLOY.prepare_inventory_environment("demo", target, self.env)
        host = json.loads(env["DEPLOY_INVENTORY"])["all"]["children"]["development"]["hosts"]["demo"]
        self.assertFalse(host["dev_host_passwordless_sudo"])
        self.assertTrue(host["dev_host_keep_sudo_rule"])
        with self.assertRaisesRegex(ValueError, "requires SUDO_PASSWORD"):
            DEPLOY.prepare_inventory_environment("demo", {**target, "dev_host_passwordless_sudo": False},
                                                 {**self.env, "SUDO_PASSWORD": ""})

    def test_invalid_sudo_user_stops_before_key_processing(self):
        for username in ("", "root", "user name", "-option", "user; id", "$(id)", "user\nother", None, []):
            with self.subTest(username=username), self.assertRaisesRegex(ValueError, "non-root sudo username"):
                DEPLOY.prepare_environment({"inputs": {**self.event["inputs"], "sudo_user": username}}, self.env)
        self.key.assert_not_called()

    def test_malformed_event_has_a_static_error(self):
        for event in (None, [], {}, {"inputs": "unexpected"}):
            with self.assertRaisesRegex(ValueError, "workflow event must contain deployment inputs"):
                DEPLOY.prepare_environment(event, self.env)


class InventoryLoadingTests(unittest.TestCase):
    def test_explicit_empty_development_group_is_preserved(self):
        resolved = {"_meta": {"hostvars": {}}, "all": {"children": ["ungrouped", "development"]}}
        result = subprocess.CompletedProcess([], 0, json.dumps(resolved), "")
        with patch.object(DEPLOY.subprocess, "run", return_value=result):
            inventory = DEPLOY.load_inventory()
        self.assertEqual(DEPLOY.development_hosts(inventory), [])

    def test_missing_development_group_is_still_an_error(self):
        resolved = {"_meta": {"hostvars": {}}, "all": {"children": ["ungrouped"]}}
        result = subprocess.CompletedProcess([], 0, json.dumps(resolved), "")
        with patch.object(DEPLOY.subprocess, "run", return_value=result), self.assertRaisesRegex(ValueError, "must define"):
            DEPLOY.load_inventory()


class InventoryTargetTests(unittest.TestCase):
    def test_port_precedence_and_no_global_port_mutation(self):
        environment = {"DEPLOY_SSH_PORT": "2222"}
        inventory = {"ansible_port": 2223}
        self.assertEqual(DEPLOY.target_port({"ssh_port": "65535"}, inventory, environment), 65535)
        self.assertEqual(DEPLOY.target_port({"ssh_port": ""}, inventory, environment), 2223)
        self.assertEqual(DEPLOY.target_port({}, {}, environment), 2222)
        self.assertEqual(DEPLOY.target_port({}, {}, {}), 22)
        for value in ("0", "65536", "22 -v", "22\n", "2_2", "+22"):
            with self.assertRaises(ValueError):
                DEPLOY.target_port({"ssh_port": value}, inventory, environment)

    def test_registered_alias_resolves_address_and_unlisted_server_is_allowed(self):
        inventory = {
            "development": {"hosts": ["alice@first.example.com"]},
            "_meta": {"hostvars": {"alice@first.example.com": {"ansible_host": "192.0.2.20"}}},
        }
        with patch.object(DEPLOY, "load_inventory", return_value=inventory):
            for address, expected in (("first.example.com", "192.0.2.20"),
                                      ("192.0.2.20", "192.0.2.20"),
                                      ("unlisted.example.com", "unlisted.example.com")):
                name, variables = DEPLOY.resolve_target(address, "dev")
                self.assertEqual(variables["ansible_host"], expected)
                self.assertEqual(name, "dev01" if address == "unlisted.example.com" else "first.example.com")
            inventory["development"]["hosts"].append("bob@second.example.com")
            inventory["_meta"]["hostvars"]["bob@second.example.com"] = {"ansible_host": "192.0.2.20"}
            with self.assertRaisesRegex(ValueError, "multiple inventory entries"):
                DEPLOY.resolve_target("192.0.2.20", "dev")
            name, variables = DEPLOY.resolve_target("192.0.2.20", "bob")
            self.assertEqual((name, variables["sudo_user"]), ("second.example.com", "bob"))

    def test_update_supports_literal_addresses_without_host_overrides(self):
        for address in ("host.example.com", "192.0.2.20", "2001:db8::1"):
            entry = f"operator@{address}"
            targets = DEPLOY.inventory_targets({"development": {"hosts": [entry]}})
            self.assertEqual(targets[entry], (address, {"ansible_host": address, "sudo_user": "operator"}))

    def test_manual_deploy_does_not_pass_initial_credentials(self):
        event = {"inputs": {"server_address": "first.example.com", "sudo_user": "dev"}}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "event.json"
            path.write_text(json.dumps(event))
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(path),
                                       "DEPLOY_BOOTSTRAP_SECRET": "unused stale password"}, clear=True), \
                    patch.object(DEPLOY, "resolve_target", return_value=("first.example.com", {"ansible_host": "192.0.2.20"})), \
                    patch.object(DEPLOY, "prepare_inventory_environment", return_value={"PATH": "/usr/bin"}) as prepare, \
                    patch.object(DEPLOY, "initialize_access", return_value=0) as configure:
                self.assertEqual(DEPLOY.main(), 0)
                configure.assert_called_once_with({"PATH": "/usr/bin"}, "", prepare.call_args.kwargs["inputs"])
                self.assertEqual(prepare.call_args.args[:2], ("first.example.com", {"ansible_host": "192.0.2.20", "ansible_port": 22}))
                inputs = prepare.call_args.kwargs["inputs"]
                self.assertNotIn("bootstrap_password", inputs)


class PublicKeyUploadTests(unittest.TestCase):
    def setUp(self):
        self.inputs = {"username": "tester", "server_address": "test.example.com", "user_public_key": PUBLIC_KEY}
        patcher = patch.object(DEPLOY, "load_inventory", return_value={"development": {"hosts": []}})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_all_inputs_are_mandatory_and_validated_before_connecting(self):
        for field, invalid in (("username", "-option"), ("server_address", "a,b"), ("user_public_key", "invalid")):
            for value in ("", None, invalid):
                with self.subTest(field=field, value=value), patch.object(DEPLOY, "run_playbook") as run:
                    with self.assertRaises(ValueError):
                        DEPLOY.upload_public_key({**self.inputs, field: value}, {})
                    run.assert_not_called()

    def test_upload_runs_only_the_key_playbook_with_scoped_connection_settings(self):
        target = {"ansible_host": "192.0.2.5", "ansible_port": 2222, "ansible_user": "other",
                  "ansible_become": True, "ansible_connection": "local"}
        env = {"DEPLOY_SSH_PRIVATE_KEY": "runner fixture", "DEPLOY_KNOWN_HOSTS": "host fixture",
               "SUDO_PASSWORD": "unused", "DOPPLER_TOKEN": "unused", "ANSIBLE_BECOME_PASS": "unused",
               "GITHUB_EVENT_PATH": "unused"}
        with patch.object(DEPLOY, "resolve_target", return_value=("alias", target)) as resolve, \
                patch.object(DEPLOY, "run_playbook", return_value=SimpleNamespace(returncode=4)) as run:
            self.assertEqual(DEPLOY.upload_public_key(self.inputs, env), 4)
        resolve.assert_called_once_with("test.example.com", "tester")
        child, playbook = run.call_args.args
        self.assertEqual(playbook, "upload-public-key")
        self.assertEqual(set(child), {"DEPLOY_SSH_PRIVATE_KEY", "DEPLOY_KNOWN_HOSTS", "DEPLOY_INVENTORY", "DEPLOY_HOST"})
        hosts = json.loads(child["DEPLOY_INVENTORY"])["development"]["hosts"]
        self.assertEqual(list(hosts), [child["DEPLOY_HOST"]])
        host = hosts[child["DEPLOY_HOST"]]
        self.assertEqual((host["ansible_user"], host["ansible_host"], host["ansible_port"]), ("tester", "192.0.2.5", 2222))
        self.assertEqual(host["user_public_key"], PUBLIC_KEY)
        self.assertNotIn("ansible_become", host)
        self.assertNotIn("ansible_connection", host)

    def test_upload_workflow_requires_three_inputs_and_only_the_runner_key_secret(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/upload-public-key.yml").read_text())
        triggers = workflow.get("on", workflow.get(True))
        self.assertEqual(list(triggers), ["workflow_dispatch"])
        fields = triggers["workflow_dispatch"]["inputs"]
        self.assertEqual(set(fields), set(self.inputs) | {"ssh_port"})
        self.assertEqual({name for name, field in fields.items() if field["required"]}, set(self.inputs))
        job = workflow["jobs"]["upload"]
        self.assertEqual(job["environment"], "development")
        upload = job["steps"][-1]
        self.assertIn("--upload-public-key", upload["run"])
        self.assertEqual(upload["env"], {"DEPLOY_SSH_PRIVATE_KEY": "${{ secrets.ANSIBLE_SSH_PRIVATE_KEY }}",
                                         "DEPLOY_KNOWN_HOSTS": "${{ vars.ANSIBLE_KNOWN_HOSTS }}",
                                         "DEPLOY_SSH_PORT": "${{ vars.ANSIBLE_SSH_PORT }}"})


class InventoryUpdateTests(unittest.TestCase):
    def setUp(self):
        self.inventory = {
            "development": {"hosts": ["alice@first.example.com", "bob@second.example.com"]},
            "_meta": {"hostvars": {
                "alice@first.example.com": {"ansible_host": "192.0.2.20", "ansible_port": 2222,
                                      "dev_host_bootstrap_user": "debian",
                                      "bootstrap_password_secret": "BOOTSTRAP_FIRST_EXAMPLE_COM_PASSWORD",
                                      "dev_host_timezone": "Etc/UTC"},
                "bob@second.example.com": {"ansible_host": "192.0.2.21"},
            }},
        }
        self.env = {
            "SUDO_PASSWORD": "sudo password placeholder",
            "DEPLOY_SSH_PRIVATE_KEY": "private key placeholder", "DEPLOY_KNOWN_HOSTS": "host key placeholder",
            "DEPLOY_BOOTSTRAP_SECRET": "invalid initial password placeholder",
            "DEPLOY_BOOTSTRAP_PASSWORD": "stale initial password placeholder",
            "SUDO_PASSWORD_HASH": "stale hash placeholder",
        }
        self.output = io.StringIO()
        self.errors = io.StringIO()
        self.addCleanup(patch.stopall)
        patch.object(DEPLOY, "load_inventory", return_value=self.inventory).start()
        patch.object(DEPLOY, "public_key", return_value="ssh-ed25519 public-key-placeholder").start()
        self.hash = patch.object(DEPLOY, "password_hash").start()
        self.bootstrap = patch.object(DEPLOY, "initialize_access", side_effect=AssertionError("Manual setup called")).start()
        patch("sys.stdout", self.output).start()
        patch("sys.stderr", self.errors).start()

    def update(self, statuses):
        results = [subprocess.CompletedProcess([], status, "probe diagnostics\n", "") for status in statuses]
        with patch.object(DEPLOY, "run_playbook", side_effect=results) as run:
            status = DEPLOY.update_inventory(self.env)
        self.hash.assert_not_called()
        self.bootstrap.assert_not_called()
        return status, [(call.args[0]["DEPLOY_HOST"], call.args[1]) for call in run.call_args_list], run.call_args_list

    def test_unready_server_is_skipped_and_next_server_is_updated(self):
        for failure in (2, 4):
            with self.subTest(access_status=failure):
                status, calls, _ = self.update([failure, 0, 0])
                self.assertEqual(status, 0)
                self.assertEqual(calls, [("first.example.com", "access"), ("second.example.com", "access"),
                                         ("second.example.com", "site")])
        self.assertIn("::warning::Skipped alice@first.example.com", self.output.getvalue())
        self.assertIn("run Deploy VPS manually", self.output.getvalue())

    def test_ready_servers_use_only_development_access_and_preserve_host_settings(self):
        status, calls, details = self.update([0, 0, 0, 0])
        self.assertEqual(status, 0)
        self.assertEqual(calls, [(name, stage) for name in ("first.example.com", "second.example.com")
                                for stage in ("access", "site")])
        for call in details:
            env = call.args[0]
            for name in ("DEPLOY_BOOTSTRAP_SECRET", "DEPLOY_BOOTSTRAP_PASSWORD", "SUDO_PASSWORD_HASH"):
                self.assertNotIn(name, env)
                self.assertNotIn(self.env[name], env["DEPLOY_INVENTORY"])
            host = json.loads(env["DEPLOY_INVENTORY"])["all"]["children"]["development"]["hosts"][env["DEPLOY_HOST"]]
            user = "alice" if env["DEPLOY_HOST"] == "first.example.com" else "bob"
            self.assertEqual((host["ansible_user"], host["dev_host_user"], host["sudo_user"]), (user, user, user))
            self.assertNotIn("dev_host_bootstrap_user", host)
            self.assertNotIn("bootstrap_password_secret", host)
            if env["DEPLOY_HOST"] == "first.example.com":
                self.assertEqual(host["ansible_port"], 2222)
                self.assertEqual(host["dev_host_timezone"], "Etc/UTC")

    def test_configuration_failure_fails_the_run_and_continues_to_next_server(self):
        status, calls, _ = self.update([0, 2, 0, 0])
        self.assertEqual(status, 1)
        self.assertEqual(calls[-1], ("second.example.com", "site"))
        self.assertIn("Failed: configuration error", self.output.getvalue())

    def test_runner_and_validation_errors_are_failures_not_readiness_warnings(self):
        for error in (1, 99):
            with self.subTest(status=error):
                status, calls, _ = self.update([error, 0, 0])
                self.assertEqual(status, 1)
                self.assertNotIn(("first.example.com", "site"), calls)
        self.assertNotIn("::warning::", self.output.getvalue())

    def test_all_skipped_servers_are_visible_in_job_summary_without_secrets(self):
        with tempfile.TemporaryDirectory() as temporary:
            summary = Path(temporary) / "summary.md"
            self.env["GITHUB_STEP_SUMMARY"] = str(summary)
            status, calls, _ = self.update([4, 2])
            report = summary.read_text()
        self.assertEqual(status, 0)
        self.assertEqual(len(calls), 2)
        for name in self.inventory["development"]["hosts"]:
            self.assertIn(f"| {name} | Skipped:", report)
        self.assertNotIn("Updated", report)
        for name in ("SUDO_PASSWORD", "DEPLOY_BOOTSTRAP_SECRET", "DEPLOY_SSH_PRIVATE_KEY"):
            self.assertNotIn(self.env[name], report + self.output.getvalue() + self.errors.getvalue())

    def test_all_targets_are_validated_before_any_connection(self):
        variables = self.inventory["_meta"]["hostvars"]["bob@second.example.com"]
        for setting, value in (("ansible_host", "--unsafe"), ("ansible_port", 0), ("ansible_port", 65536)):
            with self.subTest(setting=setting, value=value):
                previous = variables.copy()
                variables[setting] = value
                with patch.object(DEPLOY, "run_playbook") as run, self.assertRaises(ValueError):
                    DEPLOY.update_inventory(self.env)
                run.assert_not_called()
                variables.clear()
                variables.update(previous)

    def test_unqualified_and_malformed_entries_fail_before_connecting(self):
        for entry in ("bare.example.com", "root@host", "@host", "two@users@host", "bob@--limit", "bob@"):
            self.inventory["development"]["hosts"] = ["alice@first.example.com", entry]
            with self.subTest(entry=entry), patch.object(DEPLOY, "run_playbook") as run, self.assertRaises(ValueError):
                DEPLOY.update_inventory(self.env)
            run.assert_not_called()

    def test_missing_credentials_fail_before_any_connection(self):
        for name in ("DEPLOY_KNOWN_HOSTS", "DEPLOY_SSH_PRIVATE_KEY"):
            with self.subTest(name=name), patch.object(DEPLOY, "run_playbook") as run, self.assertRaises(ValueError):
                DEPLOY.update_inventory({**self.env, name: ""})
            run.assert_not_called()

    def test_empty_inventory_reports_no_work_without_loading_credentials_or_connecting(self):
        self.inventory["development"]["hosts"] = []
        with tempfile.TemporaryDirectory() as temporary:
            summary = Path(temporary) / "summary.md"
            with patch.object(DEPLOY, "prepare_inventory_environment") as prepare, \
                    patch.object(DEPLOY, "run_playbook") as run:
                status = DEPLOY.update_inventory({"GITHUB_STEP_SUMMARY": str(summary)})
            self.assertEqual(status, 0)
            prepare.assert_not_called()
            run.assert_not_called()
            self.assertIn("No enabled servers", summary.read_text())
        self.assertIn("::notice::", self.output.getvalue())

    def test_child_groups_are_included_once_and_unrelated_hosts_are_excluded(self):
        self.inventory["development"] = {"hosts": ["first.example.com"], "children": ["region"]}
        self.inventory["region"] = {"hosts": ["first.example.com", "second.example.com"]}
        self.inventory["unrelated"] = {"hosts": ["excluded.example.com"]}
        self.assertEqual(DEPLOY.development_hosts(self.inventory), ["first.example.com", "second.example.com"])

    def test_automatic_entry_point_does_not_resolve_manual_inputs_or_initial_secrets(self):
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(DEPLOY, "resolve_target", side_effect=AssertionError("Manual credentials selected")), \
                patch.object(DEPLOY, "run_playbook", return_value=subprocess.CompletedProcess([], 4, "", "")):
            self.assertEqual(DEPLOY.main(update_only=True), 0)


class SetupSequenceTests(unittest.TestCase):
    def setUp(self):
        self.env = {"ANSIBLE_BECOME_PASS": "dev password placeholder"}
        self.output = io.StringIO()
        self.errors = io.StringIO()
        self.addCleanup(patch.stopall)
        patch("sys.stdout", self.output).start()
        patch("sys.stderr", self.errors).start()
        self.hash = patch.object(DEPLOY, "password_hash", return_value="$6$hash-placeholder").start()

    def configure(self, statuses, initial_password="initial password placeholder", **options):
        diagnostic = options.get("diagnostic", "Permission denied (publickey,password).")
        results = [subprocess.CompletedProcess([], status, diagnostic if status == 4 else "probe diagnostics", "")
                   for status in statuses]
        with patch.object(DEPLOY, "run_playbook", side_effect=results) as run, patch.object(DEPLOY, "output"):
            status = DEPLOY.initialize_access(self.env, initial_password, {
                "bootstrap_user": "debian", "sudo_user": "dev", "host_fingerprint": "verified",
            })
        return status, run.call_args_list

    def test_transport_and_host_errors_cannot_trigger_password_login(self):
        for error in ("Host key verification failed.", "Connection refused", "Connection timed out", "DNS error"):
            status, calls = self.configure([4], diagnostic=error)
            self.assertEqual(status, 4)
            self.assertEqual(len(calls), 1)
        self.hash.assert_not_called()

    def test_address_only_deploy_never_attempts_bootstrap(self):
        for status in (0, 2, 4):
            result = subprocess.CompletedProcess([], status, "Permission denied (publickey).", "")
            with patch.object(DEPLOY, "run_playbook", return_value=result) as run, patch.object(DEPLOY, "output"):
                self.assertEqual(DEPLOY.initialize_access(self.env, "", {"sudo_user": "dev"}), status)
                self.assertEqual([call.args[1] for call in run.call_args_list], ["access"])

    def test_manual_password_requires_verified_endpoint_and_is_never_forwarded_to_site(self):
        password = "temporary $() % placeholder"
        event = {"inputs": {"server_address": "192.0.2.10", "bootstrap_password": password}}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "event.json"
            path.write_text(json.dumps(event))
            environment = {"GITHUB_EVENT_PATH": str(path), "DEPLOY_SSH_PRIVATE_KEY": "fixture",
                           "SUDO_PASSWORD": "permanent"}
            with patch.dict(os.environ, environment, clear=True), patch.object(DEPLOY, "load_inventory", return_value={}), \
                    patch.object(DEPLOY, "run_playbook", return_value=subprocess.CompletedProcess([], 0)) as run, \
                    patch.object(DEPLOY, "public_key", return_value=PUBLIC_KEY):
                self.assertEqual(DEPLOY.main(stage="resolve"), 1)
                self.assertEqual(DEPLOY.main(stage="access"), 1)
                event["inputs"]["host_fingerprint"] = vps_settings.fingerprint(PUBLIC_KEY)
                path.write_text(json.dumps(event))
                for bad in ("", "elsewhere " + PUBLIC_KEY, "192.0.2.10 " + PUBLIC_KEY + "\nother " + PUBLIC_KEY):
                    os.environ["VERIFIED_HOST"] = bad
                    self.assertEqual(DEPLOY.main(stage="access"), 1)
                run.assert_not_called()
                os.environ["VERIFIED_HOST"] = "192.0.2.10 " + PUBLIC_KEY
                for stale in ("", "other " + PUBLIC_KEY):
                    os.environ["DEPLOY_KNOWN_HOSTS"] = stale
                    self.assertEqual(DEPLOY.main(stage="access"), 1)
                run.assert_not_called()
                os.environ["DEPLOY_KNOWN_HOSTS"] = os.environ["VERIFIED_HOST"] + "\n"
                self.assertEqual(DEPLOY.main(stage="site"), 0)
                self.assertEqual(run.call_args.args[1], "site")
                self.assertNotIn(password, str(run.call_args))
                self.assertNotIn("GITHUB_EVENT_PATH", run.call_args.args[0])
        self.assertNotIn(password, self.output.getvalue() + self.errors.getvalue())

    def test_new_server_switches_credentials_before_configuration(self):
        status, calls = self.configure([4, 0, 0])
        self.assertEqual(status, 0)
        self.assertEqual([call.args[1] for call in calls], ["access", "bootstrap", "access"])
        self.assertTrue(calls[0].kwargs["capture_output"])
        bootstrap = calls[1].args[0]
        self.assertEqual(bootstrap["DEPLOY_BOOTSTRAP_PASSWORD"], "initial password placeholder")
        self.assertEqual(bootstrap["SUDO_PASSWORD_HASH"], "$6$hash-placeholder")
        self.assertNotIn("ANSIBLE_BECOME_PASS", bootstrap)
        for call in (calls[0], calls[2]):
            self.assertNotIn("DEPLOY_BOOTSTRAP_PASSWORD", call.args[0])
            self.assertNotIn("SUDO_PASSWORD_HASH", call.args[0])
            self.assertEqual(call.args[0]["ANSIBLE_BECOME_PASS"], "dev password placeholder")
        self.hash.assert_called_once_with("dev password placeholder")
        self.assertNotIn("password placeholder", self.output.getvalue() + self.errors.getvalue())

    def test_existing_access_skips_bootstrap_even_with_stale_initial_password(self):
        status, calls = self.configure([0], initial_password="obsolete initial password")
        self.assertEqual(status, 0)
        self.assertEqual([call.args[1] for call in calls], ["access"])
        self.hash.assert_not_called()

    def test_existing_access_does_not_require_an_initial_password(self):
        status, calls = self.configure([0], initial_password="")
        self.assertEqual(status, 0)
        self.assertEqual([call.args[1] for call in calls], ["access"])
        self.hash.assert_not_called()

    def test_sudo_and_validation_failures_stop_without_bootstrap(self):
        for failure in (1, 2, 99):
            with self.subTest(failure=failure):
                status, calls = self.configure([failure])
                self.assertEqual(status, failure)
                self.assertEqual([call.args[1] for call in calls], ["access"])
        self.assertIn("probe diagnostics", self.errors.getvalue())
        self.hash.assert_not_called()

    def test_bootstrap_failure_stops_before_configuration(self):
        status, calls = self.configure([4, 4])
        self.assertEqual(status, 4)
        self.assertEqual([call.args[1] for call in calls], ["access", "bootstrap"])

    def test_initial_login_errors_are_actionable_and_do_not_echo_the_trace(self):
        for code, detail, supplied, hint in (
            (4, "Permission denied (publickey,password).", False, "bootstrap_password"),
            (4, "Permission denied (publickey,password).", True, "bootstrap_user"),
            (4, "Permission denied (publickey).", True, "only public key"),
            (4, "Password change required", True, "password change"),
            (2, "WARNING: Your password has expired.", True, "new password in bootstrap_password"),
            (2, "You are required to change your password immediately", True, "in KVM"),
            (4, "Host key verification failed", True, "Ed25519"),
            (4, "Connection refused", True, "firewall"),
            (2, "Incorrect sudo password", True, "sudo privileges"),
        ):
            with self.subTest(detail=detail, supplied=supplied):
                denied = subprocess.CompletedProcess([], 4, "Permission denied (publickey,password).", "")
                failure = subprocess.CompletedProcess([], code, "sensitive-trace", detail)
                with patch.object(DEPLOY, "run_playbook", side_effect=[denied, failure]), patch.object(DEPLOY, "output") as output:
                    self.assertEqual(DEPLOY.initialize_access(self.env, "temporary" if supplied else "", {
                        "bootstrap_user": "debian", "sudo_user": "dev", "host_fingerprint": "verified",
                    }), code)
                self.assertIn(hint, output.call_args.args[1])
                self.assertIn(hint, self.errors.getvalue())
                self.assertNotIn("sensitive-trace", self.errors.getvalue() + self.output.getvalue() + str(output.call_args))

    def test_configuration_failure_is_propagated(self):
        status, calls = self.configure([4, 0, 2])
        self.assertEqual(status, 2)
        self.assertEqual([call.args[1] for call in calls], ["access", "bootstrap", "access"])

    def test_initial_key_access_is_supported_without_a_password(self):
        status, calls = self.configure([4, 0, 0], initial_password="")
        self.assertEqual(status, 0)
        self.assertEqual(calls[1].args[0]["DEPLOY_BOOTSTRAP_PASSWORD"], "")


class CredentialPreparationTests(unittest.TestCase):
    def test_key_file_is_private_and_removed_after_failed_validation(self):
        seen = []

        def run(args, **kwargs):
            key = Path(args[-1])
            seen.append(key)
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)
            self.assertEqual(key.read_text(), "private key placeholder\n")
            self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
            return subprocess.CompletedProcess(args, 1, "")

        with patch.object(DEPLOY.subprocess, "run", side_effect=run):
            with self.assertRaisesRegex(ValueError, "key is invalid or requires a passphrase"):
                DEPLOY.public_key("private key placeholder")
        self.assertTrue(seen)
        self.assertFalse(seen[0].exists())

    def test_hash_passes_password_through_stdin_only(self):
        with patch.object(DEPLOY.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "$6$hash-placeholder\n")) as run:
            self.assertEqual(DEPLOY.password_hash("test $() ' % password"), "$6$hash-placeholder")
        self.assertEqual(run.call_args.args[0], ["openssl", "passwd", "-6", "-stdin"])
        self.assertEqual(run.call_args.kwargs["input"], "test $() ' % password\n")

    def test_rejects_passwords_that_cannot_be_hashed_exactly(self):
        for password in ("a\nb", "a\rb", "a\0b", "x" * 257, "é" * 129):
            with self.assertRaises(ValueError):
                DEPLOY.password_hash(password)

    def test_main_preserves_configuration_exit_status(self):
        with tempfile.TemporaryDirectory() as temporary:
            event = Path(temporary) / "event.json"
            event.write_text('{"inputs": {}}')
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event)}, clear=True), \
                    patch.object(DEPLOY, "resolve_target", return_value=("dev01", {"ansible_host": "192.0.2.10"})), \
                    patch.object(DEPLOY, "prepare_inventory_environment", return_value={"PATH": "/usr/bin"}), \
                    patch.object(DEPLOY, "run_playbook", return_value=SimpleNamespace(returncode=4)) as configure:
                self.assertEqual(DEPLOY.main(stage="site"), 4)
                configure.assert_called_once_with({"PATH": "/usr/bin"}, "site")

    def test_removed_maintenance_argument_cannot_trigger_server_setup(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/github-deploy.py"), "--maintenance"],
            env={}, text=True, capture_output=True, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unsupported workflow runner argument", result.stderr)


class WorkflowMaskingTests(unittest.TestCase):
    def test_host_key_failures_reach_the_summary(self):
        for target, access, reason in (
            ({"error": "Host fingerprint mismatch."}, {}, "Host fingerprint mismatch."),
            ({"saved": "true"}, {"host_rejected": "true", "error": "Host key rejected."}, "Host key rejected."),
        ):
            with tempfile.TemporaryDirectory() as directory:
                summary = Path(directory) / "summary"
                subprocess.run([sys.executable, str(ROOT / "scripts/deploy-summary.py")], check=True,
                               env={"TARGET": json.dumps(target), "ACCESS": json.dumps(access), "SETTINGS": "{}",
                                    "PERSONAL": "false", "PASSWORD_PROVIDED": "false", "GITHUB_STEP_SUMMARY": str(summary)})
                self.assertIn("Host fingerprint | Failed", summary.read_text())
                self.assertIn(reason, summary.read_text())

    def test_summary_separates_successful_access_from_installation_failure(self):
        results = {"TARGET": json.dumps({"address": "demo.example", "user": "dev", "port": "22",
                                         "verified": "never-display-host-line"}),
                   "SETTINGS": json.dumps({"key": "Generated", "hosts": "Added"}),
                   "ACCESS": json.dumps({"lock": "Locked", "account": "Created", "used": "true"}),
                   "PERSONAL": "false", "PASSWORD_PROVIDED": "true", "DEPLOYMENT": "failure"}
        with tempfile.TemporaryDirectory() as directory:
            summary = Path(directory) / "summary"
            subprocess.run([sys.executable, str(ROOT / "scripts/deploy-summary.py")], check=True,
                           env={**results, "GITHUB_STEP_SUMMARY": str(summary)})
            report = summary.read_text()
        self.assertIn("Access verified", report)
        self.assertIn("retry Deploy VPS", report)
        self.assertIn("Initial password lock | Locked", report)
        self.assertIn("Deployment result | Failure", report)
        self.assertNotIn("never-display", report)

    def test_early_failure_summary_points_to_the_correct_environment(self):
        for target, reason in (({"verified": "demo key"}, "GH_BOOTSTRAP_TOKEN in the bootstrap environment"),
                               ({"error": "Fingerprint mismatch."}, "Fingerprint mismatch.")):
            with tempfile.TemporaryDirectory() as directory:
                summary = Path(directory) / "summary"
                subprocess.run([sys.executable, str(ROOT / "scripts/deploy-summary.py")], check=True,
                               env={"TARGET": json.dumps(target), "PERSONAL": "false", "PASSWORD_PROVIDED": "false",
                                    "GITHUB_STEP_SUMMARY": str(summary)})
                self.assertIn(reason, summary.read_text())

    def job_enabled(self, job, github, fingerprint="", resolve="skipped", settings="skipped", cancelled=False):
        expression = " ".join(job["if"].split()).replace("&&", "and").replace("||", "or")
        expression = expression.replace("!cancelled()", "not cancelled")
        return eval(expression, {"__builtins__": {}}, {
            "github": github, "format": lambda value, arg: value.format(arg),
            "inputs": SimpleNamespace(host_fingerprint=fingerprint), "cancelled": cancelled,
            "needs": SimpleNamespace(resolve=SimpleNamespace(result=resolve), settings=SimpleNamespace(result=settings)),
        })

    def test_only_successful_main_push_validation_can_start_an_automatic_run(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/deploy.yml").read_text())
        triggers = workflow.get("on", workflow.get(True))
        self.assertEqual(triggers["workflow_run"], {
            "workflows": ["Validate playbooks"], "types": ["completed"], "branches": ["main"],
        })
        job = workflow["jobs"]["deploy"]
        base = {"event_name": "workflow_run", "ref": "refs/heads/main", "repository": "owner/repo", "sha": "current-main",
                "event": {"repository": {"default_branch": "main"}, "workflow_run": {
                    "event": "push", "head_branch": "main", "head_repository": {"full_name": "owner/repo"},
                    "conclusion": "success", "head_sha": "current-main",
                }}}
        for changed, expected in (({}, True), ({"event": "pull_request"}, False),
                                  ({"head_branch": "other"}, False), ({"conclusion": "failure"}, False),
                                  ({"conclusion": "cancelled"}, False), ({"head_sha": "old-main"}, False),
                                  ({"head_repository": {"full_name": "fork/repo"}}, False)):
            context = json.loads(json.dumps(base))
            context["event"]["workflow_run"].update(changed)
            github = json.loads(json.dumps(context), object_hook=lambda value: SimpleNamespace(**value))
            with self.subTest(event=changed):
                self.assertEqual(self.job_enabled(job, github), expected)
                self.assertFalse(self.job_enabled(workflow["jobs"]["resolve"], github, "fingerprint"))
        for branch, expected in (("main", True), ("feature", False)):
            context = {**base, "event_name": "workflow_dispatch", "ref": f"refs/heads/{branch}"}
            github = json.loads(json.dumps(context), object_hook=lambda value: SimpleNamespace(**value))
            resolve = workflow["jobs"]["resolve"]
            self.assertFalse(self.job_enabled(resolve, github))
            self.assertEqual(self.job_enabled(resolve, github, "fingerprint"), expected)
            self.assertEqual(self.job_enabled(job, github), expected)
            self.assertFalse(self.job_enabled(job, github, cancelled=True))
            for status in ("failure", "cancelled", "skipped", "success"):
                self.assertEqual(self.job_enabled(job, github, "fingerprint", "success", status),
                                 expected and status == "success")
                self.assertFalse(self.job_enabled(job, github, "fingerprint", "failure", status))
            self.assertFalse(self.job_enabled(job, github, "fingerprint", "success", "success", cancelled=True))
        checkout = next(step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@"))
        self.assertEqual(checkout["with"]["ref"], "${{ github.event.workflow_run.head_sha || github.sha }}")

    def test_automatic_run_has_no_initial_credential_step_or_secret(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/deploy.yml").read_text())
        steps = workflow["jobs"]["deploy"]["steps"]
        automatic = next(step for step in steps if "--update-inventory" in step.get("run", ""))
        self.assertEqual(automatic["if"], "github.event_name == 'workflow_run'")
        self.assertEqual(set(automatic["env"]), {
            "DEPLOY_KNOWN_HOSTS", "DEPLOY_SSH_PORT", "DEPLOY_SSH_PRIVATE_KEY", "SUDO_PASSWORD",
            "PROJECTS_DIR", "PROJECTS_TOPIC", "DOPPLER_TOKEN",
        })
        self.assertEqual(automatic["env"]["DOPPLER_TOKEN"], "${{ secrets.DOPPLER_TOKEN }}")
        self.assertNotIn("BOOTSTRAP_", json.dumps(automatic))
        self.assertNotIn("inputs.", json.dumps(automatic))

    def test_one_manual_form_shares_the_deployment_job(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/deploy.yml").read_text())
        self.assertFalse((ROOT / ".github/workflows/initialize.yml").exists())
        jobs = workflow["jobs"]
        self.assertEqual({name: job["environment"] for name, job in jobs.items()},
                         {"resolve": "development", "settings": "bootstrap", "deploy": "development"})
        self.assertEqual(jobs["settings"]["needs"], "resolve")
        self.assertNotIn("if", jobs["settings"])  # Require the default success() gate.
        self.assertEqual(jobs["deploy"]["needs"], ["resolve", "settings"])
        job = workflow["jobs"]["deploy"]
        self.assertEqual(job["environment"], "development")
        self.assertEqual(workflow["concurrency"], {"group": "ansible-deployment", "cancel-in-progress": False})
        fields = workflow[True]["workflow_dispatch"]["inputs"]
        self.assertEqual(set(fields), {"server_address", "ssh_port", "bootstrap_user", "bootstrap_password",
                                       "sudo_user", "host_fingerprint", "user_public_key"})
        self.assertEqual(fields["sudo_user"]["default"], "dev")
        self.assertEqual(fields["bootstrap_user"]["default"], "debian")
        self.assertEqual(fields["user_public_key"]["type"], "string")
        for field in ("bootstrap_password", "host_fingerprint", "user_public_key"):
            self.assertFalse(fields[field]["required"])
        self.assertEqual(sum(step.get("run") == "scripts/setup" for step in job["steps"]), 1)

    def test_password_masking_uses_event_file_and_escapes_commands(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/deploy.yml").read_text())
        first = workflow["jobs"]["deploy"]["steps"][0]
        self.assertEqual(first["id"], "mask")
        for job in workflow["jobs"].values():
            self.assertEqual(job["steps"][0], first)
        self.assertNotIn("inputs.bootstrap_password", json.dumps(workflow))
        with tempfile.TemporaryDirectory() as directory:
            event, outputs = Path(directory) / "event", Path(directory) / "outputs"
            event.write_text(json.dumps({"inputs": {"bootstrap_password": "value%\r\n::warning::$(exit 1)"}}))
            result = subprocess.run(["bash", "-ec", first["run"]], capture_output=True, check=True, text=True,
                                    env={**os.environ, "GITHUB_EVENT_PATH": str(event), "GITHUB_OUTPUT": str(outputs)})
            self.assertEqual(result.stdout.strip(), "::add-mask::value%25%0D%0A::warning::$(exit 1)")
            self.assertEqual(outputs.read_text().strip(), "provided=true")

    def test_deployment_credentials_are_scoped_to_their_job(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/deploy.yml").read_text())["jobs"]
        self.assertEqual(set(jobs["resolve"]["outputs"]), {"address", "user", "port", "verified", "existing", "digest"})
        self.assertEqual(set(jobs["settings"]["outputs"]), {"key", "hosts"})
        for name, job in jobs.items():
            body = json.dumps(job)
            self.assertEqual("secrets.GH_BOOTSTRAP_TOKEN" in body, name == "settings")
            self.assertEqual("secrets.ANSIBLE_SSH_PRIVATE_KEY" in body, name in ("resolve", "deploy"))
            self.assertEqual("secrets.SUDO_PASSWORD" in body, name in ("resolve", "deploy"))
            self.assertEqual("secrets.DOPPLER_TOKEN" in body, name == "deploy")
            self.assertNotIn("secrets.", json.dumps(job.get("outputs")))
            self.assertNotIn("GENERATED_KEY", body)
            self.assertNotIn("vps-deploy-key", body)
        steps = [step for job in jobs.values() for step in job["steps"]]
        ids = [step["id"] for step in steps if "id" in step]
        self.assertEqual(ids, ["mask", "scan", "mask", "settings", "mask", "scan", "access", "site"])
        for step in steps:
            body = json.dumps(step)
            run = step.get("run", "")
            self.assertNotIn("${{", run)
            self.assertNotIn("secrets.BOOTSTRAP_PASSWORD", body)
            self.assertEqual("secrets.GH_BOOTSTRAP_TOKEN" in body, step.get("id") == "settings")
            self.assertEqual("secrets.DOPPLER_TOKEN" in body, "--site" in run or "--update-inventory" in run)
            if step.get("id") == "settings":
                self.assertIn("needs.resolve.outputs.verified", step["env"]["VERIFIED_HOST"])
                self.assertNotIn("secrets.ANSIBLE_SSH_PRIVATE_KEY", body)
            if "github-deploy.py" in run:
                self.assertEqual(step["env"]["DEPLOY_SSH_PRIVATE_KEY"], "${{ secrets.ANSIBLE_SSH_PRIVATE_KEY }}")
                self.assertEqual(step["env"]["SUDO_PASSWORD"], "${{ secrets.SUDO_PASSWORD }}")
            if step.get("id") in ("site", "access"):
                self.assertIn("needs.resolve.outputs.verified", step["env"]["VERIFIED_HOST"])
                self.assertIn("needs.resolve.outputs.port", step["env"]["DEPLOY_SSH_PORT"])
                self.assertIn("steps.scan.outputs.port", step["env"]["DEPLOY_SSH_PORT"])
            if "--site" in run or "--update-inventory" in run:
                self.assertEqual(step["env"]["PROJECTS_DIR"], "${{ vars.PROJECTS_DIR }}")
                self.assertEqual(step["env"]["PROJECTS_TOPIC"], "${{ vars.PROJECTS_TOPIC }}")
            if step.get("id") in ("access", "site", "mask"):
                self.assertIn("github.event_name == 'workflow_dispatch'", step["if"])


if __name__ == "__main__":
    unittest.main()
