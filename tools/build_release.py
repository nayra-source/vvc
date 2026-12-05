#!/usr/bin/env python3
"""One-command macOS Apple Silicon (arm64) release builder for Viral Video Clipper (`vvc`)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
APP_PKG = APP_DIR / "package.json"
RELEASES_ROOT = ROOT / "releases"
E2E_OUT = ROOT / "build" / "e2e" / "vvc-e2e.app"

MACHO_MAGICS = (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe")


def _run(stage: str, cmd: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    print(f"\n[{stage}] $ {' '.join(cmd)}")
    res = subprocess.run(cmd, cwd=str(cwd), env=env)
    if res.returncode != 0:
        raise SystemExit(f"[FAIL] Stage '{stage}' failed with exit code {res.returncode}")


def _parse_ver(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def _scan_minos(roots: list[Path], base_for_rel: Path | None = None) -> tuple[str, list[tuple[str, str]]]:
    """Scan all Mach-O files under roots for LC_BUILD_VERSION / LC_VERSION_MIN_MACOSX."""
    rows: list[tuple[tuple[int, ...], str, str]] = []
    for root in roots:
        if not root.exists():
            continue
        candidates = [root] if root.is_file() else list(root.rglob("*"))
        for p in candidates:
            if not p.is_file() or p.is_symlink():
                continue
            try:
                with p.open("rb") as fh:
                    if fh.read(4) not in MACHO_MAGICS:
                        continue
            except OSError:
                continue
            out = subprocess.check_output(["vtool", "-show-build", str(p)], text=True, stderr=subprocess.DEVNULL)
            vers: list[str] = []
            for blk in out.split("Load command"):
                if "LC_BUILD_VERSION" in blk or "LC_VERSION_MIN_MACOSX" in blk:
                    m = re.search(r"(?:minos|version)\s+(\d+\.\d+(?:\.\d+)?)", blk)
                    if m:
                        vers.append(m.group(1))
            if vers:
                mx = max(vers, key=_parse_ver)
                rel = str(p.relative_to(base_for_rel)) if base_for_rel and p.is_relative_to(base_for_rel) else str(p)
                rows.append((_parse_ver(mx), mx, rel))
    if not rows:
        raise SystemExit("[FAIL] minos_scan: no Mach-O binaries found")
    rows.sort(key=lambda r: (-r[0][0], -r[0][1], r[2]))
    return rows[0][1], [(v, rel) for _, v, rel in rows[:10]]


def _preflight() -> str:
    if sys.platform != "darwin":
        raise SystemExit(f"[FAIL] preflight: macOS required, got {sys.platform}")
    py_arch = platform.machine()
    if py_arch != "arm64":
        raise SystemExit(f"[FAIL] preflight: Python must be arm64, got {py_arch}")
    py_file = subprocess.check_output(["file", sys.executable], text=True).strip()
    if "x86_64" in py_file:
        raise SystemExit(f"[FAIL] preflight: Python executable is x86_64/Rosetta: {py_file}")
    node_arch = subprocess.check_output(["node", "-p", "process.arch"], text=True).strip()
    if node_arch != "arm64":
        raise SystemExit(f"[FAIL] preflight: Node must be arm64, got {node_arch}")

    free_gb = shutil.disk_usage(ROOT).free / (1024**3)
    print(f"[preflight] Python: {sys.version.split()[0]} ({py_arch})")
    print(f"[preflight] Node:   {subprocess.check_output(['node', '-v'], text=True).strip()} ({node_arch})")
    print(f"[preflight] Free disk: {free_gb:.1f} GB")
    if free_gb < 10.0:
        raise SystemExit(f"[FAIL] preflight: need >= 10 GB free disk space, found {free_gb:.1f} GB")

    pkg = json.loads(APP_PKG.read_text(encoding="utf-8"))
    return str(pkg["version"])


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _write_install_md(dest_dir: Path, version: str, min_macos: str) -> None:
    content = f"""# Installing Viral Video Clipper (`vvc` v{version}) on macOS

## Supported Macs
- **Apple Silicon only** (M1 / M2 / M3 / M4 / M5, `arm64`)
- **macOS {min_macos} or newer**
- Intel Macs are not supported.

## Installation Steps
1. Download `vvc-{version}-macos-arm64.dmg` (or `.zip`).
2. Double-click the `.dmg` to open it, then drag **Viral Video Clipper** (`vvc.app`) into your **Applications** folder.
3. Eject the disk image.

## First Launch (Unsigned / Ad-hoc Build)
Because this build is ad-hoc signed (not Apple-notarized), macOS Gatekeeper blocks the first launch with:
> *"Apple could not verify 'vvc.app' is free of malware that may harm your Mac or compromise your privacy."*
> Buttons: **Done** | **Move to Trash**

To open it (verified on macOS 27.2.1):
1. Click **Done** (do **not** click *Move to Trash*).
2. Open **System Settings → Privacy & Security**.
3. Scroll down to the **Security** section — you will see:
   *"vvc.app was blocked to protect your Mac."*
4. Click **Open Anyway**, authenticate with Touch ID / your Mac password, and click **Open** in the confirmation dialog.
   *(Note: on older macOS 14 Sonoma, **Right-click (or Control-click) `vvc.app` → Open → Open** also works directly in Finder; on macOS 15 Sequoia and newer, System Settings → Privacy & Security → Open Anyway is required. `xattr -dr com.apple.quarantine` is blocked by `com.apple.provenance` on macOS 27.2.1 and is not recommended.)*

## First-Run Speech Model Download
- The first time you analyze a video, Viral Video Clipper downloads the Whisper `base` speech model (about **140 MB**, one time) into your user data folder. An internet connection is required for that first download; subsequent runs work offline.

## Where Data & Logs Live
- Settings, cache, and models: `~/Library/Application Support/ViralVideoClipper/`
- Logs: `~/Library/Logs/ViralVideoClipper/`

## How to Uninstall
- Drag `vvc.app` from **Applications** to the **Trash**. Your settings and downloaded models remain in `~/Library/Application Support/ViralVideoClipper/` unless you delete that folder too.

## Sharing This App
- Share the `.dmg` file directly via AirDrop, cloud drive, or link. If re-compressing `vvc.app`, use `ditto -c -k --keepParent /Applications/vvc.app vvc.zip` (do not use Finder's Compress on `.app`).
"""
    (dest_dir / "INSTALL.md").write_text(content, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone macOS arm64 release for vvc.")
    parser.add_argument("--bundle-model", default="", help="Optional Whisper model to bundle (e.g. base)")
    parser.add_argument("--python", default="", help="Path to arm64 Python 3.12 (or VVC_BUILD_PYTHON)")
    parser.add_argument("--sign", choices=["auto", "never"], default="auto")
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--reuse-venv", action="store_true", help="Reuse build/venv-freeze-arm64")
    parser.add_argument(
        "--e2e",
        action="store_true",
        help="Build TEST-ONLY vvc-e2e.app into build/e2e/ with inspect fuses enabled (never placed in releases/)",
    )
    args = parser.parse_args()

    timings: list[tuple[str, float]] = []

    def timed(name: str, fn) -> None:
        t0 = time.perf_counter()
        fn()
        timings.append((name, time.perf_counter() - t0))

    version = ""

    def step_preflight() -> None:
        nonlocal version
        version = _preflight()

    timed("preflight", step_preflight)
    timed("check_version", lambda: _run("check_version", [sys.executable, str(ROOT / "tools" / "check_version.py")]))
    timed("icons", lambda: _run("icons", ["node", str(ROOT / "tools" / "make_icons.ts")]))
    timed("fetch_ffmpeg", lambda: _run("fetch_ffmpeg", [sys.executable, str(ROOT / "tools" / "fetch_ffmpeg.py")]))
    timed("fetch_jsruntime", lambda: _run("fetch_jsruntime", [sys.executable, str(ROOT / "tools" / "fetch_jsruntime.py")]))

    if not args.python and not os.environ.get("VVC_BUILD_PYTHON", "").strip():
        timed("fetch_python", lambda: _run("fetch_python", [sys.executable, str(ROOT / "tools" / "fetch_python.py")]))

    if args.bundle_model:
        timed(
            "fetch_model",
            lambda: _run(
                "fetch_model",
                [sys.executable, str(ROOT / "tools" / "fetch_model.py"), "--model", args.bundle_model],
            ),
        )

    freeze_cmd = [sys.executable, str(ROOT / "tools" / "freeze_bridge.py")]
    if args.python:
        freeze_cmd += ["--python", args.python]
    if args.reuse_venv:
        freeze_cmd.append("--reuse-venv")
    timed("freeze_bridge", lambda: _run("freeze_bridge", freeze_cmd))
    timed("notices", lambda: _run("notices", [sys.executable, str(ROOT / "tools" / "make_notices.py")]))

    def step_npm_build() -> None:
        _run("npm_ci", ["npm", "ci"], cwd=APP_DIR)
        _run("npm_build", ["npm", "run", "build"], cwd=APP_DIR)

    timed("electron_build", step_npm_build)

    computed_min_macos = ""

    def step_pre_scan() -> None:
        nonlocal computed_min_macos
        computed_min_macos, _ = _scan_minos(
            [
                ROOT / "build" / "bridge" / "macos-arm64" / "vvc-bridge",
                ROOT / "build" / "ffmpeg" / "macos-arm64",
                ROOT / "packaging" / "bin" / "darwin-arm64",
                APP_DIR / "node_modules" / "electron" / "dist" / "Electron.app",
            ],
            base_for_rel=ROOT,
        )
        print(f"[pre_minos_scan] Computed minimum macOS version from inputs: {computed_min_macos}")

    timed("pre_minos_scan", step_pre_scan)

    def step_package() -> None:
        rel_out = APP_DIR / "release"
        if rel_out.exists():
            shutil.rmtree(rel_out)
        env = os.environ.copy()
        env["VVC_SIGN_MODE"] = args.sign
        if args.e2e:
            env["VVC_E2E_FUSES"] = "1"
        eb_cmd = [
            "npx",
            "electron-builder",
            "--mac",
            "--arm64",
            f"-c.mac.minimumSystemVersion={computed_min_macos}",
        ]
        if args.e2e:
            eb_cmd.append("--dir")
        if args.bundle_model:
            import yaml

            eb_cfg_path = APP_DIR / "electron-builder.yml"
            cfg_data = yaml.safe_load(eb_cfg_path.read_text(encoding="utf-8"))
            cfg_data.setdefault("extraResources", []).append(
                {"from": f"../build/models/{args.bundle_model}", "to": f"models/{args.bundle_model}"}
            )
            merged_cfg = ROOT / "build" / "electron-builder.resolved.json"
            merged_cfg.write_text(json.dumps(cfg_data, indent=2), encoding="utf-8")
            eb_cmd += ["--config", str(merged_cfg)]
        _run("electron_builder", eb_cmd, cwd=APP_DIR, env=env)

    timed("electron_builder", step_package)

    built_app = APP_DIR / "release" / "mac-arm64" / "vvc.app"

    def step_minos_gate() -> None:
        max_minos, top10 = _scan_minos([built_app], base_for_rel=built_app)
        print("\n[minos_gate] Top 10 highest LC_BUILD_VERSION minos in vvc.app:")
        for v, rel in top10:
            print(f"  {v:<6} {rel}")
        print(f"[minos_gate] Maximum minos={max_minos} (target mac.minimumSystemVersion={computed_min_macos})")
        if _parse_ver(max_minos) > _parse_ver(computed_min_macos):
            raise SystemExit(f"[FAIL] minos_gate: {max_minos} exceeds computed minimum {computed_min_macos}")

    timed("minos_gate", step_minos_gate)

    if args.e2e:
        def step_collect_e2e() -> None:
            E2E_OUT.parent.mkdir(parents=True, exist_ok=True)
            if E2E_OUT.exists():
                shutil.rmtree(E2E_OUT)
            shutil.copytree(built_app, E2E_OUT, symlinks=True)
            print(f"[e2e] Test-only bundle written to {E2E_OUT} (not placed in releases/)")

        timed("collect_e2e", step_collect_e2e)
        return 0

    release_dir = RELEASES_ROOT / f"v{version}" / "macos-arm64"
    dmg_name = f"vvc-{version}-macos-arm64.dmg"
    zip_name = f"vvc-{version}-macos-arm64.zip"

    def step_collect() -> None:
        release_dir.mkdir(parents=True, exist_ok=True)
        src_dmg = APP_DIR / "release" / dmg_name
        if not src_dmg.is_file():
            raise SystemExit(f"[FAIL] collect: missing DMG at {src_dmg}")
        if not built_app.is_dir():
            raise SystemExit(f"[FAIL] collect: missing vvc.app at {built_app}")

        shutil.copy2(src_dmg, release_dir / dmg_name)
        dst_zip = release_dir / zip_name
        if dst_zip.exists():
            dst_zip.unlink()
        _run("ditto_zip", ["ditto", "-c", "-k", "--keepParent", str(built_app), str(dst_zip)])

        shutil.copy2(ROOT / "THIRD_PARTY_NOTICES.txt", release_dir / "THIRD_PARTY_NOTICES.txt")
        shutil.copy2(ROOT / "LICENSE.txt", release_dir / "LICENSE.txt")
        _write_install_md(release_dir, version, computed_min_macos)

        sums = [
            f"{_sha256_file(release_dir / dmg_name)}  {dmg_name}",
            f"{_sha256_file(release_dir / zip_name)}  {zip_name}",
        ]
        (release_dir / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")

    timed("collect_release", step_collect)

    if not args.skip_tests:
        def step_smoke() -> None:
            packaged_bridge = built_app / "Contents" / "Resources" / "vvc-bridge" / "vvc-bridge"
            env = {**os.environ, "PYTHONPATH": str(ROOT), "VVC_BRIDGE_CMD": str(packaged_bridge)}
            _run("smoke_eof", [sys.executable, str(ROOT / "bridge" / "tests" / "test_pipe_eof.py")], env=env)
            _run("smoke_frozen", [sys.executable, str(ROOT / "bridge" / "tests" / "test_frozen_bridge.py")], env=env)

        timed("smoke_test", step_smoke)

    timed("audit_package", lambda: _run("audit_package", [sys.executable, str(ROOT / "tools" / "audit_package.py")]))

    print("\n=== Stage Timing Table ===")
    total_s = 0.0
    for name, sec in timings:
        total_s += sec
        print(f"  {name:<20} {sec:6.2f}s")
    print(f"  {'TOTAL':<20} {total_s:6.2f}s")

    print(f"\n=== Release Artifacts ({release_dir}) ===")
    for p in sorted(release_dir.iterdir()):
        if p.is_file():
            sz_mb = p.stat().st_size / (1024 * 1024)
            print(f"  {p.name:<36} {sz_mb:8.2f} MB")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
