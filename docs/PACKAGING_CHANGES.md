# Packaging Changes Log (`vvc/**` Backend)

Per Packaging Rule 1, `vvc/**` remains read-only except for frozen-aware path resolution and (only if needed) caption `fontsdir`.

## Backend Edits (`vvc/**`)
**None.** `git diff --stat -- vvc` is empty.

- `vvc.platform_utils.assets_dir()` already resolves `sys._MEIPASS / "assets"` when frozen with PyInstaller (verified by `bridge/tests/test_frozen_bridge.py`).
- Caption rendering with bundled static FFmpeg 9.1 (`libass` + CoreText) resolves macOS `Helvetica Neue` natively under `PATH=/usr/bin:/bin` with zero fontconfig configuration, so no `fontsdir` edit to `vvc/media/captions.py` was required.

## Packaging & Sidecar Additions (Outside `vvc/**`)
- `bridge/frozen.py`: `is_frozen()`, `resource_dir()`, `configure_frozen_env()` (`HF_HUB_DISABLE_TELEMETRY=1`, `certifi` TLS CA bundle), `configure_bundled_ffmpeg()` (`VVC_FFMPEG`/`VVC_FFPROBE` prepended to `PATH` without mutating user settings).
- `bridge/model_handlers.py`: `models.status` and `models.ensure` RPC methods + `ensure_whisper_model()` for first-run download progress and `--bundle-model` resource copy.
- `app/src/main/main.ts`, `bridgeProcess.ts`, `menu.ts`, `ipc.ts`, `electron-builder.yml`, `afterPack.cjs`, `afterSign.cjs`: `userData` pinned to `ViralVideoClipper`, packaged sidecar launch, DevTools disabled in production, Electron fuses, inside-out Mach-O signing.
- `vvc/core/assets.py`: Unified zero-download asset provisioner (`assets.ensure`) for `ffmpeg`/`ffprobe`, `deno`, YuNet, and Light-ASD.
- `tools/`: `make_icons.ts`, `fetch_ffmpeg.py`, `fetch_model.py`, `freeze_bridge.py`, `make_notices.py`, `audit_package.py`, `build_release.py`.
