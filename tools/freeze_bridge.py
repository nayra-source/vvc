#!/usr/bin/env python3
"""Freeze bridge/server.py in a clean throwaway venv to build/bridge/macos-arm64/vvc-bridge."""
from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

def _target_slug() -> str:
    if sys.platform == "darwin":
        return "macos-arm64"
    if sys.platform.startswith("win"):
        return "windows-x64"
    return "linux-x64"


PYINSTALLER_VERSION = "6.22.3"
TARGET_SLUG = _target_slug()
ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "packaging" / "pyinstaller" / "vvc-bridge.spec"
OUT_PARENT = ROOT / "build" / "bridge" / TARGET_SLUG
WORK = ROOT / "build" / f"pyinstaller-work-{TARGET_SLUG}"
VENV_DIR = ROOT / "build" / f"venv-freeze-{TARGET_SLUG}"
REQ_FILE = ROOT / "requirements.txt"
PY_EXE_NAME = "python.exe" if sys.platform.startswith("win") else "python3.12"
STANDALONE_PY = (
    ROOT / "build" / "python-arm64" / "python" / "bin" / "python3.12"
    if sys.platform == "darwin"
    else ROOT / "build" / f"python-{TARGET_SLUG}" / "python" / ("Scripts" if sys.platform.startswith("win") else "bin") / PY_EXE_NAME
)

# Required top-level runtime packages that must NEVER appear as missing in warn-vvc-bridge.txt.
# Platform-specific stdlib (msvcrt, winreg, _winapi, nt, posix, pwd, grp, fcntl, termios, etc.)
# and intentionally excluded/optional packages (tkinter, matplotlib, pandas, nvidia, triton, etc.)
# are ignored by checking strictly against this required set.
REQUIRED_TOP_LEVEL_PACKAGES = frozenset({
    "vvc",
    "bridge",
    "numpy",
    "scipy",
    "cv2",
    "PIL",
    "torch",
    "faster_whisper",
    "ctranslate2",
    "tokenizers",
    "onnxruntime",
    "av",
    "huggingface_hub",
    "requests",
    "urllib3",
    "certifi",
    "platformdirs",
    "vaderSentiment",
    "yt_dlp",
    "yt_dlp_ejs",
    "brotli",
    "websockets",
    "mutagen",
    "Cryptodome",
})


def _parse_ver(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def _macho_minos(path: Path) -> str | None:
    out = subprocess.check_output(["vtool", "-show-build", str(path)], text=True, stderr=subprocess.DEVNULL)
    vers: list[str] = []
    for blk in out.split("Load command"):
        if "LC_BUILD_VERSION" in blk or "LC_VERSION_MIN_MACOSX" in blk:
            m = re.search(r"(?:minos|version)\s+(\d+\.\d+(?:\.\d+)?)", blk)
            if m:
                vers.append(m.group(1))
    if not vers:
        return None
    return max(vers, key=_parse_ver)


def _resolve_build_python(cli_python: str) -> Path:
    if cli_python:
        p = Path(cli_python).expanduser().resolve()
    elif os.environ.get("VVC_BUILD_PYTHON", "").strip():
        p = Path(os.environ["VVC_BUILD_PYTHON"].strip()).expanduser().resolve()
    elif STANDALONE_PY.is_file():
        p = STANDALONE_PY
    else:
        hint = (
            "Run `python3 tools/fetch_python.py` first, or pass --python / VVC_BUILD_PYTHON."
            if sys.platform == "darwin"
            else "Pass --python / VVC_BUILD_PYTHON pointing to a Python 3.12 interpreter."
        )
        raise SystemExit(
            f"[freeze_bridge] FAIL: Intended build Python not found (checked {STANDALONE_PY}). {hint} "
            f"Silent fallback to sys.executable is disabled."
        )
    if not p.is_file():
        raise SystemExit(f"[freeze_bridge] Build Python not found: {p}")
    return p


def _check_python_minos(py_bin: Path, max_minos: str) -> None:
    arch = subprocess.check_output([str(py_bin), "-c", "import platform; print(platform.machine())"], text=True).strip()
    if arch != "arm64":
        raise SystemExit(f"[freeze_bridge] Expected arm64 Python, got {arch} ({py_bin})")

    # Check both python binary and its libpython shared library / framework
    lib_info = subprocess.check_output(
        [
            str(py_bin),
            "-c",
            (
                "import pathlib, sysconfig; "
                "ld = sysconfig.get_config_var('LDLIBRARY') or ''; "
                "ldir = sysconfig.get_config_var('LIBDIR') or ''; "
                "p = pathlib.Path(ldir) / ld if ld and ldir else pathlib.Path(); "
                "print(p if p.exists() else '')"
            ),
        ],
        text=True,
    ).strip()

    targets = [py_bin]
    if lib_info:
        targets.append(Path(lib_info))

    for t in targets:
        minos = _macho_minos(t)
        print(f"[freeze_bridge] Interpreter binary {t.name}: minos={minos}")
        if minos and _parse_ver(minos) > _parse_ver(max_minos):
            raise SystemExit(
                f"[freeze_bridge] REFUSING to freeze with {t} (minos {minos} > target {max_minos}). "
                f"Pass --python / VVC_BUILD_PYTHON pointing to a macOS <= {max_minos} arm64 Python 3.12 "
                f"(or run tools/fetch_python.py)."
            )


def _venv_python(venv: Path) -> Path:
    if sys.platform.startswith("win"):
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def _prepare_clean_venv(build_py: Path, venv_dir: Path, reuse: bool) -> Path:
    py = _venv_python(venv_dir)
    if not reuse or not py.is_file():
        if venv_dir.exists():
            shutil.rmtree(venv_dir)
        venv_dir.parent.mkdir(parents=True, exist_ok=True)
        print(f"[freeze_bridge] Creating clean throwaway venv with {build_py}: {venv_dir}")
        subprocess.run([str(build_py), "-m", "venv", "--clear", str(venv_dir)], check=True)
        py = _venv_python(venv_dir)
        subprocess.run(
            [str(py), "-m", "pip", "install", "--upgrade", "pip", f"pyinstaller=={PYINSTALLER_VERSION}"],
            check=True,
        )
        if sys.platform != "darwin":
            subprocess.run(
                [
                    str(py),
                    "-m",
                    "pip",
                    "install",
                    "--index-url",
                    "https://download.pytorch.org/whl/cpu",
                    "torch>=2.1.0,<3",
                ],
                check=True,
            )
        subprocess.run(
            [str(py), "-m", "pip", "install", "-r", str(REQ_FILE)],
            check=True,
        )
    else:
        print(f"[freeze_bridge] Reusing venv: {venv_dir}")
    return py


def _verify_bundle(bundle_dir: Path, work_dir: Path) -> None:
    if not bundle_dir.is_dir():
        raise SystemExit(f"Frozen bundle directory missing: {bundle_dir}")
    exe_name = "vvc-bridge.exe" if sys.platform.startswith("win") else "vvc-bridge"
    exe = bundle_dir / exe_name
    if not exe.is_file():
        raise SystemExit(f"Frozen executable missing: {exe}")

    files = [p for p in bundle_dir.rglob("*") if p.is_file()]
    total_bytes = sum(p.stat().st_size for p in files)
    print(f"\n[freeze_bridge] Unpacked size: {total_bytes / (1024 * 1024):.1f} MB ({len(files)} files)")

    top20 = sorted(files, key=lambda p: p.stat().st_size, reverse=True)[:20]
    print("[freeze_bridge] Top 20 largest files:")
    for p in top20:
        rel = p.relative_to(bundle_dir).as_posix()
        print(f"  {p.stat().st_size / (1024 * 1024):6.2f} MB  {rel}")

    violations: list[str] = []
    for p in files:
        rel = p.relative_to(bundle_dir).as_posix()
        low = rel.lower()
        rel_internal = low.removeprefix("_internal/")
        if "tkinter" in low or "_tkinter" in low:
            violations.append(f"tkinter present: {rel}")
        if rel_internal.startswith("nvidia/") or rel_internal.startswith("triton/"):
            violations.append(f"CUDA/triton wheel bloat present: {rel}")
        if "/tests/" in f"/{low}" or low.startswith("tests/"):
            violations.append(f"test module/data present: {rel}")
        if p.suffix == ".py" and (
            low.startswith(("vvc/", "bridge/")) or "/vvc/" in low or "/bridge/" in low
        ):
            violations.append(f"uncompiled .py source from vvc/ or bridge/: {rel}")

    if violations:
        print("\n[freeze_bridge] FAIL — forbidden files found in frozen bundle:")
        for v in violations[:30]:
            print(" -", v)
        raise SystemExit(1)

    numpy_dir = bundle_dir / "_internal" / "numpy"
    if not numpy_dir.is_dir():
        raise SystemExit(f"[freeze_bridge] FAIL — _internal/numpy directory missing: {numpy_dir}")
    native_exts = {".so", ".pyd", ".dll", ".dylib"}
    numpy_natives = [p for p in numpy_dir.rglob("*") if p.is_file() and p.suffix.lower() in native_exts]
    if not numpy_natives:
        raise SystemExit(f"[freeze_bridge] FAIL — no native libraries found inside {numpy_dir}")

    warn_file = work_dir / "vvc-bridge" / "warn-vvc-bridge.txt"
    if not warn_file.is_file():
        raise SystemExit(f"[freeze_bridge] FAIL — warn-vvc-bridge.txt missing: {warn_file}")
    missing_required: list[str] = []
    for line in warn_file.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^missing module named\s+([^\s]+)\s+-\s+imported by\s+", line)
        if not m:
            continue
        raw_mod = m.group(1).strip("'\"")
        if raw_mod in REQUIRED_TOP_LEVEL_PACKAGES:
            missing_required.append(line.strip())
    if missing_required:
        print("\n[freeze_bridge] FAIL — required top-level modules missing in warn-vvc-bridge.txt:")
        for line in missing_required[:30]:
            print(" -", line)
        raise SystemExit(1)

    print(
        f"[freeze_bridge] Verification PASSED (numpy native libs={len(numpy_natives)}, "
        "0 missing required top-level imports, no tkinter/tests/vvc/bridge .py sources)."
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", default="", help="Path to arm64 Python 3.12 interpreter (or VVC_BUILD_PYTHON)")
    parser.add_argument("--max-minos", default="14.0", help="Refuse interpreter with minos above this version")
    parser.add_argument("--reuse-venv", action="store_true", help="Reuse existing freeze venv")
    parser.add_argument("--out-parent", type=Path, default=OUT_PARENT, help="Parent directory for frozen vvc-bridge")
    parser.add_argument("--work-dir", type=Path, default=WORK, help="PyInstaller work directory")
    parser.add_argument("--venv-dir", type=Path, default=VENV_DIR, help="Throwaway freeze venv directory")
    args = parser.parse_args()

    subprocess.run([sys.executable, str(ROOT / "tools" / "check_version.py")], check=True)

    if sys.platform == "darwin" and platform.machine() != "arm64":
        raise SystemExit(f"Expected arm64 host, got {platform.machine()}")

    build_py = _resolve_build_python(args.python)
    if sys.platform == "darwin":
        _check_python_minos(build_py, args.max_minos)

    out_parent = args.out_parent.resolve()
    out_dir = out_parent / "vvc-bridge"
    work_dir = args.work_dir.resolve()
    venv_dir = args.venv_dir.resolve()

    py = _prepare_clean_venv(build_py, venv_dir, reuse=args.reuse_venv)
    out_parent.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    if out_dir.exists():
        shutil.rmtree(out_dir)

    env = os.environ.copy()
    env["PYINSTALLER_CONFIG_DIR"] = str(work_dir / "pyinstaller_cache")
    cmd = [
        str(py),
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(out_parent),
        "--workpath",
        str(work_dir),
        str(SPEC),
    ]
    print("[freeze_bridge] Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT), env=env, check=True)
    if sys.platform == "darwin":
        from dedupe_macos_dylibs import dedupe_macos_libavdevice

        deduped = dedupe_macos_libavdevice(out_dir / "_internal")
        if deduped:
            print(f"[freeze_bridge] Deduplicated {deduped} macOS libavdevice dylib(s)")
    _verify_bundle(out_dir, work_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
