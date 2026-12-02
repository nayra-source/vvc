<p align="center">
  <img src="./assets/vvc-emblem.svg" alt="Viral Video Clipper logo" width="120">
</p>

<h1 align="center">Viral Video Clipper</h1>

<p align="center">
  <strong>Turn long videos into short, ready-to-post vertical clips. Automatically, and entirely on your own computer.</strong>
</p>

<p align="center">
  <a href="#get-started">Get started</a> ·
  <a href="#quick-start-add-video--creating--export">Quick start</a> ·
  <a href="#how-the-automation-works">How it works</a> ·
  <a href="#troubleshooting">Troubleshooting</a> ·
  <a href="#for-developers">For developers</a>
</p>

---

Viral Video Clipper (VVC) watches and listens to your video, finds the strongest hooks and highlights, reframes the main speaker smoothly into `9:16` vertical format with word-highlighted captions, and exports ready-to-post clips locally on your machine.

Everything runs **100% locally**. Your videos are never uploaded anywhere, and there is no account, subscription, or telemetry.

| | |
|---|---|
| **Works on** | macOS (`arm64`), Windows (`x64`), and Linux (`x64`) |
| **Ready-to-run app** | macOS (`.dmg` / `.zip`), Windows (`.exe` NSIS), Linux (`.AppImage`) |
| **Run from source** | macOS, Windows, and Linux |
| **Cost** | Free. No account or login |
| **Internet** | Only needed for **Paste link** downloads (models & tools are bundled) |

---

## Get started

| You want... | Use |
|---|---|
| The quickest start, no terminal needed | [Option A: Download the app](#option-a-download-the-app) |
| To run from source or contribute | [Option B: Run from source (macOS, Windows, Linux)](#option-b-run-from-source-macos-windows-linux) |

### Option A: Download the app

Nothing else to install — Python, FFmpeg, Deno, YuNet (`.onnx`), and the Whisper `base` speech model are bundled in the installer.

Download the latest release from [**Releases**](https://github.com/nayra-source/vvc/releases/latest):

| System | Installer | Requirements |
|---|---|---|
| **macOS** (Apple Silicon) | `vvc-1.3.0-macos-arm64.dmg` | macOS 14 (Sonoma) or newer, Apple Silicon (M1–M4) |
| **Windows** | `vvc-1.3.0-windows-x64.exe` | Windows 10 or newer (64-bit) |
| **Linux** | `vvc-1.3.0-linux-x64.AppImage` | 64-bit distro with glibc 2.31+ (Ubuntu 20.04+, Fedora 33+, etc.) |

<details>
<summary><strong>First-launch OS notes (macOS Gatekeeper, Windows SmartScreen, Linux AppImage)</strong></summary>

- **macOS:** Unsigned/ad-hoc builds trigger a Gatekeeper notice on first launch. Open **System Settings → Privacy & Security** and click **Open Anyway** once.
- **Windows:** SmartScreen may show *"Windows protected your PC"*. Click **More info** → **Run anyway**.
- **Linux:** Run `chmod +x vvc-*-linux-x64.AppImage && ./vvc-*-linux-x64.AppImage` (pass `--no-sandbox` if your kernel restricts Electron's SUID sandbox).

</details>

### Option B: Run from source (macOS, Windows, Linux)

#### 1. Install prerequisites

You need **Git**, **Python 3.10–3.12** (3.12 recommended), **Node.js 20+**, and **FFmpeg** (`ffmpeg` + `ffprobe`).

| System | Command |
|---|---|
| **macOS** (Homebrew) | `brew install git ffmpeg python@3.12 node` |
| **Windows** (PowerShell) | `winget install Git.Git Gyan.FFmpeg Python.Python.3.12 OpenJS.NodeJS.LTS` |
| **Ubuntu / Debian** | `sudo apt update && sudo apt install git ffmpeg python3 python3-venv python3-pip nodejs npm libgl1 libglib2.0-0` |

#### 2. Clone and install dependencies

```bash
git clone https://github.com/nayra-source/vvc.git
cd vvc

# Python environment
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Electron + TypeScript UI
cd app
npm install
npm run build
```

#### 3. Check it worked & launch

```bash
# From repo root (with .venv active)
python main.py --self-test

# Launch the desktop app
cd app && npx electron dist/main/main.js
```

---

## Quick start (`Add video` → `Creating` → `Export`)

1. **Add video:** Drag and drop a video file (`.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`, etc.), click the drop zone to browse (`Cmd/Ctrl+O`), pick from **Recent videos**, or paste a public URL and click **Download** (choose quality and save location). Click **Create my clips**.
2. **Creating:** VVC automatically transcribes speech, tracks faces/people, scores candidate moments, and selects the best clips. When progress reaches `100%`, it advances automatically after a short pause.
3. **Export:** Preview each clip in the phone frame (`Space` to play/pause), toggle selection checkboxes, adjust start/end times with **Trim**, remove unwanted clips with **Delete** (+ **Undo**), or click **Customize captions** to change position and colors. Click **Download N clips** to save directly to your `Viral Clips` folder (`~/Movies/Viral Clips` on macOS, `Videos\Viral Clips` on Windows, `~/Videos/Viral Clips` on Linux).

---

## Features

- **Zero-config smart clip selection:** Automatically chooses clip count and natural sentence-aligned lengths (typically 15–60s) based on video duration and score distribution.
- **Automatic vertical reframing:** Tracks speakers across frames, holds steady during still moments, pans smoothly without jitter, resets cleanly on shot cuts and speaker switches, and crops with sub-pixel precision (`cv2.warpAffine`).
- **Word-highlighted captions:** Burns clean white captions with yellow active-word highlights by default, with a live **Customize captions** preview dialog.
- **Cut-and-join:** Automatically trims long silent gaps (`>= 1.5s`) between words inside a clip while keeping audio and video synchronized.
- **OS-aware high-quality export:** Exports `.mov` on macOS and `.mp4` on Windows/Linux using hardware acceleration (`h264_videotoolbox`, `h264_nvenc`, `h264_qsv`, `h264_amf`, `h264_vaapi`) with automatic `libx264` fallback.
- **Optional local AI (Ollama):** Automatically uses an installed local Ollama model if running on `localhost:11434`, and silently falls back to heuristic scoring if unavailable.

---

## How the automation works

```mermaid
flowchart LR
    A["Add video (File or Link)"] --> B["yt-dlp + FFmpeg 16kHz WAV"]
    B --> C["Parallel Analysis"]
    C --> D["Speech: faster-whisper / mlx-whisper"]
    C --> E["Visual: YuNet + HOG + Tracker"]
    D --> F["Audio Energy & Silence Gaps"]
    E --> F
    F --> G["Blended Scoring + Adaptive Selection"]
    G --> H["Export: Camera Path + Sub-pixel Warp + Captions"]
```

### 1. Speech & Visual Analysis
- **Audio & Speech:** FFmpeg extracts a 16 kHz mono WAV once; `load_wav_mono` decodes it into a shared `float32` array passed to both transcription and audio energy analysis. On Apple Silicon (`darwin/arm64`), `MlxWhisperTranscriber` runs on Metal GPU/ANE when `mlx-whisper` is installed; on Windows, Linux, and Intel Macs (and as fallback), `FasterWhisperTranscriber` uses `BatchedInferencePipeline` (`cuda` `float16` or CPU `int8` with thread budgeting) and a process-level `_MODEL_CACHE`.
- **Visual Tracking (`analyze_visual`):** Samples downscaled `640px` frames every 2–3 frames (`~10 Hz`), detects faces and 5-point landmarks via OpenCV **YuNet** (falling back to Haar cascade or built-in **HOG** person detection on wide shots), tracks IDs across frames with `PersonTracker`, and picks the active subject via `SubjectSelector` (1.5s minimum dwell, 0.5s confirmation, hard-cut reset on distant speaker switches).

### 2. Scoring & Adaptive Clip Selection
Each sentence-aligned candidate (`vvc/analysis/candidates.py`) is scored (`vvc/analysis/scoring.py`) using constants in `vvc/config.py`:
- **Text / Hook (`WEIGHT_TEXT = 0.40`):** Opening hook strength, power words, questions, VADER sentiment, and speaking pace (WPM) — optionally blended with local Ollama LLM rating if Ollama is running.
- **Audio (`WEIGHT_AUDIO = 0.35`):** RMS energy dynamics, loudness spikes, and spectral-flux onset.
- **Visual (`WEIGHT_VISUAL = 0.25`):** Motion intensity and face presence.
- **Boundary Bonus (`BOUNDARY_BONUS = 0.08`):** Rewards clean sentence/pause starts and ends.

`select_adaptive_clips()` applies non-maximum suppression (`max_overlap = 0.25`), caps count by video length, and filters with an adaptive score floor (`max(25, 0.65 * best_score)`), always returning at least 1 clip when candidates exist.

### 3. Camera Path Planning & Sub-Pixel Export
- **Camera Path (`vvc/media/camera_path.py`):** Per shot (resetting at scene cuts, speaker-switch cuts, and `trim_silence.py` join points), `plan_path()` interpolates short gaps, applies a dead zone (`dz_frac = 0.06`), smooths pan (`sigma_s = 0.45s`) and zoom (`2×` slower, `z_max = 1.6`), and keeps eyes in the upper third (`cy + 0.10 * ch`) within source bounds.
- **Sub-Pixel Rendering (`vvc/media/reframe_render.py`):** Streams constant-rate frames from FFmpeg, applies `cv2.warpAffine(..., INTER_CUBIC)` for shimmer-free sub-pixel crops, burns `.ass` captions (`libass`) when available, and pipes to the best hardware encoder (or `libx264` fallback).
- **Caching (`vvc/core/cache.py`):** `AnalysisCache` (`PIPELINE_VERSION = 2`) caches transcripts, audio features, visual tracks, and cuts by `(resolved_path, size, mtime_ns, whisper_model, language)`. Re-opening the same video skips expensive analysis automatically.

### 4. Under the Hood & Release Automation
- **IPC:** Electron Main (`app/src/main/bridgeProcess.ts`) manages the Python sidecar (`bridge/server.py` / `vvc-bridge`) over newline-delimited JSON-RPC 2.0 on `stdin`/`stdout` (with `sys.stdout` redirected to `sys.stderr` so library logs never corrupt protocol messages).
- **Releases:** Pushing a `v*` tag triggers [`.github/workflows/release.yml`](.github/workflows/release.yml) on `macos-latest` (`arm64`), `windows-latest` (`x64`), and `ubuntu-22.04` (`x64`) — compiling `vvc-bridge` with **Nuitka**, bundling FFmpeg, Deno, YuNet `.onnx`, and Whisper `base`, and packaging installers via `electron-builder`.
- **Known Limits:** Public URLs only (no login cookies or DRM bypass). Windows and Linux packaged installers are built via CI and have not been runtime-tested on local Windows/Linux hardware in this environment.

---

## Keyboard shortcuts

| Shortcut | Action | Screen |
|---|---|---|
| `Cmd+O` (macOS) / `Ctrl+O` (Windows/Linux) | Open local video file | Add video |
| `Enter` | Open Download dialog for pasted URL | Add video |
| `Space` | Play / Pause clip preview | Export |
| `Escape` | Cancel active download, analysis, or export | Any |

---

## Privacy, data & uninstall

- **App data & cache:** Stored locally in your OS standard user config/cache/log directories (`platformdirs` `ViralVideoClipper`, e.g., `~/Library/Application Support/ViralVideoClipper` and `~/Library/Caches/ViralVideoClipper` on macOS).
- **Uninstall:** Delete the app (`.app` / Windows uninstaller / `.AppImage`) and optionally remove the `ViralVideoClipper` config/cache folders.

---

## Troubleshooting

- **Missing FFmpeg or Python errors:** Run `python main.py --self-test` from source to inspect detected binaries and packages.
- **Video download fails:** Only public, non-DRM URLs are supported. Verify your network connection and click **Retry** in the Download dialog.
- **Full guide:** See [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

---

## For developers

### Run all checks & tests

```bash
# Frontend: build, types, lint, contrast, palette, E2E
cd app
npm run build
npm run typecheck
npm run lint
npm run check:contrast
npm run check:palette
npm run test:e2e

# Backend & Bridge (from repo root with .venv active)
cd ..
python -m unittest discover -s tests -p "test_*.py" -q
python -m unittest discover -s bridge/tests -q
PYTHONPATH=. python -u bridge/server.py --self-test
```

### Build releases locally (macOS `arm64`)

```bash
.venv/bin/python tools/build_release.py
```

### Project structure

```text
viral-video-clipper/
├── app/         Electron + TypeScript UI (dist/, src/, tests/e2e/, assets/)
├── bridge/      JSON-RPC stdio server connecting UI to Python
├── vvc/         Analysis, scoring, tracking, reframing, export, download engine
├── assets/      Shared brand logo (vvc-emblem.svg/.png/.ico/.icns) & YuNet .onnx
├── packaging/   Installer icons, PyInstaller spec (vvc-bridge.spec), tool manifests
├── tools/       Release builder, icon generator, FFmpeg/Deno/model fetchers, audits
├── tests/       Python unit, contract, reframing, and download tests
├── docs/        Architecture, contracts, design system, baseline, troubleshooting
└── releases/    Built installers (git-ignored)
```

### Documentation index

| Document | Contents |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Module layers and event flow |
| [`docs/CONTRACTS.md`](docs/CONTRACTS.md) | Public interfaces between modules |
| [`bridge/PROTOCOL.md`](bridge/PROTOCOL.md) | JSON-RPC methods and events |
| [`docs/DESIGN_SYSTEM.md`](docs/DESIGN_SYSTEM.md) | Design system notes |
| [`docs/PACKAGING_MAC_ARM64.md`](docs/PACKAGING_MAC_ARM64.md) | macOS `arm64` packaging & signing guide |
| [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) | Symptom → cause → fix guide |
| [`app/README.md`](app/README.md) | Electron app development notes |
| [`CHANGELOG.md`](CHANGELOG.md) | Release history |

---

## Acknowledgements

Built with [FFmpeg](https://ffmpeg.org), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [mlx-whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper), [OpenCV](https://opencv.org), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [VADER](https://github.com/cjhutto/vaderSentiment), [Electron](https://www.electronjs.org), and the [Inter](https://rsms.me/inter/) typeface. Third-party notices ship in `THIRD_PARTY_NOTICES.txt`.

## License

Proprietary Freeware License. Copyright © 2026 Aryan Singh. All rights reserved.

This software is free to download, install and run on personal and commercial devices, with no subscription, login or payment. Modification, reverse-engineering, decompilation, redistribution and derivative works are not permitted without written permission.
