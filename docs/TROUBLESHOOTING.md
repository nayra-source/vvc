# Troubleshooting Guide

A symptom-cause-fix reference for common runtime, system, and media issues encountered in Viral Video Clipper (`vvc`).

---

## Index of Common Symptoms
1. [Cropping / Reframing Doesn't Apply](#1-cropping--reframing-doesnt-apply)
2. [Burn-in Captions Disabled or Missing](#2-burn-in-captions-disabled-or-missing)
3. [No Viral Clips Found During Analysis](#3-no-viral-clips-found-during-analysis)
4. [Whisper Transcription Fails or Runs Out of Memory](#4-whisper-transcription-fails-or-runs-out-of-memory)
5. [Ollama LLM Hook Scoring Connection Error](#5-ollama-llm-hook-scoring-connection-error)
6. [Exported Audio Out of Sync With Video](#6-exported-audio-out-of-sync-with-video)
7. [GUI Fails to Open in Headless / Remote Environments](#7-gui-fails-to-open-in-headless--remote-environments)
8. [FFmpeg or FFprobe Not Detected on Startup](#8-ffmpeg-or-ffprobe-not-detected-on-startup)
9. [Hardware Encoder Error / VideoToolbox Failure](#9-hardware-encoder-error--videotoolbox-failure)

---

### 1. Cropping / Reframing Doesn't Apply
- **Symptom**: Exported clip remains in source landscape dimensions (e.g., 1920×1080) despite intending vertical 9:16 export.
- **Cause**: The export aspect preset was left as `Original` or `fast_copy` mode bypassed re-encoding filters.
- **Fix**:
  1. In the **Export** workspace, select **9:16 Vertical**, **1:1 Square**, or **4:5 Vertical** under *Aspect Ratio*.
  2. Select your desired fit mode: `Crop to fill`, `Fit with bars`, or `Blur background`.
  3. Ensure *Face-Aware Framing* is enabled if you want automated camera panning centered on the speaker.
  4. Note that reframing automatically switches export mode from fast copy to precise re-encoding.

---

### 2. Burn-in Captions Disabled or Missing
- **Symptom**: Subtitles toggle is greyed out or exported video lacks burned captions.
- **Cause**:
  1. The installed FFmpeg binary lacks the `libass` subtitle renderer filter (`subtitles` filter).
  2. The source video has no dialogue or transcript generation was skipped / empty.
  3. Fast Copy mode was forced without re-encoding.
- **Fix**:
  1. Run `python main.py --self-test` to inspect the `libass (burn subtitles)` status.
  2. Install a full FFmpeg build with `libass` support:
     - macOS: `brew install ffmpeg`
     - Windows: `winget install Gyan.FFmpeg`
     - Linux: `sudo apt install ffmpeg libass-dev`
  3. In the Analyze workspace, verify transcription succeeded with visible words in the Review Inspector.

---

### 3. No Viral Clips Found During Analysis
- **Symptom**: Analysis finishes but displays "0 Clips Found" or empty candidate list.
- **Cause**:
  1. The `Minimum Viral Score` slider in the Analyze workspace is set higher than any detected segment (e.g. 85+ on calm dialogue).
  2. The clip duration bounds (e.g. 45–60s) do not match the speaker's sentence pauses.
  3. Video audio is silent or microphone volume was too low for speech recognition.
- **Fix**:
  1. Lower the *Minimum Score* threshold in Analyze settings to `40` or `50`.
  2. Select a broader length chip, such as `15–30` or `20–30`.
  3. Check the audio waveform in the Source workspace or verify volume level.

---

### 4. Whisper Transcription Fails or Runs Out of Memory
- **Symptom**: Error during transcription: `OutOfMemoryError` or `CUDA error: out of memory`.
- **Cause**: Large model (`medium` or `large-v3`) exceeds GPU VRAM capacity (e.g. 4GB or 6GB VRAM GPUs).
- **Fix**:
  1. In the Analyze settings card, select the `base` or `small` model chip.
  2. Force CPU transcription by launching the app with:
     ```bash
     python main.py --cpu
     ```
  3. On Apple Silicon (macOS), Whisper automatically runs on CPU using high-efficiency multi-threading via CTranslate2.

---

### 5. Ollama LLM Hook Scoring Connection Error
- **Symptom**: Hook scoring displays "Connection Failed" or times out when testing Ollama connection.
- **Cause**:
  1. The local Ollama service is not running.
  2. The specified model has not been downloaded to the local machine.
  3. Firewall or proxy blocking `http://localhost:11434`.
- **Fix**:
  1. Start the Ollama daemon:
     ```bash
     ollama serve
     ```
  2. Pull the desired model:
     ```bash
     ollama pull llama3:8b
     ```
  3. Test connectivity in your browser or terminal: `curl http://localhost:11434/api/tags`.
  4. If Ollama is unavailable, uncheck *Use Ollama LLM* to use the built-in heuristic/VADER rule engine.

---

### 6. Exported Audio Out of Sync With Video
- **Symptom**: Audio slowly drifts out of sync with speech in exported clips.
- **Cause**: Variable Frame Rate (VFR) media commonly captured by smartphones, webcams, or screen recorders (OBS).
- **Fix**:
  1. Always use **Precise Re-encode** mode (`fast_copy = False`) which includes `-af aresample=async=1:first_pts=0`.
  2. Avoid stream copy mode on VFR sources.

---

### 7. GUI Fails to Open in Headless / Remote Environments
- **Symptom**: `_tkinter.TclError: no display name and no $DISPLAY environment variable`.
- **Cause**: CustomTkinter requires an active X11 or Wayland window manager session.
- **Fix**:
  1. On headless Linux servers or CI containers, wrap execution with `xvfb-run`:
     ```bash
     xvfb-run -a python main.py
     ```
  2. For CLI-only inspection, use non-GUI flags:
     ```bash
     python main.py --self-test
     python main.py --probe path/to/video.mp4
     ```

---

### 8. FFmpeg or FFprobe Not Detected on Startup
- **Symptom**: Startup alert: `Required tool(s) ffmpeg, ffprobe not found on your system`.
- **Cause**: The binaries are installed in a directory not listed in the current shell environment `PATH`.
- **Fix**:
  1. Add the FFmpeg `bin` directory to your PATH environment variable.
  2. Alternatively, specify the explicit binary paths on launch:
     ```bash
     python main.py --ffmpeg /usr/local/bin/ffmpeg --ffprobe /usr/local/bin/ffprobe
     ```

---

### 9. Hardware Encoder Error / VideoToolbox Failure
- **Symptom**: Log shows: `Encoding failed with h264_videotoolbox. Retrying with software fallback...`.
- **Cause**: Hardware encoder hardware lock, incompatible color matrix, or unexpected container profile.
- **Fix**:
  - The engine handles this automatically! When a primary hardware encode fails, `vvc` catches the error and retries the clip with `libx264` software encoding and static framing.
  - To prevent hardware encoder selection entirely, uncheck *Hardware Accelerated Encoding* in Export settings.

---

### 10. Downloader Error Reference (`Source → Paste link`)

| Code | Cause | Fix |
| :--- | :--- | :--- |
| `invalid_url` | Non-`http`/`https` URL or local file path pasted as a link. | Paste a full `https://` link or use **Open file**. |
| `unsupported_site` | Site is not supported by the current `yt-dlp` extractors. | Verify the link or update the engine in **Settings → Downloader**. |
| `playlist` | URL points to a playlist rather than a single video. | Paste the URL of a single video. |
| `live_stream` | Live stream is currently running. | Wait until the broadcast ends, then download the VOD. |
| `not_started` | Upcoming premiere or scheduled stream has not started yet. | Wait until the video goes live and finishes. |
| `post_live_processing` | Finished live stream is still being processed by the site. | Wait a few minutes and retry. |
| `private_or_removed` | Video is private, deleted, or HTTP 404. | Confirm the video is public and accessible. |
| `auth_or_bot_check` | Site requires login, cookies, age verification, or bot check. | Public videos only; cookie bypass is not supported. |
| `geo_blocked` | Video is restricted in your region. | Not downloadable without regional access. |
| `drm_protected` | Stream is DRM-encrypted. | DRM-protected streams cannot be downloaded. |
| `no_internet` | Machine is offline or DNS/host unreachable. | Reconnect to the internet; local clipping stays offline. |
| `timeout` | Connection timed out or stream ended early. | Click **Retry**. |
| `rate_limited` | Site returned HTTP 429 (too many requests). | Wait and retry later. |
| `disk_full` | Destination drive lacks space for download + conversion. | Choose another folder with more free space. |
| `folder_not_writable` | Destination folder lacks write permission. | Choose a writable folder. |
| `ffmpeg_missing` | `ffmpeg` or `ffprobe` not found on PATH. | Install FFmpeg and verify in **Settings & System Setup**. |
| `encoder_missing` | Required FFmpeg encoder (`libx264` or `prores_ks`) is missing. | Install a full FFmpeg build. |
| `extractor_broken` | Site layout changed or returned HTTP 403. | Open **Settings → Downloader** and click **Check for updates**. |
| `js_runtime_missing` | Deno JS runtime not found; 4K/8K formats may be hidden. | Ensure Deno is installed or bundled. |
| `cancelled` | User cancelled the download or fetch. | Temporary files are cleaned up automatically. |
| `conversion_failed` | FFmpeg remux/transcode failed (even after software retry). | Try **Original MKV (fastest)** or inspect logs. |
| `verification_failed` | Output file failed `ffprobe` integrity/container check. | Retry the download. |
