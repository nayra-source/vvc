<p align="center">
  <img src="./assets/vvc-emblem.svg" alt="Viral Video Clipper logo" width="120">
</p>

<h1 align="center">Viral Video Clipper</h1>

<p align="center">
  <strong>Turn long videos into short, ready-to-post clips. Automatically, and entirely on your own computer.</strong>
</p>

<p align="center">
  <a href="#get-started">Get started</a> ·
  <a href="#option-b-run-from-source-macos-windows-linux">Run from source</a> ·
  <a href="#your-first-clip-in-5-steps">Quick start</a> ·
  <a href="#features">Features</a> ·
  <a href="#troubleshooting">Troubleshooting</a> ·
  <a href="#faq">FAQ</a>
</p>

---

Viral Video Clipper (VVC) listens to your video, watches it, and finds the moments most likely to hold an audience: strong openings, energetic delivery, visual action. It ranks them, lets you review and fine-tune each one, then exports them in the shape you need for TikTok, Reels or Shorts, with face-tracking crops and animated captions.

Everything runs **locally**. Your videos are never uploaded anywhere, and there is no account, subscription or tracking.

| | |
|---|---|
| **Works on** | macOS, Windows and Linux |
| **Ready-to-run app** | macOS (`.dmg`), Windows (`.exe` installer) and Linux (`.AppImage`) |
| **Run from source** | macOS, Windows and Linux, using the steps below |
| **Cost** | Free. No account or login |
| **Internet** | Only for the one-time speech model download and for **Paste link** downloads |

> [!IMPORTANT]
> **Please follow this README for setup and running.** The steps are in order, and each one has a quick check so you know it worked before moving on.

---

## Get started

Pick the path that fits you:

| You want... | Use |
|---|---|
| The quickest start, no terminal needed | [Option A: Download the app](#option-a-download-the-app) |
| To run from source or contribute | [Option B: Run from source](#option-b-run-from-source-macos-windows-linux) |

---

## Option A: Download the app

Nothing else to install. FFmpeg, Python, and everything the app needs is built into the installer.

Go to [**Releases**](https://github.com/nayra-source/vvc/releases/latest) and download the installer for your system:

| System | Download | Requirements |
|---|---|---|
| **macOS** (Apple Silicon) | `vvc-1.3.0-macos-arm64.dmg` | macOS 14 (Sonoma) or newer, Apple Silicon (M1–M4) |
| **Windows** | `vvc-1.3.0-windows-x64.exe` | Windows 10 or newer (64-bit) |
| **Linux** | `vvc-1.3.0-linux-x64.AppImage` | 64-bit distro with glibc 2.31+ (Ubuntu 20.04+, Fedora 33+, etc.) |

### macOS

1. Open the `.dmg` and drag **Viral Video Clipper** into your **Applications** folder.
2. Open it from **Applications**. The first time, macOS may say it cannot verify the app (see below).

<details>
<summary><strong>First launch: the "unidentified developer" warning</strong></summary>

This build is not yet notarized by Apple, so macOS asks you to confirm once. That is normal for independent software.

**On current macOS versions (recommended):**

1. Try to open the app once, then click **Done** (or **OK**) on the warning.
2. Open **System Settings → Privacy & Security**.
3. Scroll to the **Security** section and click **Open Anyway** next to *"vvc" was blocked*.
4. Confirm with your password or Touch ID, then click **Open**.

**On older macOS versions:** right-click the app in Applications, choose **Open**, then **Open** again.

You only need to do this once. After that the app opens normally.
</details>

### Windows

1. Run the downloaded `.exe` installer.
2. Follow the prompts — you can choose the install location, and it will create a **Desktop shortcut** and a **Start Menu entry** automatically.
3. Launch **Viral Video Clipper** from the Desktop or Start Menu.

> [!TIP]
> Windows SmartScreen may show a "Windows protected your PC" warning on first run. Click **More info** → **Run anyway**.

### Linux

1. Make the AppImage executable: `chmod +x vvc-*-linux-x64.AppImage`
2. Run it: `./vvc-*-linux-x64.AppImage`

> [!TIP]
> If you get a sandbox error, run with `--no-sandbox`: `./vvc-*-linux-x64.AppImage --no-sandbox`
> Missing libraries? Install: `sudo apt install libgtk-3-0 libnss3 libgbm1 libasound2`

---

## Option B: Run from source (macOS, Windows, Linux)

This path works on all three systems. You will install four tools, download the code, and start the app. Allow about 10 minutes, mostly waiting for downloads.

### Step 1: Install the tools

You need **Git**, **Python 3.10 to 3.12** (3.12 recommended), **Node.js 20 or newer**, and **FFmpeg** (with `ffprobe`).

| System | Command |
|---|---|
| **macOS** (with [Homebrew](https://brew.sh)) | `brew install git ffmpeg python@3.12 node` |
| **Windows** (PowerShell) | `winget install Git.Git Gyan.FFmpeg Python.Python.3.12 OpenJS.NodeJS.LTS` |
| **Ubuntu / Debian** | `sudo apt update && sudo apt install git ffmpeg python3 python3-venv python3-pip nodejs npm libgl1 libglib2.0-0` |
| **Fedora** | `sudo dnf install git python3 nodejs npm ffmpeg` (FFmpeg needs the [RPM Fusion](https://rpmfusion.org) repository) |
| **Arch** | `sudo pacman -S git ffmpeg python nodejs npm` |

> [!TIP]
> **Windows:** close and reopen PowerShell after installing, so the new tools are found.
> **Linux:** run `node --version`. If it is older than 20, install a current Node.js from [nodejs.org](https://nodejs.org) or with `nvm`.

**Check it worked.** All of these should print a version number:

```bash
git --version
python3 --version      # Windows: python --version
node --version
ffmpeg -version
ffprobe -version
```

### Step 2: Get the code

```bash
git clone https://github.com/nayra-source/vvc.git viral-video-clipper
cd viral-video-clipper
```

### Step 3: Set up the Python engine

Create the virtual environment **in the project folder and name it `.venv`**. The app looks for it there.

**macOS and Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

**Windows (PowerShell)**

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> [!NOTE]
> The first install downloads several AI libraries and can take a few minutes.
> On Windows, if PowerShell refuses to activate the environment, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then try again.

**Check it worked.** With the environment active, run:

```bash
python main.py --self-test
```

You should see the required checks pass. If one fails, the message says what is missing.

### Step 4: Build the app window

```bash
cd app
npm install
npm run build
```

> [!NOTE]
> `npm install` runs postinstall scripts for **electron** and **esbuild** (native binaries).
> This is pre-approved in `app/package.json` via the `allowScripts` field, so it works
> automatically with npm v10+ and Bun.
>
> **pnpm v10+ users:** pnpm ignores `allowScripts` and blocks postinstall scripts by default.
> If the install fails or the binaries are missing, run:
> ```bash
> pnpm approve-builds
> ```
> and approve **electron** and **esbuild** when prompted, then re-run `pnpm install`.

### Step 5: Launch

```bash
npx electron .
```

The Viral Video Clipper window opens. It starts the Python engine for you, so you do not run anything else.

> [!TIP]
> Run these as separate lines. In older Windows PowerShell, chaining commands with `&&` does not work.

### Next time you want to use it

You only need to launch it:

```bash
cd viral-video-clipper/app
npx electron .
```

### Updating to a newer version

```bash
cd viral-video-clipper
git pull
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cd app
npm install
npm run build
npx electron .
```

### Stuck during setup?

| Problem | Fix |
|---|---|
| `command not found` or `not recognized` | The tool is not installed or not on your `PATH`. Reinstall it, then reopen the terminal. |
| `python3: command not found` on Windows | Use `python` or `py -3.12` instead of `python3`. |
| Self-test says FFmpeg is missing | Install FFmpeg (Step 1) and reopen the terminal. Check with `ffmpeg -version`. |
| `pip install` fails on a very new Python | Use Python 3.12. Versions newer than 3.12 may not have all the packages yet. |
| The window opens but shows "Python not found" | Make sure the environment is called `.venv` and sits in the project folder (next to `app/`). |
| Linux: Electron says a library is missing | Install the usual desktop libraries: `sudo apt install libgtk-3-0 libnss3 libgbm1 libasound2` (on Ubuntu 24.04 use `libasound2t64`). |
| Linux: "SUID sandbox helper" error | Launch with `npx electron . --no-sandbox`. |
| `npm install` skips electron/esbuild postinstall scripts | You may be on pnpm v10+, which blocks lifecycle scripts. Run `pnpm approve-builds`, approve **electron** and **esbuild**, then `pnpm install` again. With npm this is handled automatically via `allowScripts` in `package.json`. |

---

## First analysis: one-time speech model download

The first time you analyze a video, the app downloads a speech-recognition model (about 140 MB for the default `base` model). You will see the progress in the window. This needs an internet connection **once**. After that, analysis works fully offline.

---

## Your first clip in 5 steps

The app follows a simple left-to-right workflow shown in the sidebar.

| Step | What you do |
|---|---|
| **1 · Source** | Click **Open file** (`Cmd/Ctrl+O`) and pick a video, or switch to **Paste link** and paste a public video URL. |
| **2 · Analyze** | Choose a clip length (for example 30–50 s) and how many clips you want, then click **Analyze**. |
| **3 · Review** | Preview each suggested clip, adjust its start and end, and approve the ones you like. |
| **4 · Export** | Choose a **folder to save into**, pick a format and shape (for example 9:16 vertical), turn on captions if you want them, and click **Export**. |

> [!TIP]
> VVC never picks an output folder for you. You choose where your clips go, so nothing ends up in a surprising place.

---

## Features

### Find the best moments automatically
- **Speech understanding.** Local transcription with word-level timing (`faster-whisper`), in many languages.
- **Hook scoring.** Rates strong openings, questions, power words, pacing and emotional intensity. Optionally add a local AI model through [Ollama](https://ollama.com) for deeper scoring. It is off by default and never required.
- **Audio energy.** Detects loudness changes, peaks and speaking pace.
- **Visual dynamics.** Detects scene cuts, motion and the presence of faces.
- **Clean boundaries.** Clips start and end on natural pauses and sentence endings, not mid-word.

The final score blends **text (40%)**, **audio (35%)** and **visual (25%)**, with a small bonus for clean start and end points. Overlapping candidates are removed so you get distinct clips.

### Review and fine-tune
- A ranked clip list with scores, search, filters and approve or reject toggles.
- A video preview with crop guides, rule-of-thirds and safe-zone overlays.
- A detail panel with the score breakdown, a clickable word-by-word transcript and precise start and end controls.

### Export for any platform
- **Shapes:** Original, 9:16 vertical (TikTok, Reels, Shorts), 4:5, 1:1 square, 16:9.
- **Fit modes:** crop to fill, fit with bars, or blurred background.
- **Face-aware framing:** the crop follows the speaker's face smoothly.
- **Animated captions:** karaoke-style word highlighting, burned into the video.
- **Formats:** MP4, MOV, MKV, AVI and WebM, in Balanced, High or Maximum quality, or a fast keyframe copy.
- **Hardware acceleration:** hardware video encoders (Apple VideoToolbox, NVIDIA NVENC, Intel QuickSync, AMD AMF and VAAPI) are detected automatically. If none is available, the app uses the CPU.

### Download a video from a link
**Source → Paste link** downloads a public video (powered by `yt-dlp`) at the quality you choose, up to 8K where available. You can download only, or **Download and analyze** in one click.

> [!IMPORTANT]
> Only download videos you own or have permission to use, and respect each website's terms. VVC works with public videos only. It does not use your browser cookies, bypass logins, or circumvent DRM.

---

## Keyboard shortcuts

Use `Cmd` on macOS and `Ctrl` on Windows and Linux.

| Shortcut | Action |
|---|---|
| `1` – `4` or `Cmd/Ctrl+1` – `4` | Go to Source, Analyze, Review, Export |
| `Cmd/Ctrl+K` | Command palette (search every action) |
| `Cmd/Ctrl+O` | Open a video file |
| `Cmd/Ctrl+Shift+D` | Paste link (download a video) |
| `Cmd/Ctrl+L` | Show or hide the activity log |
| `Space` | Play or pause the preview |
| `←` / `→` | Step one frame back or forward |
| `Shift+←` / `Shift+→` | Jump one second back or forward |
| `↑` / `↓` | Previous or next clip |
| `A` | Approve or reject the selected clip |
| `[` / `]` | Move the clip start by 0.25 s |
| `{` / `}` | Move the clip end by 0.25 s |
| `Esc` | Close a dialog or cancel the running task |

Single-key shortcuts are ignored while you are typing in a text field.

---

## Privacy and your data

- **Your videos stay on your computer.** Analysis, face tracking, captions and exports all run locally.
- **No account, no analytics, no telemetry.**
- **The only network use** is: the one-time speech model download, videos you choose to download with **Paste link**, and downloader updates that you start yourself in *Settings*.

Where the app keeps its files:

| What | macOS | Windows | Linux |
|---|---|---|---|
| Settings and download history | `~/Library/Application Support/ViralVideoClipper/` | `%APPDATA%\ViralVideoClipper\` | `~/.config/ViralVideoClipper/` |
| Analysis cache | `~/Library/Caches/ViralVideoClipper/` | `%LOCALAPPDATA%\ViralVideoClipper\cache\` | `~/.cache/ViralVideoClipper/` |
| Logs | `~/Library/Logs/ViralVideoClipper/` | `%LOCALAPPDATA%\ViralVideoClipper\logs\` | `~/.cache/ViralVideoClipper/logs/` |

### Uninstall

- **macOS app (Option A):** drag **Viral Video Clipper** (`vvc.app`) from Applications to the Trash.
- **Windows installer (Option A):** uninstall **Viral Video Clipper** from **Settings → Apps**.
- **Linux AppImage (Option A):** delete the `.AppImage` file.
- **Run from source (Option B):** delete the `viral-video-clipper` folder.

Your settings and downloaded models are kept in case you come back. To remove them too, delete the folders in the table above.

---

## Troubleshooting

| Problem | What to do |
|---|---|
| **macOS says the app can't be opened or can't be verified** | Use **System Settings → Privacy & Security → Open Anyway** ([details](#first-launch-the-unidentified-developer-warning)). |
| **The downloaded `.dmg` app won't start at all** | It needs an **Apple Silicon** Mac on **macOS 14 or newer**. On Intel Macs, use [Option B](#option-b-run-from-source-macos-windows-linux). |
| **Setup problems (Python, Node, FFmpeg, Electron)** | See [Stuck during setup?](#stuck-during-setup). |
| **Analysis seems stuck at the start** | On first use the speech model is downloading. Make sure you are online and watch the progress bar at the bottom. |
| **"No clips found"** | Lower the **minimum score** to `0`–`40`, or pick a wider clip-length range such as 15–30 s, then analyze or re-rank again. Check that the video has clear speech. |
| **Export button is disabled** | Choose an **output folder** first, and make sure at least one clip is approved. The reason is shown next to the button. |
| **Face tracking is off or the crop stays centered** | Face-aware framing only applies to **Crop to fill** with 9:16, 4:5 or 1:1. If few faces are found in the clip, a centered crop is used and the app tells you. |
| **"Fast copy" still re-encodes** | Cropping, blur and captions cannot be done without re-encoding. Plain trims use the fast copy. |
| **A link won't download** | Websites change often. Open **Settings & System Setup → Downloader** and click **Check for updates**. Private, members-only, age-restricted, live and DRM-protected videos can't be downloaded. |
| **Something else went wrong** | Open **Settings & System Setup → Run system check**, and look at the log folder listed above. Include it if you report an issue. |

---

## FAQ

**Is it really free and offline?**
Yes. There are no subscriptions, logins or cloud services. Internet is only needed for the one-time model download and for videos you download from links.

**Which systems does it support?**
macOS (Apple Silicon `.dmg`), Windows (64-bit `.exe` installer), and Linux (64-bit `.AppImage`) all have ready-to-run builds in [Option A](#option-a-download-the-app), or you can [run from source](#option-b-run-from-source-macos-windows-linux) on any of them (including Intel Macs).

**Do I need to install FFmpeg, Python or anything else?**
Not with the packaged installers (Option A): Python, FFmpeg, and all required libraries are bundled inside the app. When running from source (Option B), install the tools in Step 1.

**Is Ollama required?**
No. It is optional and off by default. The built-in scoring works without it.

**Why does speech recognition run on the CPU on my Apple Silicon Mac?**
The speech engine (CTranslate2) has no Apple GPU backend. It uses optimized multi-threaded CPU code instead. Video exports **do** use Apple's hardware encoder. On Windows and Linux, speech recognition uses an NVIDIA GPU when one is available.

**Why was my 4K download converted?**
Most 4K web videos use the VP9 or AV1 codecs, which QuickTime `.mov` files can't hold. **Compatible MOV** converts them to H.264 so they open everywhere. Choose **Original MKV (fastest)** to keep the download untouched.

---

<h2 id="for-developers">For developers</h2>

The rest of this document is for people who want to modify or package the app. If you just want to use it, you can stop here.

### Architecture at a glance

```
Electron + TypeScript UI  (app/)
        │  JSON-RPC over stdin/stdout
        ▼
Python sidecar            (bridge/)  →  AI, analysis and export engine  (vvc/)
                                           └── FFmpeg · faster-whisper · OpenCV
```

Electron starts and manages the Python sidecar automatically. You do not run them separately.

For UI development, run `npm run dev` in one terminal (rebuilds on change) and `npx electron .` in another, both inside `app/`.

### Build the macOS app

```bash
.venv/bin/python tools/build_release.py
```

This freezes the Python sidecar, bundles FFmpeg and the JavaScript runtime, packages the Electron app, signs it, and writes the `.dmg` and `.zip` to `releases/v1.3.0/macos-arm64/` together with checksums and licence notices.

- Build on an Apple Silicon Mac, with a Python 3.12 that targets macOS 14 or older.
- Without Apple Developer credentials the app is **ad-hoc signed**, and recipients see the first-launch warning described above.
- With credentials (`CSC_LINK`, `CSC_KEY_PASSWORD`, `APPLE_ID`, `APPLE_APP_SPECIFIC_PASSWORD`, `APPLE_TEAM_ID`) the build is signed with a Developer ID and notarized.
- Cross-platform installers for **macOS (`arm64`)**, **Windows (`x64`)**, and **Linux (`x64`)** are built automatically on `v*` tags by [`.github/workflows/release.yml`](.github/workflows/release.yml) using Nuitka + `electron-builder`.

See [`docs/PACKAGING_MAC_ARM64.md`](docs/PACKAGING_MAC_ARM64.md) and [`app/README.md`](app/README.md).

### Command-line tools

Run these with the virtual environment active (on Windows: `.venv\Scripts\activate`, then `python ...`).

```bash
python main.py --self-test              # check tools, encoders and dependencies
python main.py --probe video.mp4        # print video metadata as JSON
python main.py --cpu --log-level DEBUG  # force CPU, verbose logging
python main.py --reset-settings         # restore default settings
```

### Run the tests

```bash
# UI: types, lint, colour contrast, palette, end-to-end
cd app
npm run build
npm run typecheck
npm run lint
npm run check:contrast
npm run check:palette
npm run test:e2e

# Backend, downloader and bridge (from the project folder, environment active)
cd ..
python tests/smoke_test.py --quick
python tests/test_cli_flags.py
python tests/download/test_download_unit.py
python tests/download/test_download_e2e.py
python tests/download/test_download_robustness.py
python bridge/tests/test_pipe_eof.py
python bridge/tests/test_download_bridge.py
```

### Project structure

```
viral-video-clipper/
├── app/        Electron + TypeScript user interface
├── bridge/     JSON-RPC server that connects the UI to the Python engine
├── vvc/        Analysis, scoring, media and download engine (no UI code)
├── packaging/  Icons, PyInstaller spec, FFmpeg and JS-runtime manifests
├── tools/      Build, icon, notice and audit scripts
├── tests/      Backend and downloader tests
├── docs/       Architecture, contracts, design system, packaging notes
└── releases/   Built installers (git-ignored)
```

### More documentation

| Document | Contents |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Module layers and event flow |
| [`docs/CONTRACTS.md`](docs/CONTRACTS.md) | Public interfaces between modules |
| [`bridge/PROTOCOL.md`](bridge/PROTOCOL.md) | JSON-RPC methods and events |
| [`docs/DESIGN_SYSTEM.md`](docs/DESIGN_SYSTEM.md) | Colours, typography, components |
| [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) | Detailed symptom → cause → fix guide |
| [`CHANGELOG.md`](CHANGELOG.md) | Release history |

---

## Acknowledgements

Viral Video Clipper is built on excellent open-source projects, including [FFmpeg](https://ffmpeg.org), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [OpenCV](https://opencv.org), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [VADER](https://github.com/cjhutto/vaderSentiment), [Electron](https://www.electronjs.org) and the [Inter](https://rsms.me/inter/) and [JetBrains Mono](https://www.jetbrains.com/lp/mono/) typefaces. The full list of third-party licences ships with every release in `THIRD_PARTY_NOTICES.txt`.

## License

Proprietary Freeware License. Copyright © 2026 Aryan Singh. All rights reserved.

This software is free to download, install and run on personal and commercial devices, with no subscription, login or payment. Modification, reverse-engineering, decompilation, redistribution and derivative works are not permitted without written permission.

