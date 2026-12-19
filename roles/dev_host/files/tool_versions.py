"""Resolve a deployment's requested tool versions from stable upstream channels."""

import json
import platform
import re
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


GITHUB_RELEASES = {
    "bun": ("oven-sh/bun", "bun-v"),
    "codex": ("openai/codex", "rust-v"),
    "herdr": ("herdrdev/herdr", "v"),
}
SDKMAN_PLATFORMS = {"x86_64": "linuxx64", "aarch64": "linuxarm64"}
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"
PATTERNS = {
    "java": r"[0-9]+[0-9A-Za-z.+_-]*-zulu",
    "gopls": "v" + VERSION,
    "gradle": r"[0-9]+\.[0-9]+(?:\.[0-9]+)?",
}


def fetch(url, *, redirect=False):
    request = Request(url, method="HEAD" if redirect else "GET",
                      headers={"User-Agent": "dev-vps-bootstrap"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=15) as response:
                if not response.url.startswith("https://"):
                    raise ValueError("unexpected redirect")
                return response.url if redirect else response.read().decode().strip()
        except OSError as error:
            if isinstance(error, HTTPError) and error.code < 500 and error.code != 429:
                raise
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def latest(tool, architecture):
    if tool in GITHUB_RELEASES:
        repo, prefix = GITHUB_RELEASES[tool]
        base = f"https://github.com/{repo}/releases"
        release = fetch(f"{base}/latest", redirect=True)
        return release.removeprefix(f"{base}/tag/{prefix}")
    if tool == "java":
        target = SDKMAN_PLATFORMS[architecture]
        candidates = fetch(f"https://api.sdkman.io/2/candidates/java/{target}/versions/all")
        # Keep the project's Zulu 25 LTS line. Exclude FX, CRaC and early access builds.
        builds = [v for v in map(str.strip, candidates.split(","))
                  if re.fullmatch(r"25(?:\.[0-9]+)+(?:\+[0-9]+(?:\.[0-9]+)*)?-zulu", v)]
        if not builds:
            raise ValueError(f"No stable Zulu 25 build for {target}")
        return max(builds, key=lambda version: tuple(map(int, re.findall(r"[0-9]+", version))))
    if tool == "gradle":
        return fetch("https://api.sdkman.io/2/candidates/default/gradle")
    if tool == "go":
        return fetch("https://go.dev/VERSION?m=text").splitlines()[0].removeprefix("go")
    if tool == "gopls":
        return json.loads(fetch("https://proxy.golang.org/golang.org/x/tools/gopls/@latest"))["Version"]
    if tool == "serena":
        return json.loads(fetch("https://pypi.org/pypi/serena-agent/json"))["info"]["version"]
    if tool in ("rust", "rustup"):
        # The Rust manifest also lists other packages. The rustup manifest
        # contains a separate schema-version field before the release version.
        if tool == "rust":
            manifest = fetch("https://static.rust-lang.org/dist/channel-rust-stable.toml")
            manifest = manifest.split("[pkg.rust]\n", 1)[1].split("\n[", 1)[0]
        else:
            manifest = fetch("https://static.rust-lang.org/rustup/release-stable.toml")
        match = re.search(r"""^version\s*=\s*['"]([^ '"\n]+)""", manifest, re.M)
        if not match:
            raise ValueError("missing release version")
        return match[1]
    raise ValueError("unsupported tool")


def resolve(requested, architecture):
    if architecture not in SDKMAN_PLATFORMS:
        raise ValueError(f"Unsupported Linux architecture: {architecture}")
    versions = {}
    for tool, selection in requested.items():
        try:
            version = latest(tool, architecture) if selection == "latest" else selection
            if not isinstance(version, str) or not re.fullmatch(PATTERNS.get(tool, VERSION), version):
                raise ValueError("expected a stable version identifier")
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
            raise ValueError(f"Cannot resolve {tool}. Check its release source or set dev_host_{tool}_version. {error}") from error
        versions[tool] = version
    return versions


if __name__ == "__main__":
    try:
        print(json.dumps(resolve(json.loads(sys.argv[1]), platform.machine())))
    except ValueError as error:
        sys.exit(str(error))
