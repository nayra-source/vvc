# Changelog

## [Unreleased]
### Added
- **Bundled Static Noto Sans Fonts (Latin, CJK & 9 Indic Scripts):** Replaced variable CJK/Devanagari fonts with verified static Noto Sans fonts (`assets/fonts/FONTS-MANIFEST.json` + per-script SIL OFL 1.1 licenses) for Latin, CJK (`NotoSans{JP,KR,SC,TC}-Bold.otf`), and 9 Indic scripts (Devanagari, Bengali, Gurmukhi, Gujarati, Oriya, Tamil, Telugu, Kannada, Malayalam), plus Assamese (`as`) and Odia (`or`, NLLB-only) in `vvc/languages.py`.
- **Script-Aware Font Selection & CJK Line-Width Wrapping:** Added `detect_dominant_font_script()` with Han-unification tie-breaking (`ja`/`zh`/`zh-tw`/`ko` hint, `cjk_sc` default), PlayResX-derived CJK line-width wrapping in `plan_caption_events()`, and automated `fontTools` + `libass` render verification (`tests/test_indic_fonts.py` + `tools/verify_packaged_bridge.py --check-caption-fonts` across macOS, Windows, and Linux `ubuntu:22.04`).

### Changed
- **Focused Caption Language Dropdown & Preview Fidelity:** Reduced the UI caption language selector to **Auto-detect** (default), **English**, **Hindi (Devanagari)**, **Hinglish (Roman)**, **Chinese**, **Japanese**, and **Korean**; wired `@font-face` rules (copied from `assets/fonts/` at build time under `font-src 'self'`), `res.font_family`/`res.cjk`/`res.rtl` in `exportScreen.ts`, and removed unconditional CSS `text-transform: uppercase` so `style.uppercase` is respected.
- **Single-Language Captions & Streamlined Export Controls:** Removed post-analysis caption language switching (`captions.retranscribe`), `build_multilang_translations()`, and the `"Customize captions"` modal (`CaptionModal`). Caption language is selected on the **Creating** tab before analysis, and the **Export** tab now provides inline **Position** (Bottom / Middle / Top), **Text** color, and **Highlight** color controls that update live previews without interrupting playback.
- **Cache Compatibility:** Removed `cache/analysis/translations/` read/write logic and `AnalysisResult.translations` while keeping `PIPELINE_VERSION = 4`. Existing v4 caches continue loading cleanly, and any orphaned `cache/analysis/translations/` files from older versions are harmless and removed by **Clear Cache**.
- **Packaged-Mode Hardening & Cold-Start Resilience:** Packaged builds now ignore `VVC_BRIDGE_CMD`/`VVC_PYTHON`/`pythonPath` unless `VVC_E2E_ALLOW_BRIDGE_OVERRIDE=1` is set, route `vvc:python-test` to `vvc-bridge --self-test`, emit user-facing reinstall + log-path diagnostics when frozen, and allow up to 240s on the first packaged `app.init` with a non-blocking verification banner (`First launch: your system is verifying the app. This can take a few minutes.`).
- **Build Reproducibility & Release CI:** Pinned `pyinstaller==6.22.3`, added explicit `collect_all` for `numpy` and runtime deps, fixed `STANDALONE_PY` (`build/python-arm64`) with no silent `sys.executable` fallback, added bundle assertions (`_internal/numpy` + `warn-vvc-bridge.txt`) and `tools/verify_packaged_bridge.py`, and updated `.github/workflows/release.yml` to verify packaged outputs across macOS arm64, Windows x64, and Linux x64 (`ubuntu-22.04` + `verify-assets` + draft-then-publish).

## [1.3.1] — 2026-12-03
### Breaking Changes & Upgrading
- **Analysis Cache Format (`PIPELINE_VERSION` 1 → 2):** Analysis caches from older versions are automatically invalidated and purged on next save to support updated visual/audio feature extraction. Previously analyzed videos show *"Re-analyzing (app updated)..."* on first re-run.
- **`ExportSettings.speaker_focus` (`bool = True`):** Smart Speaker Focus (Light-ASD active-speaker reframing) is enabled by default on new and migrated settings; toggle it on the Export screen.
- **3-Step UI Shortcuts:** Removed legacy 4-tab, LogDrawer, and CommandPalette shortcuts (`Cmd/Ctrl+4`, `Cmd/Ctrl+L`, `Cmd/Ctrl+K`); aligned menu and renderer on `Cmd/Ctrl+1/2/3`, `Cmd/Ctrl+O`, and `Cmd/Ctrl+Shift+D`.
- **Legacy Tk GUI Deprecated:** Removed `customtkinter` from `requirements.txt` and `pyproject.toml`. The Electron + TypeScript desktop UI is the sole supported frontend.

### Added
- **Zero-Manual-Download Auto-Provisioning (`vvc/core/assets.py`):** Automatically downloads missing runtime components (`ffmpeg`, `ffprobe`, `deno`, `face_detection_yunet_2023mar.onnx`, `light_asd_ava.model`, and Whisper models) into per-user app-data directories (`platformdirs`) on first need with HTTPS-only pinned URLs, SHA-256 verification, Range resume, retries, atomic writes, and a friendly *"Getting things ready…"* UI with offline retry.
- **Inline Card Video Previews:** Each clip card on the Export screen now includes its own 9:16 inline player (play/pause, scrubber, mute toggle, replay, `Space` key toggle, one-at-a-time playback) matching export reframing, silence-trimming, and captions.
- **Customize Captions on Export:** Added a **Customize captions** button on the Export screen opening `CaptionModal` and updating card previews live.
- **Clean-Environment CI & Smoke Verification:** Added `tools/smoke_clean.py`, `tools/check_version.py`, and CI `smoke-clean` jobs verifying clean provisioning + offline cached runs across macOS, Windows, and Linux.

### Changed
- **UI & Brand Consolidation:** Replaced the legacy 4-tab UI with the 3-step dark workflow (`Add video` → `Creating` → `Export`), coral `V` brand emblem, 3.75s startup splash, Download/Trim/Caption modals, Delete + Undo clip action, and OS-aware window-control padding.
- **Reframing & Performance:** Added `camera_path.py` (dead-zone + bidirectional Gaussian smoothing + shot-cut resets), `tracking.py` (`PersonTracker`, `SubjectSelector`, HOG wide-shot fallback), `reframe_render.py` (sub-pixel `warpAffine` with `stderr` pipe drain), `trim_silence.py` cut-and-join, `BatchedInferencePipeline` + `_MODEL_CACHE`, shared `float32` audio decoding, and `mlx-whisper` Apple Silicon routing.

### Fixed
- **Debug Video Leak:** Removed `_debug_asd.mp4` from user export folders; only written to a temp directory when `VVC_DEBUG_ASD=1` is set.
- **macOS `libavdevice` Conflict:** Enforced `opencv-python-headless` and added `tools/dedupe_macos_dylibs.py` to eliminate duplicate Objective-C class warnings between `cv2` and `av`.
- **Hardcoded OS Paths:** Replaced hardcoded `/opt/homebrew/bin`, `python-arm64`, and `/dev/dri/renderD128` assumptions with dynamic platform/render-node discovery and `libx264` fallback.

## [1.3.0] — 2026-11-30
### Added
- **Cross-platform installers (macOS, Windows, Linux):** Automated release pipeline (`.github/workflows/release.yml`) compiling the Python sidecar with Nuitka (`vvc-bridge`), bundling platform FFmpeg/ffprobe binaries, and packaging `vvc-1.3.0-macos-arm64.dmg` (`.zip`), `vvc-1.3.0-windows-x64.exe` (NSIS), and `vvc-1.3.0-linux-x64.AppImage` via `electron-builder`.
- **Cross-platform CI & E2E verification:** `.github/workflows/build.yml` runs sidecar self-test/handshake verification and the 17-spec Playwright Electron E2E suite on `macos-latest`, `windows-latest`, and `ubuntu-latest` (`xvfb-run`).

### Fixed
- **Windows Unicode & tool resolution:** Enforced UTF-8 stdio (`PYTHONIOENCODING=utf-8`, `PYTHONUTF8=1`, and stream `reconfigure`) between Electron and Python so Unicode file paths work on Windows; honored `VVC_FFMPEG` / `VVC_FFPROBE` in `vvc/platform_utils.py` `require_tools()` and `VVC_PYTHON` in `BridgeProcess`.
- **Bridge diagnostics & E2E stability:** Surfaced sidecar stderr/exit/non-JSON stdout in main-process logs, added `#chip-hw-encoder[data-state="ready"]` and `waitForBridgeReady` / `openSourceTab` helpers, and updated v1.3.0 visual regression baselines.

## [1.2.0] — 2026-11-28
### Added
- **Source → Paste link:** Download public videos from `http`/`https` links via `yt-dlp[default]` + FFmpeg, with offline quality re-selection, 4 format modes (`Compatible MOV`, `Editing MOV (ProRes)`, `Original streams (copy)`, `Original MKV (fastest)`), `Download and analyze` workflow chain, conflict resolution (`Replace`, `Keep both`, `Skip`, `Use existing file`), virtualized download history, and first-use notice.
- **Settings → Downloader:** Engine status (`yt-dlp`, `yt-dlp-ejs`, Deno JS runtime), user-initiated SHA-256 verified updates, revert to bundled, and engine restart.
- **Packaging:** Pinned Deno `v2.9.8` runtime bundling (`tools/fetch_jsruntime.py`), PyInstaller frozen bridge spec (`packaging/pyinstaller/vvc-bridge.spec`), `THIRD_PARTY_NOTICES.txt` generator, and `tools/audit_package.py`.
- **Standalone macOS `arm64` App (`vvc.app`):** Added `tools/build_release.py`, `tools/make_icons.ts`, `tools/fetch_ffmpeg.py` (static arm64 FFmpeg 9.1 + ffprobe), `bridge/frozen.py`, `models.status`/`models.ensure` first-run Whisper download, Electron fuses + inside-out signing/notarization hooks, and `docs/PACKAGING_MAC_ARM64.md`.
