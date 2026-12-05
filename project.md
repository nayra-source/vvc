# Viral Video Clipper (v1.3.1)

**Turn long videos into short, ready-to-post vertical clips — automatically, for free, and 100% on your own computer.** 🎬

| | |
|---|---|
| **Price** | Free (no account, no login, no subscription) |
| **Runs on** | Mac (Apple Silicon), Windows (64-bit), Linux (64-bit) |
| **Works offline** | Yes, after a one-time setup |
| **Download** | [**Get the latest version on GitHub Releases**](https://github.com/nayra-source/vvc/releases/latest) |

---

## What is Viral Video Clipper?

Making short clips from a long podcast, lecture, interview, or vlog usually takes hours of scrubbing through timelines — or paying a monthly subscription to upload your footage to someone else's servers.

Viral Video Clipper (VVC) does the heavy lifting right on your own computer. It listens to your video, spots the best moments and hooks, keeps the speaker centered in a vertical `9:16` frame, adds word-highlighted captions, and saves ready-to-post clips straight to your hard drive.

### Why people switch
- **Free, no subscription:** Download it once and clip as many videos as you want without monthly fees or export caps.
- **100% private:** Your videos never leave your computer. Nothing is uploaded to the cloud.
- **No account required:** Open the app and start clipping right away.
- **Works offline:** Once first-time setup finishes, you can clip and export on a plane, train, or anywhere without Wi-Fi.

---

## How it works in 3 steps

1. **Add video** (`Add video` tab)
   Drop a video file onto the window, pick from your recent videos, or paste a public video link (`Paste link`) to download it first.
   <!-- TODO: owner to fill — add screenshot or GIF of Step 1 (Add video) -->

2. **Create clips** (`Creating` tab)
   Choose your caption language (or leave **Auto-detect** on), click **Create Clips**, and let VVC do the work. It finds the strongest moments, tracks the active speaker, reframes to vertical `9:16`, and prepares word-by-word highlighted captions.
   <!-- TODO: owner to fill — add screenshot or GIF of Step 2 (Creating) -->

3. **Export** (`Export` tab)
   Preview any clip right inside its card (`Space` to play/pause), trim the start or end, change caption **Position** (Top / Middle / Bottom) and **Text / Highlight** colors, delete any clips you do not want (with Undo), and click **Export** to save your finished videos.
   <!-- TODO: owner to fill — add screenshot or GIF of Step 3 (Export) -->

---

## Setup

### 1. Install on your computer

Because the installers are currently unsigned, your computer will show a one-time security warning on first launch.

- **macOS (Apple Silicon — M1/M2/M3/M4):**
  Download `vvc-1.3.1-macos-arm64.dmg` (or `.zip`) from [**GitHub Releases**](https://github.com/nayra-source/vvc/releases/latest) and drag **Viral Video Clipper** into **Applications**. When Gatekeeper blocks the first open, click **Done**, open **System Settings → Privacy & Security**, and click **Open Anyway**. First launch can take 1–3 minutes while macOS verifies the app (you will see a *"First launch"* message); later launches open in a few seconds.
  <!-- TODO: owner to fill — exact macOS installer download size -->

- **Windows (64-bit):**
  Download `vvc-1.3.1-windows-x64.exe` from [**GitHub Releases**](https://github.com/nayra-source/vvc/releases/latest) and run it. If SmartScreen shows *"Windows protected your PC"*, click **More info** → **Run anyway**. First launch may take a moment while Windows Defender scans the app.
  <!-- TODO: owner to fill — exact Windows installer download size -->

- **Linux (64-bit AppImage):**
  Download `vvc-1.3.1-linux-x64.AppImage` from [**GitHub Releases**](https://github.com/nayra-source/vvc/releases/latest), make it executable, and run it:
  ```bash
  chmod +x vvc-1.3.1-linux-x64.AppImage
  ./vvc-1.3.1-linux-x64.AppImage
  ```
  *(If your system lacks FUSE2, extract and run with `--appimage-extract` and `--no-sandbox`.)*
  <!-- TODO: owner to fill — exact Linux AppImage download size -->

### 2. Automatic first-run setup

The first time you open VVC, it checks your app-data folder for any missing tools and downloads them automatically with a live progress bar (internet required once):
- **FFmpeg & ffprobe** (for reading and exporting video)
- **Deno** (for extracting public video links)
- **Speech & vision models** (Whisper `base` speech-to-text, YuNet face detection, and Light-ASD active-speaker detection)

Once this finishes, click **Close** — all video clipping, face tracking, captions, and exporting work **100% offline** afterward.

### 3. Optional local AI: Ollama

VVC works completely out of the box without Ollama. If you want even smarter hook scoring and local caption translation, you can install **Ollama** alongside VVC.

**Important:** VVC does **not** install Ollama for you. It simply checks `http://localhost:11434` in the background and shows **Ollama is connected** or **Ollama is not connected** on the **Creating** screen. Everything still works if it is not connected.

- **macOS:**
  ```bash
  brew install ollama
  brew services start ollama
  ollama pull qwen2.5:3b
  ```
- **Windows (PowerShell):**
  ```powershell
  winget install Ollama.Ollama
  ollama serve
  ollama pull qwen2.5:3b
  ```
- **Linux:**
  ```bash
  curl -fsSL https://ollama.com/install.sh | sh
  sudo systemctl enable --now ollama
  ollama pull qwen2.5:3b
  ```

To check that Ollama is ready on any OS:
```bash
ollama list
curl http://localhost:11434/api/tags
```

---

## System Requirements

| Component | Minimum | Recommended |
|---|---|---|
| **macOS** | macOS 14 Sonoma or later (Apple Silicon `arm64` only) | macOS 14+ on Apple Silicon (M1 / M2 / M3 / M4) |
| **Windows** | Windows 10 64-bit (`21H2+`, `x64`) | Windows 11 (`x64`) |
| **Linux** | Ubuntu 22.04+, Debian 12+, Fedora 38+, or equivalent 64-bit (`x86_64`) | Ubuntu 22.04 / 24.04 LTS (`x86_64`) |
| **Processor (CPU)** | 4-core 64-bit CPU | 6+ cores or Apple Silicon |
| **Memory (RAM)** | 8 GB RAM | 16 GB RAM (helpful if running Ollama too) |
| **Storage** | ~3 GB free space | 10 GB+ SSD free space (for 1080p/4K videos & exports) |
| **GPU** | Not required (runs on CPU) | Apple Silicon or NVIDIA/AMD GPU (faster exports) |
| **Internet** | Once for first-run setup (and for **Paste link**) | Offline for all local clipping and exporting |

---

## Languages

The caption language dropdown on the **Creating** screen defaults to **Auto-detect** and lets you choose:
- **English**
- **Hindi (Devanagari)**
- **Hinglish (Roman)**
- **Chinese**
- **Japanese**
- **Korean**

VVC bundles static **Noto Sans** fonts right inside the app so English, Hindi/Hinglish, Chinese (Simplified & Traditional), Japanese, and Korean captions look crisp and identical in both the live preview and the exported video — even offline.

---

## Privacy

- **No uploads:** Your videos and transcripts stay on your machine.
- **No account:** There is no sign-up, login, or cloud sync.
- **No telemetry:** VVC has zero analytics, tracking, or usage reporting.

---

## Where your files go

| OS | Exported Clips | App Data & Models | Cache & Logs |
|---|---|---|---|
| **macOS** | `~/Movies/Viral Clips` | `~/Library/Application Support/ViralVideoClipper/` | `~/Library/Caches/ViralVideoClipper/` & `~/Library/Logs/ViralVideoClipper/` |
| **Windows** | `%USERPROFILE%\Videos\Viral Clips` | `%APPDATA%\ViralVideoClipper\` | `%LOCALAPPDATA%\ViralVideoClipper\Cache\` & `Logs\` |
| **Linux** | `~/Videos/Viral Clips` | `~/.local/share/ViralVideoClipper/` | `~/.cache/ViralVideoClipper/` & `~/.local/state/ViralVideoClipper/` |

To free up space from old previews or analyses without deleting your downloaded AI models, click **Clear Cache** on the **Add video** screen.

---

## Honest limits

- **Speed depends on your computer:** Longer or 4K videos take more time on older CPUs.
- **No GPU needed:** Everything works on CPU, though a supported GPU speeds up exporting.
- **Intel Macs are not supported** by the macOS installer (Apple Silicon `arm64` only).
- **Link downloads:** Only use **Paste link** on public videos you have permission or rights to clip.
- **AI picks are starting points:** Review your clips on the **Export** screen — you can trim, adjust captions, or delete any clip before exporting.

---

## FAQ

- **What if I am offline during first-time setup?**
  Connect to the internet once and click **Retry setup** on the *"First-time setup paused"* banner. After setup finishes, you can work offline.
- **My antivirus flagged or quarantined a file on Windows.**
  Unsigned apps can trigger false positives. Allow-list `%APPDATA%\ViralVideoClipper` in Windows Security / your antivirus if needed.
- **Do I need a dedicated graphics card (GPU)?**
  No. If a hardware video encoder is unavailable or fails, VVC automatically falls back to CPU encoding (`libx264`).
- **Why did the first launch on macOS take a couple of minutes?**
  macOS Gatekeeper verifies the bundled engine the first time you open an unsigned app. Subsequent launches start in seconds.
- **What if the Creating screen says "Ollama is not connected"?**
  That just means Ollama is not running at `http://localhost:11434`. VVC still analyzes, scores, and clips your video automatically without it.
- **How do I reset cached data if something looks stuck?**
  Click **Clear Cache** on the **Add video** screen. It clears cached analyses and previews while keeping your downloaded AI models.
- **Where are my exported clips saved?**
  In `Movies/Viral Clips` (macOS) or `Videos/Viral Clips` (Windows/Linux), or whichever output folder you choose on the **Export** screen.

---

## Updates, uninstall & support

- **Updates:** Download the latest release from [**GitHub Releases**](https://github.com/nayra-source/vvc/releases/latest) and replace the app.
- **Uninstall:** Delete the app (from **Applications** on macOS, **Add or remove programs** on Windows, or delete the `.AppImage` on Linux) and remove the App Data and Cache folders listed in *Where your files go* above.
- **Support & Bug Reports:** <!-- TODO: owner to fill — add GitHub Issues URL or support contact email -->
- **License & Credits:** Proprietary Freeware License (Copyright © 2026 Aryan Singh; see `README.md`). Includes **Noto Sans** fonts under the SIL Open Font License 1.1 and other third-party components listed in [`THIRD_PARTY_NOTICES.txt`](THIRD_PARTY_NOTICES.txt).
