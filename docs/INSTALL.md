# Installation & Runtime Notes

## System Requirements
- **FFmpeg & FFprobe** (required for video probing, clip export, and link download remux/transcode).
- **Internet connection**: Required **only** for:
  1. Downloading videos from links (**Source → Paste link**).
  2. First-time Whisper speech-model download from Hugging Face.
  3. User-initiated downloader engine (`yt-dlp`) updates in **Settings → Downloader**.
- All clip analysis, transcription, face tracking, reframing, and export run **100% offline** on your machine.

## Bundled Components
- **Deno JavaScript Runtime** (`v2.9.8`, MIT): Bundled in `Resources/bin/` and wired via `VVC_DENO` for 4K/8K link format extraction.
- **yt-dlp** & **yt-dlp-ejs**: Bundled in the Python sidecar, with user-initiated update/revert support.
- See `THIRD_PARTY_NOTICES.txt` in the application resources for full license attributions.
