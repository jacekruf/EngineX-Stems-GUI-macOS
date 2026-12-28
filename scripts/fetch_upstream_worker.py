#!/usr/bin/env python3
"""Fetch the latest stable official Apple Silicon worker and verify its release checksum.

The official macOS arm64 ZIP is preferred. If it does not contain the local-drive
worker scripts, retrieve the same release tag's source files through GitHub's Contents
API and verify each returned Git blob SHA before writing it.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

API = "https://api.github.com/repos/Cd1s/EngineX-OS"
REQUIRED = ("drive_stems.py", "worker.py", "run-home-worker.sh", "engine_aac.py", "official.py")
USER_AGENT = "EngineX-Stems-GUI-macOS/0.1"


def request_bytes(url: str, *, accept: str = "application/vnd.github+json") -> bytes:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": accept,
    }

    # Authenticate requests to GitHub's API to avoid shared-runner
    # unauthenticated rate limits. Never send the token to asset hosts.
    token = os.environ.get("UPSTREAM_GITHUB_TOKEN", "").strip()
    if token and urllib.parse.urlparse(url).hostname == "api.github.com":
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=90) as response:
        return response.read()

def sha256_for_asset(text: str, name: str) -> str:
    matches = []
    for line in text.splitlines():
        match = re.match(r"^[ \t]*([0-9a-fA-F]{64})[ \t]+\*?(.+?)[ \t]*$", line)
        if match and PurePosixPath(match.group(2).strip()).name == name:
            matches.append(match.group(1).lower())
    if len(matches) != 1:
        raise RuntimeError(f"Expected one SHA-256 line for {name}; found {len(matches)}.")
    return matches[0]


def find_stems_directory(archive: zipfile.ZipFile) -> PurePosixPath | None:
    names = set()
    for raw in archive.namelist():
        path = PurePosixPath(raw.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts:
            raise RuntimeError(f"Unsafe path in official ZIP archive: {raw}")
        names.add(path)

    candidates = set()
    for path in names:
        if path.name == "worker.py" and path.parent.name == "stems":
            candidates.add(path.parent)
    complete = [folder for folder in candidates if all(folder / name in names for name in REQUIRED)]
    return complete[0] if len(complete) == 1 else None


def fetch_verified_source_fallback(tag: str, output: Path) -> None:
    for name in REQUIRED:
        path = f"tools/stems/{name}"
        url = f"{API}/contents/{urllib.parse.quote(path)}?ref={urllib.parse.quote(tag)}"
        metadata = json.loads(request_bytes(url).decode("utf-8"))
        if metadata.get("type") != "file" or metadata.get("encoding") != "base64":
            raise RuntimeError(f"GitHub did not return a base64 source file for {path}.")
        content = base64.b64decode(metadata["content"], validate=False)
        blob = b"blob " + str(len(content)).encode("ascii") + b"\0" + content
        actual = hashlib.sha1(blob).hexdigest()
        expected = str(metadata.get("sha", "")).lower()
        if not expected or actual != expected:
            raise RuntimeError(f"Git blob verification failed for {path}.")
        (output / name).write_bytes(content)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("payload/worker"))
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    release = json.loads(request_bytes(f"{API}/releases/latest").decode("utf-8"))
    if release.get("draft") or release.get("prerelease"):
        raise RuntimeError("GitHub did not return a published stable release.")
    tag = release.get("tag_name")
    assets = release.get("assets")
    if not isinstance(tag, str) or not isinstance(assets, list):
        raise RuntimeError("Latest release metadata is incomplete.")

    packages = [a for a in assets if re.fullmatch(
        r"EngineX-Installer-.+-macos-arm64\.zip", str(a.get("name", ""))
    )]
    sums = [a for a in assets if a.get("name") == "SHA256SUMS.txt"]
    if len(packages) != 1 or len(sums) != 1:
        raise RuntimeError(f"Release {tag} does not contain exactly one macOS arm64 ZIP and SHA256SUMS.txt.")
    package, sums_asset = packages[0], sums[0]
    package_url, sums_url = package.get("browser_download_url"), sums_asset.get("browser_download_url")
    for url in (package_url, sums_url):
        if not isinstance(url, str) or not url.startswith("https://github.com/Cd1s/EngineX-OS/releases/download/"):
            raise RuntimeError("Unexpected official release asset URL; refusing the download.")

    sums_bytes = request_bytes(sums_url, accept="text/plain")
    sums_text = sums_bytes.decode("utf-8")
    sums_asset_digest = str(sums_asset.get("digest") or "")
    if sums_asset_digest.startswith("sha256:"):
        sums_actual = hashlib.sha256(sums_bytes).hexdigest()
        if sums_actual != sums_asset_digest.split(":", 1)[1].lower():
            raise RuntimeError("Official SHA256SUMS.txt did not match GitHub's release-asset digest.")
    expected = sha256_for_asset(sums_text, package["name"])
    package_asset_digest = str(package.get("digest") or "")
    if package_asset_digest.startswith("sha256:") and expected != package_asset_digest.split(":", 1)[1].lower():
        raise RuntimeError("SHA256SUMS.txt disagrees with GitHub's macOS package asset digest.")
    with tempfile.TemporaryDirectory(prefix="enginex-macos-worker-") as temp:
        archive_path = Path(temp) / package["name"]
        data = request_bytes(package_url, accept="application/octet-stream")
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected:
            raise RuntimeError(f"Official macOS package SHA-256 mismatch: expected {expected}, received {actual}.")
        archive_path.write_bytes(data)
        copied_from_archive = False
        with zipfile.ZipFile(archive_path) as archive:
            stems = find_stems_directory(archive)
            if stems is not None:
                for name in REQUIRED:
                    member = str(stems / name)
                    content = archive.read(member)
                    (output / name).write_bytes(content)
                    copied_from_archive = True

    if not copied_from_archive:
        # Some official macOS distributions keep the helper sources only in the
        # matching source tree. Fetch the exact release tag and verify Git blob IDs.
        fetch_verified_source_fallback(tag, output)

    (output / "UPSTREAM_WORKER_VERSION.txt").write_text(
        f"EngineX-OS release: {tag}\n"
        f"Official asset: {package['name']}\n"
        f"Official asset SHA-256: {expected}\n"
        f"Worker source: {'official macOS package' if copied_from_archive else 'same-tag GitHub source, Git blob SHA verified'}\n",
        encoding="utf-8",
    )
    missing = [name for name in REQUIRED if not (output / name).is_file()]
    if missing:
        raise RuntimeError("Worker sync did not produce required files: " + ", ".join(missing))
    (output / "run-home-worker.sh").chmod(0o755)
    print(f"Synced and verified EngineX-OS {tag} Apple Silicon worker files into {output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        raise SystemExit(f"ERROR: {exc}")
