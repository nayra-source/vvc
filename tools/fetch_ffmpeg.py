#!/usr/bin/env python3
"""Fetch and SHA-256 verify static ffmpeg & ffprobe from packaging/ffmpeg-manifest.json."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "packaging" / "ffmpeg-manifest.json"
CACHE_DIR = ROOT / "build" / "cache" / "ffmpeg"

TARGET_ALIASES = {
    "macos-arm64": "darwin-arm64",
}

TARGET_OUT_DIRS = {
    "darwin-arm64": ROOT / "build" / "ffmpeg" / "macos-arm64",
    "windows-x64": ROOT / "build" / "ffmpeg" / "windows-x64",
    "linux-x64": ROOT / "build" / "ffmpeg" / "linux-x64",
}


def _default_target() -> str:
    if sys.platform == "darwin":
        return "darwin-arm64"
    if sys.platform == "win32":
        return "windows-x64"
    if sys.platform.startswith("linux"):
        return "linux-x64"
    raise SystemExit(f"Unsupported host platform: {sys.platform}")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _download_verified(url: str, expected_sha256: str, cache_path: Path) -> Path:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.is_file():
        actual = _sha256_file(cache_path)
        if actual == expected_sha256.lower():
            print(f"[fetch_ffmpeg] Cache hit (SHA-256 OK): {cache_path.name}")
            return cache_path
        print(f"[fetch_ffmpeg] Cache checksum mismatch for {cache_path.name}; re-downloading...")
        cache_path.unlink()

    tmp = cache_path.with_name(f".{cache_path.name}.part")
    req = urllib.request.Request(url, headers={"User-Agent": "ViralVideoClipper/1.0"})
    hasher = hashlib.sha256()
    print(f"[fetch_ffmpeg] Downloading {url} ...")
    with urllib.request.urlopen(req, timeout=300) as resp, tmp.open("wb") as fh:  # noqa: S310
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            hasher.update(chunk)
            fh.write(chunk)

    actual = hasher.hexdigest().lower()
    if actual != expected_sha256.lower():
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"SHA-256 mismatch for {url}: expected {expected_sha256}, got {actual}")

    os.replace(tmp, cache_path)
    print(f"[fetch_ffmpeg] Verified {cache_path.name} ({cache_path.stat().st_size} bytes, sha256={actual})")
    return cache_path


def _extract_from_zip(archive_path: Path, binary_name: str, tmp_bin: Path) -> None:
    with zipfile.ZipFile(archive_path, "r") as zf:
        candidates = [
            m
            for m in zf.namelist()
            if not m.endswith("/") and Path(m).name == binary_name and ".." not in Path(m).parts
        ]
        if not candidates:
            raise SystemExit(f"'{binary_name}' not found in {archive_path}: {zf.namelist()}")
        with zf.open(candidates[0], "r") as src, tmp_bin.open("wb") as dst:
            shutil.copyfileobj(src, dst)


def _extract_from_tar(archive_path: Path, binary_name: str, tmp_bin: Path) -> None:
    with tarfile.open(archive_path, "r:*") as tf:
        candidates = [
            m
            for m in tf.getmembers()
            if m.isfile() and Path(m.name).name == binary_name and ".." not in Path(m.name).parts
        ]
        if not candidates:
            raise SystemExit(f"'{binary_name}' not found in {archive_path}")
        src = tf.extractfile(candidates[0])
        if src is None:
            raise SystemExit(f"Failed to read '{binary_name}' from {archive_path}")
        with src, tmp_bin.open("wb") as dst:
            shutil.copyfileobj(src, dst)


def _extract_binary(archive_path: Path, binary_name: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out_bin = out_dir / binary_name
    tmp_bin = out_dir / f".{binary_name}.tmp"

    lower_name = archive_path.name.lower()
    if lower_name.endswith(".zip"):
        _extract_from_zip(archive_path, binary_name, tmp_bin)
    elif lower_name.endswith((".tar.xz", ".tar.gz", ".tgz", ".txz")):
        _extract_from_tar(archive_path, binary_name, tmp_bin)
    else:
        raise SystemExit(f"Unsupported archive format: {archive_path.name}")

    os.chmod(tmp_bin, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
    os.replace(tmp_bin, out_bin)

    # Remove quarantine attribute if present
    if sys.platform == "darwin":
        subprocess.run(["xattr", "-d", "com.apple.quarantine", str(out_bin)], stderr=subprocess.DEVNULL, check=False)

    print(f"[fetch_ffmpeg] Extracted {out_bin} ({out_bin.stat().st_size / (1024 * 1024):.1f} MB)")
    return out_bin


def _cache_filename(url: str, sha256: str, version: str, target: str) -> str:
    lower_url = url.lower()
    for ext in (".tar.xz", ".tar.gz", ".tgz", ".txz", ".zip"):
        if lower_url.endswith(ext):
            return f"ffmpeg-{version}-{target}-{sha256[:12]}{ext}"
    return f"ffmpeg-{version}-{target}-{sha256[:12]}.bin"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--target",
        default=None,
        help="Target platform (darwin-arm64, macos-arm64, windows-x64, linux-x64). Defaults to host OS.",
    )
    args = parser.parse_args()

    raw_target = args.target or _default_target()
    target = TARGET_ALIASES.get(raw_target, raw_target)

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    target_spec = manifest["targets"].get(target)
    if not target_spec:
        raise SystemExit(f"Unsupported target: {raw_target}")

    out_dir = TARGET_OUT_DIRS.get(target) or (ROOT / "build" / "ffmpeg" / target_spec.get("out_dir", target))
    version = manifest["version"]

    expected_binaries: list[Path] = []
    for tool_name in ("ffmpeg", "ffprobe"):
        spec = target_spec[tool_name]
        cache_name = _cache_filename(spec["url"], spec["sha256"], version, target)
        archive_path = _download_verified(spec["url"], spec["sha256"], CACHE_DIR / cache_name)
        _extract_binary(archive_path, spec["binary"], out_dir)
        expected_binaries.append(out_dir / spec["binary"])

    missing = [p for p in expected_binaries if not p.is_file() or p.stat().st_size == 0]
    if missing:
        missing_str = ", ".join(str(p) for p in missing)
        raise SystemExit(f"[fetch_ffmpeg] Missing or empty expected FFmpeg binaries: {missing_str}")

    print(f"[fetch_ffmpeg] Verified output directory: {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
