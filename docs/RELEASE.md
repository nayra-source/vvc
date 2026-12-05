# Release Process & Verification Checklist

## 1. Version Consistency
Before any release or dry-run, all version declarations must agree:
```bash
python3 tools/check_version.py
```
On tag pushes (`vX.Y.Z`), CI also runs:
```bash
python3 tools/check_version.py --tag "vX.Y.Z"
```
This checks `app/package.json`, `app/package-lock.json`, `pyproject.toml`, `vvc/__init__.py`, and `vvc/core/assets.py`.

## 2. Dry-Run (`workflow_dispatch`) vs Release (`v*` tag)
- **Dry-run:** Trigger **Cross-Platform Release Build** (`release.yml`) via `workflow_dispatch` on a branch. It runs the full matrix build, packaged-bridge verification, and `verify-assets`, and uploads installer artifacts without creating or publishing a GitHub Release.
- **Tag release:** Pushing a `v*` tag triggers the same matrix + `verify-assets` jobs, then runs `publish` only if every build and asset check passes. `publish` creates a **draft** release with `SHA256SUMS.txt` and `CHANGELOG.md` notes, then publishes it.

## 3. Clean-Machine Verification Gates (`.github/workflows/release.yml`)
Every release build must pass:
1. **Reproducible freeze (`tools/freeze_bridge.py`):**
   - Pinned `pyinstaller==6.22.3`.
   - Explicit build interpreter (`build/python-arm64` via `tools/fetch_python.py` on macOS arm64; `--python "$VENV_PY"` on Windows/Linux; no silent `sys.executable` fallback).
   - `_internal/numpy` + native libraries present and `0` missing required top-level imports in `warn-vvc-bridge.txt`.
2. **Packaged output verification (`tools/verify_packaged_bridge.py`):**
   - Runs `vvc-bridge --self-test` and JSON-RPC `app.init` **from the packaged installer/unpacked output** (`vvc.app/Contents/Resources/vvc-bridge`, `win-unpacked/resources/vvc-bridge`, extracted `.AppImage`) with `PYTHONPATH`/`PYTHONHOME` unset, `PATH` stripped of Python, `cwd` outside the repo, and temp `HOME`.
   - Includes `--negative-test` (removing `_internal/numpy` must fail `--self-test`).
   - **macOS arm64:** `codesign --verify --deep --strict`, 0 unsigned Mach-O binaries, and `com.apple.quarantine` simulation.
   - **Linux x64:** `objdump -T` max `GLIBC <= 2.35` and bare `ubuntu:22.04` container run (no Python, no FUSE2).
   - **Windows x64:** `pefile` DLL import check confirming `vcruntime140*.dll`/`msvcp140.dll` are bundled in `_internal`.
3. **Asset URL & SHA-256 verification (`verify-assets`):**
   - Downloads and verifies pinned FFmpeg, Deno, and Python URLs + hashes, tests Whisper `base` + Light-ASD download, and logs YuNet/Light-ASD hashes to `$GITHUB_STEP_SUMMARY`.
