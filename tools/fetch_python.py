#!/usr/bin/env python3
"""Fetch and SHA-256 verify standalone arm64 Python 3.12 from packaging/python-manifest.json."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "packaging" / "python-manifest.json"
CACHE_DIR = ROOT / "build" / "cache" / "python"
OUT_DIR = ROOT / "build" / "python-arm64"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    spec = manifest["targets"]["darwin-arm64"]
    py_bin = OUT_DIR / spec["python_rel"]
    if py_bin.is_file():
        print(f"[fetch_python] Already present: {py_bin}")
        return 0

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    archive = CACHE_DIR / f"cpython-{manifest['version']}-{manifest['release']}-darwin-arm64.tar.gz"
    expected = spec["sha256"].lower()

    if not archive.is_file() or _sha256_file(archive) != expected:
        tmp = archive.with_suffix(".tar.gz.part")
        print(f"[fetch_python] Downloading {spec['url']} ...")
        req = urllib.request.Request(spec["url"], headers={"User-Agent": "ViralVideoClipper/1.0"})
        hasher = hashlib.sha256()
        with urllib.request.urlopen(req, timeout=300) as resp, tmp.open("wb") as fh:  # noqa: S310
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                hasher.update(chunk)
                fh.write(chunk)
        actual = hasher.hexdigest().lower()
        if actual != expected:
            tmp.unlink(missing_ok=True)
            raise SystemExit(f"SHA-256 mismatch: expected {expected}, got {actual}")
        os.replace(tmp, archive)
        print(f"[fetch_python] Verified {archive.name} (sha256={actual})")
    else:
        print(f"[fetch_python] Cache hit (SHA-256 OK): {archive.name}")

    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tf:
        tf.extractall(OUT_DIR, filter="data")

    if not py_bin.is_file():
        raise SystemExit(f"Expected python binary missing after extract: {py_bin}")
    print(f"[fetch_python] Extracted {py_bin}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
