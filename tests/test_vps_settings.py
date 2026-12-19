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
                verified = settings.verify_host(address, port, expected)
                self.assertEqual(verified, f"{host} {key(0)}")
                self.assertEqual(settings.merge_hosts("", verified), (verified + "\n", "Added"))
                with self.assertRaisesRegex(ValueError, "mismatch"):
                    settings.verify_host(address, port, expected.swapcase().replace("sha256", "SHA256"))

    def test_full_console_line_still_requires_an_exact_match(self):
        expected = settings.fingerprint(key(0))
        line = subprocess.run(["ssh-keygen", "-lf", "-", "-E", "sha256"], input=key(0) + " root@vps\n",
                              text=True, capture_output=True, check=True).stdout.rstrip("\n")
        for value in (line, f"256 {expected} no comment (ED25519)", f"256 {expected} (ED25519)"):
            self.assertEqual(settings.parse_fingerprint(value), expected)
        real_run = subprocess.run

        def scan(args, **kwargs):
            if args[0] == "ssh-keyscan":
                return subprocess.CompletedProcess(args, 0, "example.com " + key(0) + "\n")
            return real_run(args, **kwargs)

        with patch.object(subprocess, "run", side_effect=scan):
            self.assertEqual(settings.verify_host("example.com", 22, line), "example.com " + key(0))
            with self.assertRaisesRegex(ValueError, "mismatch"):
                settings.verify_host("example.com", 22, line.replace(expected, settings.fingerprint(key(1))))

    def test_invalid_fingerprint_does_not_scan(self):
        token = settings.fingerprint(key(0))
        line = f"256 {token} root@vps (ED25519)"
        with patch.object(subprocess, "run") as run:
            for bad in (None, "", "MD5:abc", "SHA256:short", "SHA256:" + "A" * 43 + "\n",
                        line + "\n", line + " " + line, line.replace("ED25519", "ECDSA"),
                        f"256 {token} {token} (ED25519)", f"256 {token} root\n@vps (ED25519)"):
                with self.subTest(value=bad), self.assertRaises(ValueError):
                    settings.verify_host("example.com", 22, bad)
            run.assert_not_called()

    def test_preserve_other_hosts_aliases_comments_and_ports_on_reinstall(self):
        old = f"# fleet\nfoo,bar {key(0)} comment\n[foo]:2222 {key(1)}\n"
        verified = f"foo {key(2)}"
        new, status = settings.merge_hosts(old, verified)
        self.assertEqual(status, "Replaced")
        self.assertEqual(new, old.replace("foo,bar", "bar") + verified + "\n")
        self.assertEqual(settings.merge_hosts(new, verified), (new, "Unchanged"))
        added, status = settings.merge_hosts(new, "third " + key(1))
        self.assertTrue(added.startswith(new))
        self.assertEqual(status, "Added")

    def test_matching_hash_is_preserved_and_ambiguous_entries_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            hosts = Path(directory) / "hosts"
            hosts.write_text("demo " + key(0) + "\n")
            subprocess.run(["ssh-keygen", "-H", "-f", str(hosts)], capture_output=True, check=True)
            saved = hosts.read_text()
        self.assertEqual(settings.merge_hosts(saved, "demo " + key(0)), (saved, "Unchanged"))
        verified = "demo " + key(1)
        self.assertEqual(settings.merge_hosts(saved + "demo " + key(2), verified), (verified + "\n", "Replaced"))
        for old in ("@revoked demo " + key(0), "* " + key(0), "demo broken"):
            with self.assertRaises(ValueError):
                settings.merge_hosts(old, verified)

    def test_duplicate_and_stale_entries_leave_one_verified_key(self):
        verified = "[demo]:2022 " + key(0)
        old = f"{verified} comment\n{verified}\n[demo]:2022,other {key(2)}\n"
        new, status = settings.merge_hosts(old, verified)
        self.assertEqual(new, f"{verified} comment\nother {key(2)}\n")
        self.assertEqual(status, "Replaced")
        self.assertEqual(settings.merge_hosts(new, verified), (new, "Unchanged"))


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        runtime = tempfile.TemporaryDirectory()
        self.addCleanup(runtime.cleanup)
        self.runtime = Path(runtime.name)
        self.outputs = {}
        patch.object(settings, "output", side_effect=self.outputs.__setitem__).start()
        self.token = "synthetic-token"
        self.row = "demo " + key(0)
        patch.dict(os.environ, {"GH_BOOTSTRAP_TOKEN": self.token, "GITHUB_REPOSITORY": "example/test",
                                "VERIFIED_HOST": self.row, "HOSTS_DIGEST": hashlib.sha256(b"").hexdigest(),
                                "EXISTING_KEY": "false", "RUNNER_TEMP": runtime.name}).start()
        self.client = settings.Settings()
        self.secrets = {"DOPPLER_TOKEN": {"name": "DOPPLER_TOKEN"}}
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
        self.stored_key = kwargs["stdin"].read()
        self.secrets[settings.KEY] = {"name": settings.KEY}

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
            self.secrets[name] = {"name": name}
            with self.assertRaises(ValueError):
                self.client.prepare()
            del self.secrets[name]
        with patch.object(self.client, "entries", side_effect=[{}, {}, {settings.KEY: {}}]):
            with self.assertRaisesRegex(ValueError, "changed"):
                self.client.prepare()
        self.assertFalse(self.generated)
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_missing_token_names_the_correct_environment(self):
        with self.assertRaisesRegex(ValueError, "GH_BOOTSTRAP_TOKEN in the bootstrap environment"):
            settings.Settings()

    def test_generated_key_is_private_and_removed_before_deploy(self):
        self.client.prepare()
        self.assertEqual(self.outputs, {"key": "Generated", "hosts": "Added"})
        self.assertIn(b"OPENSSH PRIVATE KEY", self.stored_key)
        self.assertFalse(self.generated[0].parent.exists())
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_reinstall_updates_only_selected_host_and_reuses_key(self):
        saved = f"demo {key(1)}\nother {key(2)}\n"
        self.variables[settings.HOSTS] = {"name": settings.HOSTS, "value": saved}
        self.secrets[settings.KEY] = {"name": settings.KEY}
        os.environ["EXISTING_KEY"] = "true"
        os.environ["HOSTS_DIGEST"] = hashlib.sha256(saved.encode()).hexdigest()
        self.request.side_effect = lambda path, *args: None if args else self.api(path)
        self.client.prepare()
        body = {"name": settings.HOSTS, "value": f"other {key(2)}\n{self.row}\n"}
        self.request.assert_called_with("variables/" + settings.HOSTS, "PATCH", body, 204)
        self.assertEqual(self.outputs, {"key": "Reused", "hosts": "Replaced"})
        self.assertFalse(self.generated)
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_changed_hosts_abort_before_variable_write_and_remove_temporary_key(self):
        def changed_hosts(path, *args):
            if self.generated:
                self.variables[settings.HOSTS] = {"name": settings.HOSTS, "value": "new"}
            return self.api(path, *args)

        self.request.side_effect = changed_hosts
        with self.assertRaisesRegex(ValueError, "Known hosts changed"):
            self.client.prepare()
        self.assertFalse(self.generated[0].parent.exists())
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_missing_verified_line_stops_before_generation(self):
        os.environ["VERIFIED_HOST"] = ""
        with self.assertRaisesRegex(ValueError, "verification"):
            self.client.prepare()
        self.assertFalse(self.generated)
        self.assertFalse(self.variables)
