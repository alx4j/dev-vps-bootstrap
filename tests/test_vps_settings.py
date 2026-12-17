"""Use real OpenSSH keys, a fake GitHub API and no external connections."""

import base64
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import vps_settings as settings


def key(seed):
    blob = b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + bytes(range(seed, seed + 32))
    return "ssh-ed25519 " + base64.b64encode(blob).decode()


class HostKeyTests(unittest.TestCase):
    def test_exact_fingerprint_and_nondefault_port(self):
        real_run = subprocess.run
        expected = settings.fingerprint(key(0))
        for address, port, host in (("192.0.2.1", 22, "192.0.2.1"), ("VPS.example", 22, "vps.example"),
                                    ("2001:db8::1", 22, "2001:db8::1"), ("2001:db8::1", 2200, "[2001:db8::1]:2200"),
                                    ("vps.example", 65535, "[vps.example]:65535")):
            def scan(args, **kwargs):
                if args[0] != "ssh-keyscan":
                    return real_run(args, **kwargs)
                self.assertEqual(args[-3:], ["-t", "ed25519", address])
                self.assertEqual(args[args.index("-p") + 1], str(port))
                self.assertLessEqual(kwargs["timeout"], 30)
                return subprocess.CompletedProcess(args, 0, "ignored " + key(0) + "\n")

            with self.subTest(address=address), patch.object(subprocess, "run", side_effect=scan):
                verified = settings.verify_host(address, port, expected, "")
                self.assertEqual(verified, f"{host} {key(0)}")
                self.assertEqual(settings.merge_hosts("", verified, ""), (verified + "\n", "Added"))
                with self.assertRaisesRegex(ValueError, "mismatch"):
                    settings.verify_host(address, port, expected.swapcase().replace("sha256", "SHA256"), "")

    def test_invalid_fingerprint_does_not_scan(self):
        with patch.object(subprocess, "run") as run:
            for bad in (None, "", "MD5:abc", "SHA256:short", "SHA256:" + "A" * 43 + "\n"):
                with self.assertRaises(ValueError):
                    settings.verify_host("example.com", 22, bad, "")
            run.assert_not_called()

    def test_preserve_other_hosts_aliases_comments_and_ports_on_reinstall(self):
        old = f"# fleet\nfoo,bar {key(0)} comment\n[foo]:2222 {key(1)}\n"
        verified = f"foo {key(2)}"
        for previous in ("", settings.fingerprint(key(1))):
            with self.assertRaisesRegex(ValueError, "previous_host_fingerprint"):
                settings.merge_hosts(old, verified, previous)
        new, status = settings.merge_hosts(old, verified, settings.fingerprint(key(0)))
        self.assertEqual(status, "Replaced")
        self.assertEqual(new, old.replace("foo,bar", "bar") + verified + "\n")
        self.assertEqual(settings.merge_hosts(new, verified, ""), (new, "Unchanged"))
        added, status = settings.merge_hosts(new, "third " + key(1), "")
        self.assertTrue(added.startswith(new))
        self.assertEqual(status, "Added")

    def test_matching_hash_is_preserved_and_ambiguous_entries_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            hosts = Path(directory) / "hosts"
            hosts.write_text("demo " + key(0) + "\n")
            subprocess.run(["ssh-keygen", "-H", "-f", str(hosts)], capture_output=True, check=True)
            saved = hosts.read_text()
        self.assertEqual(settings.merge_hosts(saved, "demo " + key(0), ""), (saved, "Unchanged"))
        for old in ("@revoked demo " + key(0), "* " + key(0), "demo broken", saved + "demo " + key(2)):
            with self.assertRaises(ValueError):
                settings.merge_hosts(old, "demo " + key(1), settings.fingerprint(key(0)))


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        self.outputs = {}
        patch.object(settings, "output", side_effect=self.outputs.__setitem__).start()
        self.token = "synthetic-token"
        self.row = "demo " + key(0)
        patch.dict(os.environ, {"GH_BOOTSTRAP_TOKEN": self.token, "GITHUB_REPOSITORY": "example/test",
                                "VERIFIED_HOST": self.row, "HOSTS_DIGEST": hashlib.sha256(b"").hexdigest(),
                                "EXISTING_KEY": "false", "STARTED": "2025-01-02T03:04:10Z"}).start()
        self.client = settings.Settings()
        self.secret = {"name": settings.PASSWORD, "created_at": "2025-01-02T03:04:05Z",
                       "updated_at": "2025-01-02T03:04:06Z"}
        self.secrets = {settings.PASSWORD: self.secret}
        self.variables = {}
        self.request = patch.object(self.client, "request", side_effect=self.api).start()
        self.real_run = subprocess.run
        self.generated = []
        patch.object(subprocess, "run", side_effect=self.command).start()

    def api(self, path, *args):
        if "?per_page=" in path:
            kind = path.split("?")[0]
            items = self.secrets if kind == "secrets" else self.variables
            return {"total_count": len(items), kind: list(items.values())}
        self.assertEqual(args, ("POST", {"name": settings.HOSTS, "value": self.row + "\n"}, 201))
        self.variables[settings.HOSTS] = args[1]

    def command(self, args, **kwargs):
        if args[0] != "gh":
            self.assertNotIn("GH_BOOTSTRAP_TOKEN", os.environ)
            return self.real_run(args, **kwargs)
        self.assertEqual(args, ["gh", "secret", "set", settings.KEY, "--env", "development", "--repo", "example/test"])
        self.assertTrue(kwargs["capture_output"])
        self.assertEqual(kwargs["env"]["GH_TOKEN"], self.token)
        private = Path(kwargs["stdin"].name)
        self.assertEqual(private.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(private.stat().st_mode & 0o777, 0o600)
        self.generated.append(private)
        result = self.real_run(["ssh-keygen", "-y", "-P", "", "-f", str(private)], capture_output=True, check=True)
        self.assertTrue(result.stdout.startswith(b"ssh-ed25519 "))
        self.secrets[settings.KEY] = {**self.secret, "name": settings.KEY}

    def test_variable_pages_respect_the_api_limit_and_verify_totals(self):
        items = [{"name": f"EXAMPLE_{index}", "value": "test"} for index in range(30)]
        self.request.side_effect = [{"total_count": 31, "variables": items},
                                    {"total_count": 31, "variables": [{"name": settings.HOSTS, "value": self.row}]}]
        self.assertEqual(self.client.entries("variables")[settings.HOSTS]["value"], self.row)
        self.request.assert_called_with("variables?per_page=30&page=2")
        self.request.side_effect = [{"total_count": 31, "variables": items},
                                    {"total_count": 30, "variables": []}]
        with self.assertRaises(ValueError):
            self.client.entries("variables")

    def test_generation_reuse_and_retry_after_variable_failure(self):
        def fail_write(path, *args):
            if args:
                raise TimeoutError
            return self.api(path)
        self.request.side_effect = fail_write
        with patch("sys.stdout", new_callable=io.StringIO) as stdout, patch("sys.stderr", new_callable=io.StringIO) as stderr:
            with self.assertRaises(TimeoutError):
                self.client.prepare()
            self.assertEqual(self.outputs["key"], "Generated")
            self.assertFalse(self.generated[0].parent.exists())
            self.request.side_effect = self.api
            os.environ["EXISTING_KEY"] = "true"
            self.client.prepare()
            self.assertEqual(self.outputs["key"], "Reused")
            self.assertEqual(self.outputs["hosts"], "Added")
            os.environ["HOSTS_DIGEST"] = hashlib.sha256((self.row + "\n").encode()).hexdigest()
            self.client.prepare()
            self.assertEqual(self.outputs["hosts"], "Unchanged")
            self.assertEqual(len(self.generated), 1)
            self.assertEqual(stdout.getvalue() + stderr.getvalue(), "")
        self.assertNotIn(self.token, str(self.outputs))
        self.assertNotIn("PRIVATE KEY", str(self.outputs))

    def test_ambiguous_responses_never_authorize_creation(self):
        for response in (None, {}, {"total_count": 1, "secrets": []}, {"secrets": []},
                         {"total_count": False, "secrets": []}, PermissionError(), TimeoutError()):
            self.request.side_effect = [response]
            with self.assertRaises((ValueError, OSError)):
                self.client.prepare()
        self.assertFalse(self.generated)

    def test_changes_during_preparation_and_legacy_secret_prevent_key_write(self):
        for name in (settings.KEY, "SUDO_PRIVATE_KEY"):
            self.secrets[name] = {**self.secret, "name": name}
            with self.assertRaises(ValueError):
                self.client.prepare()
            del self.secrets[name]
        with patch.object(self.client, "entries", return_value={settings.KEY: {}}):
            with self.assertRaisesRegex(ValueError, "changed"):
                self.client.ensure_key({}, False)
        self.assertFalse(self.generated)

    def test_password_change_after_start_aborts_before_mutations(self):
        os.environ["STARTED"] = self.secret["updated_at"]
        with self.assertRaisesRegex(ValueError, "changed"):
            self.client.prepare()
        self.assertFalse(self.generated)
        self.assertFalse(self.variables)

    def test_delete_only_if_same_secret_is_still_present(self):
        version = settings.password_version(self.secrets)
        for current in ({}, {settings.PASSWORD: {**self.secret, "updated_at": "2025-01-02T03:04:07Z"}},
                        {settings.PASSWORD: {**self.secret, "created_at": "2025-01-02T03:04:06Z"}}):
            with patch.object(self.client, "entries", return_value=current), self.assertRaises(ValueError):
                self.client.cleanup(version)
        self.request.assert_not_called()
        self.request.side_effect = [TimeoutError()]
        with self.assertRaises(TimeoutError):
            self.client.cleanup(version)
        self.request.assert_called_once_with("secrets?per_page=100&page=1")
        self.request.side_effect = [self.api("secrets?per_page=100&page=1"), None]
        self.client.cleanup(version)
        self.request.assert_called_with("secrets/BOOTSTRAP_PASSWORD", "DELETE", expected=204)
