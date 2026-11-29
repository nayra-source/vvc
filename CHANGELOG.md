# Changelog

## [1.2.0] — 2026-11-28
### Added
- **Source → Paste link:** Download public videos from `http`/`https` links via `yt-dlp[default]` + FFmpeg, with offline quality re-selection, 4 format modes (`Compatible MOV`, `Editing MOV (ProRes)`, `Original streams (copy)`, `Original MKV (fastest)`), `Download and analyze` workflow chain, conflict resolution (`Replace`, `Keep both`, `Skip`, `Use existing file`), virtualized download history, and first-use notice.
- **Settings → Downloader:** Engine status (`yt-dlp`, `yt-dlp-ejs`, Deno JS runtime), user-initiated SHA-256 verified updates, revert to bundled, and engine restart.
- **Packaging:** Pinned Deno `v2.9.8` runtime bundling (`tools/fetch_jsruntime.py`), PyInstaller frozen bridge spec (`packaging/pyinstaller/vvc-bridge.spec`), `THIRD_PARTY_NOTICES.txt` generator, and `tools/audit_package.py`.
- **Standalone macOS `arm64` App (`vvc.app`):** Added `tools/build_release.py`, `tools/make_icons.ts`, `tools/fetch_ffmpeg.py` (static arm64 FFmpeg 9.1 + ffprobe), `bridge/frozen.py`, `models.status`/`models.ensure` first-run Whisper download, Electron fuses + inside-out signing/notarization hooks, and `docs/PACKAGING_MAC_ARM64.md`.
