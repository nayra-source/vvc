# Legal Review: Copyleft Components in `vvc` (`macos-arm64`)

> **Disclaimer:** This summary is for legal counsel review and is not legal advice.

Viral Video Clipper's main application code is distributed under a proprietary freeware license ([LICENSE.txt](../LICENSE.txt)). Two bundled third-party components carry **GPL** copyleft licenses and require review before public distribution:

| Component | Version | License | How Bundled | Where Source Is Offered |
|---|---|---|---|---|
| **FFmpeg & ffprobe** (includes `libx264`) | `9.1` (`1795207104_9.1`) | **GPL-3.0-or-later** | **Separate standalone executables** (`Contents/Resources/bin/darwin-arm64/ffmpeg`, `ffprobe`), invoked as subprocesses via CLI/pipes; **not** linked into Electron or Python binaries. | Upstream source archive (`https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz`), exact `-buildconf` flags, and written 3-year source offer included in `THIRD_PARTY_NOTICES.txt` (both inside `Contents/Resources/` and in the release folder). |
| **mutagen** (transitive optional dependency of `yt-dlp[default]`) | `1.48.1` | **GPL-2.0-or-later** | **Imported Python package** frozen inside the `vvc-bridge` PyInstaller sidecar (`Contents/Resources/vvc-bridge/`), invoked by `vvc-bridge` for audio metadata tagging in downloads. | PyPI / upstream source (`https://github.com/quodlibet/mutagen`) listed in `THIRD_PARTY_NOTICES.txt`. |

## Key Questions for Counsel
1. **FFmpeg (`GPL-3.0-or-later`):** Confirm that invoking `ffmpeg`/`ffprobe` strictly as separate CLI subprocesses with `THIRD_PARTY_NOTICES.txt` (including `-buildconf` + written source offer) satisfies GPL-3.0 aggregate/distribution requirements alongside a proprietary Electron app.
2. **`mutagen` (`GPL-2.0-or-later`):** Because `mutagen` is imported in-process inside the `vvc-bridge` Python binary, confirm whether it should be removed/replaced (e.g., installing `yt-dlp` without `mutagen` or isolating it) or whether `vvc-bridge` requires GPL-2.0-or-later source availability.
