#!/usr/bin/env python3
"""Audit packaged vvc.app and frozen vvc-bridge for source leaks, forbidden dirs, and host paths."""
from __future__ import annotations

import argparse
import getpass
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
def _default_app_and_bridge() -> tuple[Path, Path, str]:
    if sys.platform == "darwin":
        return (
            ROOT / "app" / "release" / "mac-arm64" / "vvc.app",
            ROOT / "build" / "bridge" / "macos-arm64" / "vvc-bridge",
            "darwin-arm64",
        )
    if sys.platform.startswith("win"):
        return (
            ROOT / "app" / "release" / "win-unpacked",
            ROOT / "build" / "bridge" / "windows-x64" / "vvc-bridge",
            "win32-x64",
        )
    return (
        ROOT / "app" / "release" / "linux-unpacked",
        ROOT / "build" / "bridge" / "linux-x64" / "vvc-bridge",
        "linux-x64",
    )


DEFAULT_APP, FROZEN_BRIDGE, PLATFORM_BIN_DIR = _default_app_and_bridge()


def dir_size_mb(path: Path) -> float:
    total = sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return total / (1024 * 1024)


def _read_asar_files(asar_path: Path) -> list[str]:
    """Read file tree from an Electron app.asar header without external tools."""
    with asar_path.open("rb") as fh:
        header_buf = fh.read(16)
        if len(header_buf) < 16:
            return []
        header_size = struct.unpack("<I", header_buf[12:16])[0]
        json_bytes = fh.read(header_size)
        # Trim trailing NUL padding
        json_str = json_bytes.rstrip(b"\x00").decode("utf-8", errors="replace")
        tree = json.loads(json_str)

    files: list[str] = []

    def walk(node: dict, prefix: str) -> None:
        children = node.get("files")
        if not isinstance(children, dict):
            return
        for name, sub in children.items():
            rel = f"{prefix}/{name}" if prefix else name
            if "files" in sub:
                walk(sub, rel)
            else:
                files.append(rel)

    walk(tree, "")
    return files


def audit_tree(label: str, root: Path) -> list[str]:
    issues: list[str] = []
    if not root.exists():
        return [f"{label}: directory not found ({root})"]

    host_user = getpass.getuser()
    host_root = str(ROOT)
    forbidden_paths = [host_root, f"/Users/{host_user}/Documents", f"/Users/{host_user}/.venv"]

    for p in root.rglob("*"):
        rel = p.relative_to(root).as_posix()
        low = rel.lower()

        if p.is_symlink():
            is_model = low.startswith("models/") or "/models/" in low
            if sys.platform.startswith("win") or is_model:
                issues.append(f"{label}: symlink forbidden (breaks Windows 7-Zip): {rel}")
            continue
        if "models--" in low:
            issues.append(f"{label}: HuggingFace cache dir forbidden: {rel}")
        if not p.is_file():
            continue

        if any(part in ("__pycache__", "test_results", ".git") for part in p.parts):
            issues.append(f"{label}: forbidden dir: {rel}")
        if "/tests/" in f"/{low}" or low.startswith("tests/"):
            issues.append(f"{label}: test file leaked: {rel}")
        if "/docs/" in f"/{low}" or low.startswith("docs/"):
            issues.append(f"{label}: docs file leaked: {rel}")
        if "fake_pypi" in low or "9999.1.1" in low:
            issues.append(f"{label}: fake PyPI test artifact leaked: {rel}")
        if p.suffix in (".ts", ".tsx", ".map"):
            issues.append(f"{label}: TypeScript/sourcemap leaked: {rel}")
        if p.suffix == ".py":
            # Only third-party packages inside PyInstaller _internal/ are allowed;
            # vvc/ and bridge/ .py sources (or any .py outside _internal/) must NEVER appear.
            in_internal = low.startswith("_internal/") or "/_internal/" in low
            is_vvc_or_bridge = low.startswith(("vvc/", "bridge/")) or "/vvc/" in low or "/bridge/" in low
            if not in_internal or is_vvc_or_bridge:
                issues.append(f"{label}: .py source leaked: {rel}")

        if p.suffix in (".json", ".plist", ".yml", ".yaml", ".txt", ".cfg", ".ini") and p.stat().st_size < 2_000_000:
            try:
                txt = p.read_text(encoding="utf-8", errors="ignore")
                for fp in forbidden_paths:
                    if fp in txt:
                        issues.append(f"{label}: host path '{fp}' found in {rel}")
            except OSError:
                pass

    return issues


def audit_asar(app_dir: Path) -> tuple[list[str], list[str]]:
    res_dir = app_dir / "Contents" / "Resources" if sys.platform == "darwin" else app_dir / "resources"
    asar_path = res_dir / "app.asar"
    if not asar_path.is_file():
        return [f"Missing app.asar at {asar_path}"], []
    files = _read_asar_files(asar_path)
    issues: list[str] = []
    for rel in files:
        low = rel.lower()
        if rel.endswith((".ts", ".tsx", ".map")):
            issues.append(f"app.asar: TypeScript/sourcemap leaked: {rel}")
        if low.startswith(("tests/", "docs/", ".git/", "node_modules/")):
            issues.append(f"app.asar: forbidden path leaked: {rel}")
        if "dist/tools/" in low:
            issues.append(f"app.asar: dev tool leaked: {rel}")
    return issues, files


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=DEFAULT_APP)
    args = parser.parse_args()

    print("=== Package Audit Report ===")
    all_issues: list[str] = []

    if FROZEN_BRIDGE.is_dir():
        print(f"Frozen bridge: {FROZEN_BRIDGE} ({dir_size_mb(FROZEN_BRIDGE):.1f} MB)")
        all_issues += audit_tree("frozen-bridge", FROZEN_BRIDGE)
    else:
        print("Frozen bridge: not built (skipped)")

    app_dir = args.app
    if app_dir.is_dir():
        res = app_dir / "Contents" / "Resources" if sys.platform == "darwin" else app_dir / "resources"
        print(f"App bundle:    {app_dir} ({dir_size_mb(app_dir):.1f} MB)")
        exe_ext = ".exe" if sys.platform.startswith("win") else ""
        font_reqs: list[str] = ["assets/fonts/FONTS-MANIFEST.json", "assets/fonts/OFL.txt"]
        manifest_path = ROOT / "assets" / "fonts" / "FONTS-MANIFEST.json"
        if manifest_path.is_file():
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
            seen_ofl: set[str] = set()
            for f_entry in manifest_data.get("fonts", []):
                font_reqs.append(f"assets/fonts/{f_entry['file']}")
                ofl_f = f_entry.get("license_file")
                if ofl_f and ofl_f not in seen_ofl:
                    seen_ofl.add(ofl_f)
                    font_reqs.append(f"assets/fonts/{ofl_f}")
        for req_rel in (
            f"vvc-bridge/vvc-bridge{exe_ext}",
            f"bin/{PLATFORM_BIN_DIR}/ffmpeg{exe_ext}",
            f"bin/{PLATFORM_BIN_DIR}/ffprobe{exe_ext}",
            f"bin/{PLATFORM_BIN_DIR}/deno{exe_ext}",
            "assets/face_detection_yunet_2023mar.onnx",
            *font_reqs,
            "models/base/model.bin",
            "THIRD_PARTY_NOTICES.txt",
            "LICENSE.txt",
        ):
            req_path = res / req_rel
            if not req_path.is_file() or req_path.is_symlink():
                all_issues.append(f"Missing or symlinked required resource: {res.name}/{req_rel}")

        all_issues += audit_tree("app-resources", res)
        asar_issues, asar_files = audit_asar(app_dir)
        all_issues += asar_issues
        print(f"app.asar:      {len(asar_files)} entries (minified JS/HTML/CSS/assets; extractable via asar)")
        pyz = res / "vvc-bridge" / "_internal" / "base_library.zip"
        if pyz.is_file():
            print(f"PyInstaller:   bytecode archive present (extractable via pyinstxtractor)")
    else:
        print(f"App bundle:    not found at {app_dir} (skipped)")

    max_artifact_bytes = int(1.9 * 1024 * 1024 * 1024)
    release_dir = ROOT / "app" / "release"
    if release_dir.is_dir():
        for art in sorted(release_dir.iterdir()):
            if art.is_file() and art.suffix.lower() in (".dmg", ".zip", ".exe", ".appimage"):
                sz = art.stat().st_size
                gb = sz / (1024 * 1024 * 1024)
                mb = sz / (1024 * 1024)
                print(f"Release artifact: {art.name} ({mb:.1f} MB / {gb:.2f} GB)")
                if sz >= max_artifact_bytes:
                    all_issues.append(
                        f"Release artifact '{art.name}' is {gb:.2f} GB (>= 1.90 GB limit; GitHub Releases hard cap is 2.00 GB)"
                    )

    if all_issues:
        print("\nISSUES FOUND:")
        for iss in all_issues:
            print(" -", iss)
        return 1

    print("Audit PASSED: 0 issues.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
