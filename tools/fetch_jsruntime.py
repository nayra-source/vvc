#!/usr/bin/env python3
"""Fetch and SHA-256 verify the pinned Deno JS runtime from packaging/jsruntime-manifest.json."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import stat
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "packaging" / "jsruntime-manifest.json"
BIN_ROOT = ROOT / "packaging" / "bin"


def host_target() -> str:
    sys_plat = sys.platform
    arch = platform.machine().lower()
    if sys_plat == "darwin":
        return "darwin-arm64" if arch in ("arm64", "aarch64") else "darwin-x64"
    if sys_plat.startswith("win"):
        return "win32-x64"
    return "linux-x64"


def fetch_target(target: str) -> Path:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    targets = data["targets"]
    if target not in targets:
        raise SystemExit(f"Unsupported target: {target}")
    spec = targets[target]
    binary_name = spec["binary"]
    out_dir = BIN_ROOT / target
    out_bin = out_dir / binary_name
    if out_bin.is_file():
        print(f"[fetch_jsruntime] Already present: {out_bin} ({out_bin.stat().st_size} bytes)")
        return out_bin

    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vvc_deno_") as td:
        zip_path = Path(td) / "deno.zip"
        req = urllib.request.Request(spec["url"], headers={"User-Agent": "ViralVideoClipper/1.0"})
        hasher = hashlib.sha256()
        with urllib.request.urlopen(req, timeout=180) as resp, zip_path.open("wb") as fh:  # noqa: S310
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                hasher.update(chunk)
                fh.write(chunk)

        actual = hasher.hexdigest().lower()
        expected = spec["sha256"].lower()
        if actual != expected:
            raise SystemExit(f"SHA-256 mismatch for {target}: expected {expected}, got {actual}")

        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                mp = Path(member.filename)
                if mp.is_absolute() or ".." in mp.parts:
                    raise SystemExit("Unsafe path in zip archive")
            if binary_name not in zf.namelist():
                raise SystemExit(f"{binary_name} not found in archive")
            tmp_bin = out_dir / f".{binary_name}.tmp"
            with zf.open(binary_name, "r") as src, tmp_bin.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            if not target.startswith("win32"):
                os.chmod(tmp_bin, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
            os.replace(tmp_bin, out_bin)

    print(f"[fetch_jsruntime] Installed {out_bin} ({out_bin.stat().st_size} bytes, SHA-256 verified)")
    return out_bin


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", default=host_target())
    args = parser.parse_args()
    fetch_target(args.target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
