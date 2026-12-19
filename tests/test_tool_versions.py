"""Test stable release discovery without calling upstream services."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import yaml

ROLE = Path(__file__).resolve().parents[1] / "roles/dev_host"
sys.path.insert(0, str(ROLE / "files"))
import tool_versions


class ToolVersionTests(unittest.TestCase):
    @patch.object(tool_versions, "fetch")
    def test_release_sources_and_exact_versions(self, fetch):
        sources = {
            "java": ("25.0.2-zulu, 25.0.10+5-zulu,25.0.11.fx-zulu,25.0.11.crac-zulu,26.0.1-zulu", "25.0.10+5-zulu"),
            "gradle": ("9.1.0", "9.1.0"),
            "go": ("go1.27.1\ntime 2026-09-10", "1.27.1"),
            "gopls": ('{"Version":"v0.25.0"}', "v0.25.0"),
            "rust": ('[pkg.cargo]\nversion = "1.99.0"\n[pkg.rust]\nversion = "1.99.1 (abcdef 2026)"', "1.99.1"),
            "rustup": ("schema-version = '1'\nversion = '1.29.4'", "1.29.4"),
            "serena": ('{"info":{"version":"2.1.0"}}', "2.1.0"),
            "bun": ("https://github.com/oven-sh/bun/releases/tag/bun-v1.5.0", "1.5.0"),
            "herdr": ("https://github.com/herdrdev/herdr/releases/tag/v0.9.5", "0.9.5"),
            "codex": ("https://github.com/openai/codex/releases/tag/rust-v0.179.0", "0.179.0"),
        }
        defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
        for tool, (response, expected) in sources.items():
            with self.subTest(tool=tool):
                self.assertEqual(defaults[f"dev_host_{tool}_version"], "latest")
                fetch.return_value = response
                resolved = tool_versions.resolve({tool: "latest"}, "aarch64")
                self.assertEqual(resolved, {tool: expected})
                if tool == "java":
                    self.assertIn("/linuxarm64/", fetch.call_args.args[0])
                fetch.reset_mock()
                self.assertEqual(tool_versions.resolve(resolved, "x86_64"), resolved)
                fetch.assert_not_called()

    @patch.object(tool_versions, "fetch")
    def test_reject_unexpected_sources_and_malformed_releases(self, fetch):
        for tool, response in [
            ("go", ""), ("go", "go1.27.1; touch /tmp/unexpected"),
            ("java", "25.ea-zulu,26.0.1-zulu"), ("rust", '[pkg.cargo]\nversion = "1.98.1"'),
            ("codex", "https://github.com/elsewhere/codex/releases/tag/rust-v1.2.3"),
            ("bun", "https://github.com/oven-sh/bun/releases/tag/bun-v1.2.3-beta"),
            ("gopls", "{}"), ("serena", "not JSON"),
        ]:
            with self.subTest(tool=tool), self.assertRaisesRegex(ValueError, f"dev_host_{tool}_version"):
                fetch.return_value = response
                tool_versions.resolve({tool: "latest"}, "x86_64")

    def test_reject_bad_inventory_versions(self):
        for selection in ("", "1.2.3/../../", "1.3.4\n", 1.2, None):
            with self.subTest(selection=selection), self.assertRaisesRegex(ValueError, "dev_host_go_version"):
                tool_versions.resolve({"go": selection}, "x86_64")

    @patch.object(tool_versions.time, "sleep")
    @patch.object(tool_versions, "urlopen", side_effect=TimeoutError("timeout"))
    def test_network_failure_stops_after_retries(self, urlopen, sleep):
        with self.assertRaisesRegex(ValueError, "Cannot resolve go"):
            tool_versions.resolve({"go": "latest"}, "x86_64")
        self.assertEqual(urlopen.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        urlopen.side_effect = HTTPError("https://example.com", 404, "Not found", {}, None)
        with self.assertRaisesRegex(ValueError, "Cannot resolve go"):
            tool_versions.resolve({"go": "latest"}, "x86_64")
        self.assertEqual(urlopen.call_count, 4)
