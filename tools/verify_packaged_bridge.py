#!/usr/bin/env python3
"""Verify the packaged vvc-bridge binary from Electron installer/unpacked output.

Runs in a clean environment:
- PYTHONPATH, PYTHONHOME, VVC_PYTHON, VVC_BRIDGE_CMD unset
- PATH stripped of any Python interpreter
- cwd outside the repository
- HOME / XDG_* / APPDATA / LOCALAPPDATA pointed at a temporary directory

Also supports:
- --negative-test: copies the packaged bridge, deletes _internal/numpy, and asserts --self-test fails
- --check-codesign: (macOS) runs codesign --verify --deep --strict and verifies all Mach-O files
- --check-quarantine: (macOS) sets com.apple.quarantine xattr on a copy and verifies bridge runs
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MACHO_MAGICS = (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe")


def _clean_env(home_dir: Path) -> dict[str, str]:
    env: dict[str, str] = {
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
    }
    if sys.platform.startswith("win"):
        sys_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
        env["SYSTEMROOT"] = sys_root
        env["COMSPEC"] = os.environ.get("COMSPEC", os.path.join(sys_root, "System32", "cmd.exe"))
        env["PATH"] = os.path.join(sys_root, "System32")
        env["USERPROFILE"] = str(home_dir)
        env["APPDATA"] = str(home_dir / "AppData" / "Roaming")
        env["LOCALAPPDATA"] = str(home_dir / "AppData" / "Local")
        env["TEMP"] = str(home_dir / "Temp")
        env["TMP"] = env["TEMP"]
        for d in (env["APPDATA"], env["LOCALAPPDATA"], env["TEMP"]):
            Path(d).mkdir(parents=True, exist_ok=True)
    else:
        env["PATH"] = "/usr/bin:/bin"
        env["HOME"] = str(home_dir)
        env["TMPDIR"] = str(home_dir / "tmp")
        env["XDG_CONFIG_HOME"] = str(home_dir / ".config")
        env["XDG_CACHE_HOME"] = str(home_dir / ".cache")
        env["XDG_DATA_HOME"] = str(home_dir / ".local" / "share")
        Path(env["TMPDIR"]).mkdir(parents=True, exist_ok=True)
        if sys.platform == "darwin":
            for sub in ("Library/Application Support", "Library/Caches", "Library/Logs"):
                (home_dir / sub).mkdir(parents=True, exist_ok=True)
    return env


def _resolve_packaged_bridge(target_path: Path, tmp_extract: Path) -> tuple[Path, Path | None]:
    """Return (bridge_exe, app_bundle_or_none) from .app, unpacked dir, AppImage, or bridge exe."""
    p = target_path.resolve()
    if p.is_file():
        if p.name.endswith(".AppImage"):
            subprocess.run([str(p), "--appimage-extract"], cwd=str(tmp_extract), check=True)
            extracted = tmp_extract / "squashfs-root"
            bridge = extracted / "resources" / "vvc-bridge" / "vvc-bridge"
            return bridge, extracted
        return p, None

    if p.name.endswith(".app"):
        return p / "Contents" / "Resources" / "vvc-bridge" / "vvc-bridge", p

    exe_name = "vvc-bridge.exe" if sys.platform.startswith("win") else "vvc-bridge"
    # Electron-builder output root (e.g., /tmp/vvc-verify/eb-out or app/release)
    for rel in (
        f"mac-arm64/vvc.app/Contents/Resources/vvc-bridge/{exe_name}",
        f"win-unpacked/resources/vvc-bridge/{exe_name}",
        f"linux-unpacked/resources/vvc-bridge/{exe_name}",
        f"resources/vvc-bridge/{exe_name}",
        f"Contents/Resources/vvc-bridge/{exe_name}",
        exe_name,
    ):
        cand = p / rel
        if cand.is_file():
            app_root = cand.parents[3] if "Contents/Resources" in rel or "resources/vvc-bridge" in rel else None
            return cand, app_root

    raise SystemExit(f"[verify_packaged_bridge] Could not locate packaged {exe_name} under {p}")


def _run_bridge_checks(bridge_exe: Path, home_dir: Path, timeout_s: int = 120) -> None:
    if not bridge_exe.is_file():
        raise SystemExit(f"[verify_packaged_bridge] Missing bridge executable: {bridge_exe}")

    env = _clean_env(home_dir)
    cwd = Path(tempfile.gettempdir())

    print(f"[verify_packaged_bridge] Testing --self-test: {bridge_exe}")
    res = subprocess.run(
        [str(bridge_exe), "--self-test"],
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    if res.returncode != 0:
        print(res.stdout)
        print(res.stderr, file=sys.stderr)
        raise SystemExit(f"[verify_packaged_bridge] --self-test failed with code {res.returncode}")

    print(f"[verify_packaged_bridge] Testing JSON-RPC app.init: {bridge_exe}")
    req = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "app.init",
        "params": {"client_version": "ci-verify", "protocol_version": 1},
    }) + "\n"
    init_res = subprocess.run(
        [str(bridge_exe)],
        cwd=str(cwd),
        env=env,
        input=req,
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    if init_res.returncode != 0:
        print(init_res.stdout)
        print(init_res.stderr, file=sys.stderr)
        raise SystemExit(f"[verify_packaged_bridge] app.init failed with code {init_res.returncode}")

    lines = [ln.strip() for ln in init_res.stdout.splitlines() if ln.strip()]
    if not lines:
        raise SystemExit("[verify_packaged_bridge] app.init produced no stdout")
    payload = json.loads(lines[-1])
    if "result" not in payload or "vvc_version" not in payload["result"]:
        raise SystemExit(f"[verify_packaged_bridge] Unexpected app.init response: {payload}")
    print(f"[verify_packaged_bridge] app.init PASSED (vvc_version={payload['result']['vvc_version']})")


def _check_macos_codesign(app_bundle: Path, bridge_dir: Path) -> None:
    print(f"[verify_packaged_bridge] Verifying codesign --deep --strict on {app_bundle}")
    subprocess.run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app_bundle)], check=True)
    checked = 0
    for p in bridge_dir.rglob("*"):
        if not p.is_file() or p.is_symlink():
            continue
        try:
            with p.open("rb") as fh:
                if fh.read(4) not in MACHO_MAGICS:
                    continue
        except OSError:
            continue
        checked += 1
        r = subprocess.run(["codesign", "-v", str(p)], capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit(f"[verify_packaged_bridge] Unsigned/invalid Mach-O: {p} ({r.stderr.strip()})")
    print(f"[verify_packaged_bridge] codesign PASSED ({checked} Mach-O files in vvc-bridge verified)")


def _check_macos_quarantine(app_bundle: Path, home_dir: Path, timeout_s: int) -> None:
    prev = subprocess.run(
        ["xattr", "-p", "com.apple.quarantine", str(app_bundle)],
        capture_output=True,
        text=True,
    )
    had_prev = prev.returncode == 0
    subprocess.run(
        ["xattr", "-w", "com.apple.quarantine", "0081;6751a000;Safari;12345678-1234-1234-1234-1234567890AB", str(app_bundle)],
        check=True,
    )
    try:
        q_bridge = app_bundle / "Contents" / "Resources" / "vvc-bridge" / "vvc-bridge"
        _run_bridge_checks(q_bridge, home_dir / "quarantine", timeout_s=timeout_s)
        print("[verify_packaged_bridge] macOS quarantine simulation PASSED")
    finally:
        if had_prev:
            subprocess.run(["xattr", "-w", "com.apple.quarantine", prev.stdout.strip(), str(app_bundle)], check=False)
        else:
            subprocess.run(["xattr", "-d", "com.apple.quarantine", str(app_bundle)], check=False)


def _run_negative_test(bridge_exe: Path, tmp_dir: Path) -> None:
    bad_dir = tmp_dir / "negative-bridge"
    shutil.copytree(bridge_exe.parent, bad_dir, symlinks=True)
    numpy_dir = bad_dir / "_internal" / "numpy"
    if not numpy_dir.is_dir():
        raise SystemExit(f"[verify_packaged_bridge] Negative test setup failed: {numpy_dir} missing")
    shutil.rmtree(numpy_dir)
    bad_exe = bad_dir / bridge_exe.name
    res = subprocess.run(
        [str(bad_exe), "--self-test"],
        cwd=str(Path(tempfile.gettempdir())),
        env=_clean_env(tmp_dir / "neg-home"),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if res.returncode == 0:
        raise SystemExit("[verify_packaged_bridge] FAIL: bridge --self-test unexpectedly passed after deleting _internal/numpy!")
    print(f"[verify_packaged_bridge] Negative test PASSED (missing numpy failed as expected with rc={res.returncode})")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path, help="Path to .app, release dir, unpacked dir, .AppImage, or vvc-bridge binary")
    parser.add_argument("--timeout", type=int, default=120, help="Subprocess timeout in seconds")
    parser.add_argument("--negative-test", action="store_true", help="Assert --self-test fails when _internal/numpy is removed")
    parser.add_argument("--check-codesign", action="store_true", help="(macOS) Verify codesign --deep --strict and all Mach-O files")
    parser.add_argument("--check-quarantine", action="store_true", help="(macOS) Simulate com.apple.quarantine xattr and re-test")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="vvc_pkg_verify_") as td:
        td_path = Path(td)
        extract_dir = td_path / "extract"
        extract_dir.mkdir()
        home_dir = td_path / "home"
        home_dir.mkdir()

        bridge_exe, app_bundle = _resolve_packaged_bridge(args.target, extract_dir)
        _run_bridge_checks(bridge_exe, home_dir, timeout_s=args.timeout)

        if args.check_codesign:
            if sys.platform != "darwin" or app_bundle is None or not app_bundle.name.endswith(".app"):
                raise SystemExit("--check-codesign requires macOS .app bundle")
            _check_macos_codesign(app_bundle, bridge_exe.parent)

        if args.check_quarantine:
            if sys.platform != "darwin" or app_bundle is None or not app_bundle.name.endswith(".app"):
                raise SystemExit("--check-quarantine requires macOS .app bundle")
            _check_macos_quarantine(app_bundle, td_path, args.timeout)

        if args.negative_test:
            _run_negative_test(bridge_exe, td_path)

    print("[verify_packaged_bridge] ALL CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
