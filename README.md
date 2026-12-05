<p align="center">
  <img src="./assets/vvc-emblem.svg" alt="Viral Video Clipper logo" width="120">
</p>

<h1 align="center">Viral Video Clipper (v1.3.1)</h1>

<p align="center">
  <strong>Turn long videos into short, ready-to-post vertical clips. Automatically, and entirely on your own computer.</strong>
</p>

<p align="center">
  <a href="#system-requirements">System Requirements</a> ·
  <a href="#install--run-on-each-os">Install & Run</a> ·
  <a href="#local-ai-setup-ollama--qwen-25">Ollama Setup</a> ·
  <a href="#upgrading--breaking-changes-v131">Upgrading</a> ·
  <a href="#how-the-automation-works">How it works</a> ·
  <a href="#build-from-source">Build from source</a> ·
  <a href="#troubleshooting">Troubleshooting</a>
</p>

---

Viral Video Clipper (VVC) watches and listens to your video, finds the strongest hooks and highlights, reframes the main speaker smoothly into `9:16` vertical format with word-highlighted captions, and exports ready-to-post clips locally on your machine.

Everything runs **100% locally**. Your videos are never uploaded anywhere, and there is no account, subscription, or telemetry.

| | |
|---|---|
| **Works on** | macOS (`arm64`), Windows (`x64`), and Linux (`x64`) |
| **Installers** | macOS (`.dmg` / `.zip`), Windows (`.exe` NSIS), Linux (`.AppImage`, `< 2 GB` with CPU-only PyTorch) |
| **Cost** | Free. No account or login |
| **Internet** | Needed once on first run if any runtime tool/model is downloaded, and for **Paste link** downloads; offline thereafter |

---

## System Requirements

| Component | Minimum | Recommended |
|---|---|---|
| **macOS** | macOS 14 Sonoma or later (`arm64` Apple Silicon; `x64` Intel via source build) | macOS 14+ on Apple Silicon (M1 / M2 / M3 / M4) |
| **Windows** | Windows 10 64-bit (`21H2+`, `x64`) | Windows 11 (`x64`) |
| **Linux** | Ubuntu 22.04+, Debian 12+, Fedora 38+, or equivalent 64-bit distro (`x86_64`, `glibc` 2.35+, FUSE2 for `.AppImage`) | Ubuntu 22.04 / 24.04 LTS (`x86_64`) |
| **Processor (CPU)** | 4-core 64-bit CPU | 6+ cores or Apple Silicon (faster local analysis & 1080p clip rendering) |
| **Memory (RAM)** | 8 GB RAM | 16 GB RAM (recommended when running local Whisper + Ollama together) |
| **Storage** | ~3 GB free space (app bundle, speech/vision models, and video cache) | 10 GB+ SSD free space (for 1080p / 4K source videos and exports) |
| **GPU (Optional)** | Not required — runs 100% on CPU | Apple Silicon Metal or NVIDIA/AMD GPU (hardware video encoding + faster optional Ollama) |

- **Internet & First-Time Setup:** Internet is required once on first launch only if any speech/vision model (~140–500 MB) needs to be downloaded, and whenever using **Paste link** downloads (`yt-dlp`). Local video analysis and exporting work **100% offline** afterward.
- **Optional Local AI:** [Ollama](#local-ai-setup-ollama--qwen-25) with `qwen2.5:3b` enables offline AI viral-hook scoring and local single-language caption translation.

---

## Install & Run on Each OS

### macOS (Apple Silicon)
1. **Download:** Grab `vvc-1.3.1-macos-arm64.dmg` (or `.zip`) from [**GitHub Releases**](https://github.com/nayra-source/vvc/releases/latest).
2. **Install & Launch:** Open the `.dmg` and drag **Viral Video Clipper** to **Applications**. Because this build is unsigned/ad-hoc signed, Gatekeeper blocks the first launch — click **Done**, open **System Settings → Privacy & Security**, and click **Open Anyway** once. First launch may take 1–3 minutes while macOS verifies the bundled engine; subsequent launches start in a few seconds.
3. **First-Run Auto-Setup:** VVC checks for FFmpeg, Deno, YuNet, Light-ASD, and Whisper `base` in your per-user app-data folder (`~/Library/Application Support/ViralVideoClipper`). Any missing component is downloaded automatically once with live MB/percentage progress; once finished, click **Close** on the completion card to continue. Subsequent runs work offline.
4. **Create Clips (3 Steps):**
   - **Step 1 — Add video:** Drag & drop a video file (`Cmd+O`), pick a recent video, or paste a public URL (`Cmd+Shift+D`). Link downloads preserve the creator's original audio track (avoiding auto-dubbed tracks), show live progress, and let you launch **Create Viral Clips** directly.
   - **Step 2 — Creating:** Preview caption styles and pick your caption language (**Auto-detect** default, plus **English**, **Hindi (Devanagari)**, **Hinglish (Roman)**, **Chinese**, **Japanese**, **Korean**), check the live **Ollama** status banner, and click **Create Clips**. VVC transcribes speech in that single language (or translates into it if needed), tracks speakers, and ranks moments. Bundled static **Noto Sans** fonts (SIL OFL 1.1) also support Latin, CJK (SC/TC/JP/KR), and 9 Indic scripts (Devanagari, Bengali, Gurmukhi, Gujarati, Oriya, Tamil, Telugu, Kannada, Malayalam) offline with matching preview and burned-in export typography.
   - **Step 3 — Export:** Play any clip inline inside its card (`Space` toggles play/pause), adjust **Trim**, fine-tune caption **Position** (Top / Middle / Bottom) and **Colors** (Text / Highlight) inline, **Delete** (+ **Undo**) unwanted clips, and click **Export N clips** (with burned-in `.ass` subtitles).
5. **Storage Locations:**
   - **Exports:** `~/Movies/Viral Clips` (or the folder you pick)
   - **App Data & Models:** `~/Library/Application Support/ViralVideoClipper/`
   - **Cache & Logs:** `~/Library/Caches/ViralVideoClipper/` and `~/Library/Logs/ViralVideoClipper/`
6. **Troubleshooting & Cache Reset:** If offline on first run, connect to the internet and click **Retry setup**. Use **Clear Cache** on the **Add video** screen to cleanly reset cached analyses, previews, and active session state without deleting downloaded AI models.

### Windows (64-bit)
1. **Download:** Grab `vvc-1.3.1-windows-x64.exe` from [**GitHub Releases**](https://github.com/nayra-source/vvc/releases/latest).
2. **Install & Launch:** Run the installer. Because the installer is unsigned, Windows SmartScreen may display *"Windows protected your PC"* — click **More info** → **Run anyway**. First launch may take a moment while Windows Defender scans the bundled engine.
3. **First-Run Auto-Setup:** Missing runtime tools or AI models are automatically downloaded into `%APPDATA%\ViralVideoClipper` on first use; subsequent runs work offline from cache.
4. **Create Clips (3 Steps):** Same 3-step workflow (`Ctrl+O` to open, `Ctrl+Shift+D` for link, `Space` to play/pause inline card previews, `Ctrl+1/2/3` to switch steps).
5. **Storage Locations:**
   - **Exports:** `%USERPROFILE%\Videos\Viral Clips` (`.mp4` default)
   - **App Data & Models:** `%APPDATA%\ViralVideoClipper\`
   - **Cache & Logs:** `%LOCALAPPDATA%\ViralVideoClipper\Cache\` and `%LOCALAPPDATA%\ViralVideoClipper\Logs\`
6. **Troubleshooting & Cache Reset:** If antivirus quarantines `vvc-bridge.exe` or downloaded binaries, allow-list `%APPDATA%\ViralVideoClipper`. To reset cache, delete `%LOCALAPPDATA%\ViralVideoClipper\Cache\`.

### Linux (`x64`)
1. **Download:** Grab `vvc-1.3.1-linux-x64.AppImage` from [**GitHub Releases**](https://github.com/nayra-source/vvc/releases/latest).
2. **Install & Launch:**
   ```bash
   chmod +x vvc-1.3.1-linux-x64.AppImage
   ./vvc-1.3.1-linux-x64.AppImage
   ```
   *(Pass `--no-sandbox` if your kernel restricts Electron's SUID sandbox. If FUSE2 / `libfuse2` is not installed, extract and run with `./vvc-1.3.1-linux-x64.AppImage --appimage-extract && ./squashfs-root/vvc --no-sandbox`.)*
3. **First-Run Auto-Setup:** Any missing tools/models are automatically downloaded into `~/.local/share/ViralVideoClipper` once; offline runs work from cache afterward.
4. **Create Clips (3 Steps):** Same 3-step workflow (`Ctrl+O`, `Ctrl+Shift+D`, `Space`, `Ctrl+1/2/3`).
5. **Storage Locations:**
   - **Exports:** `~/Videos/Viral Clips` (`.mp4` default)
   - **App Data & Models:** `~/.local/share/ViralVideoClipper/`
   - **Cache & Logs:** `~/.cache/ViralVideoClipper/` and `~/.local/state/ViralVideoClipper/`
6. **Troubleshooting & Cache Reset:** If no GPU/VA-API render node is available, VVC automatically falls back to software `libx264`. To reset cache, run `rm -rf ~/.cache/ViralVideoClipper`.

---

## Local AI Setup (Ollama + Qwen 2.5)

VVC works out of the box without Ollama using fast local heuristic scoring and automatic NLLB translation fallback. Installing **Ollama** with **Qwen 2.5 (`qwen2.5:3b`)** enables **100% offline local LLM hook scoring** and **local caption translation**.

VVC automatically checks `http://localhost:11434` and displays a live **Ollama is connected** / **Ollama is not connected** status banner on the **Creating** screen.

### macOS
1. Install Ollama via Homebrew or the official installer from [ollama.com](https://ollama.com):
   ```bash
   brew install ollama
   ```
2. Start the Ollama service (or open the Ollama desktop app):
   ```bash
   brew services start ollama
   # or run in foreground: ollama serve
   ```
3. Pull the default Qwen 2.5 model:
   ```bash
   ollama pull qwen2.5:3b
   ```

### Windows
1. Install Ollama via `winget` or the official Windows installer from [ollama.com](https://ollama.com):
   ```powershell
   winget install Ollama.Ollama
   ```
2. Launch **Ollama** from the Start Menu (it runs in the system tray), or start it manually in PowerShell:
   ```powershell
   ollama serve
   ```
3. Pull the default Qwen 2.5 model:
   ```powershell
   ollama pull qwen2.5:3b
   ```

### Linux
1. Install Ollama using the official install script:
   ```bash
   curl -fsSL https://ollama.com/install.sh | sh
   ```
2. Enable and start the systemd service (or run `ollama serve`):
   ```bash
   sudo systemctl enable --now ollama
   ```
3. Pull the default Qwen 2.5 model:
   ```bash
   ollama pull qwen2.5:3b
   ```

### Verify Ollama is Ready
Run these commands on any OS to confirm `qwen2.5:3b` is installed and the local server is responding:
```bash
ollama list
curl http://localhost:11434/api/tags
```

---

## Upgrading & Breaking Changes (v1.3.1)

- **`PIPELINE_VERSION` 4:** Analysis caches from `PIPELINE_VERSION` 4 (including older v4 caches with an extra `translations` field) continue loading cleanly; caches from older pipeline versions (< 4) are automatically invalidated on next save. Use **Clear Cache** on the **Add video** screen to wipe any orphaned `cache/analysis/translations/` files from earlier releases.
- **`ExportSettings.speaker_focus` (`bool = True`):** Smart Speaker Focus (Light-ASD active-speaker reframing) is enabled by default and can be toggled anytime on the Export screen.
- **Quit Confirmation & Clean Shutdown:** Closing the window or pressing `Cmd+Q` / `Ctrl+Q` prompts a native confirmation dialog so active downloads, analyses, or exports are never cancelled accidentally.
- **Legacy Tk GUI Removed from Dependencies:** `customtkinter` is omitted from `requirements.txt` and `pyproject.toml`; the Electron + TypeScript UI is the sole supported desktop frontend.

---

## Supported OS & Verification Matrix

| Platform | Architecture | Build & Unit Tests | Clean Auto-Provisioning (`smoke-clean`) | Hardware Encoder |
|---|---|---|---|---|
| **macOS** | `arm64` | Verified locally & via CI | Verified locally (`smoke_clean.py`) & via CI | `h264_videotoolbox` (local/CI `libx264` fallback) |
| **Windows** | `x64` | Verified via CI (`windows-latest`) | Verified via CI (`smoke-clean`) | `h264_nvenc` / `qsv` / `amf` (CI has no GPU; `libx264` verified) |
| **Linux** | `x64` | Verified via CI (`ubuntu-latest`) | Verified via CI (`smoke-clean`) | `h264_vaapi` / `nvenc` / `qsv` (CI has no GPU; `libx264` verified) |

---

## How the automation works

```mermaid
flowchart LR
    A["Add video (File or Link)"] --> B["Asset Provisioner + 16kHz WAV"]
    B --> C["Parallel Analysis"]
    C --> D["Speech: faster-whisper / mlx-whisper"]
    C --> E["Visual: YuNet / Haar + Tracker"]
    D --> F["Audio Energy & Silence Gaps"]
    E --> F
    F --> G["Blended Scoring + Adaptive Selection"]
    G --> H["Export: Light-ASD / Camera Path + Sub-pixel Warp + Captions"]
```

- **Zero-Download Asset Provisioner (`vvc/core/assets.py`):** Provisions `ffmpeg`, `ffprobe`, `deno`, YuNet ONNX, Light-ASD weights, and Whisper models into per-user app-data directories (`platformdirs`) using HTTPS-only pinned URLs, SHA-256 verification, Range resume, retries, and atomic renames. Gracefully degrades YuNet → Haar and Light-ASD → visual reframing with a visible UI notice if offline.
- **IPC Architecture:** Electron Main (`app/src/main/bridgeProcess.ts`) → Preload (`app/src/preload/preload.ts`) → JSON-RPC 2.0 stdio sidecar (`bridge/server.py` / PyInstaller `vvc-bridge`) → `vvc` Python engine.
- **OS Defaults:** `.mov` on macOS, `.mp4` on Windows and Linux.
- **Keyboard Shortcuts:** `Cmd/Ctrl+O` (Open video), `Cmd/Ctrl+Shift+D` (Paste link), `Cmd/Ctrl+1/2/3` (Switch step), `Space` (Play/Pause focused card preview), `Escape` (Cancel active task).

---

## Build from source

### Prerequisites
- **Git**, **Python 3.10–3.12** (3.12 recommended), **Node.js 20+**
- Optional (auto-provisioned at runtime if omitted): **FFmpeg** (`ffmpeg` + `ffprobe`)

### macOS / Linux
```bash
git clone https://github.com/nayra-source/vvc.git
cd vvc
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd app && npm ci && npm run build
npx electron dist/main/main.js
```

### Windows (PowerShell)
```powershell
git clone https://github.com/nayra-source/vvc.git
cd vvc
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd app; npm ci; npm run build
npx electron dist/main/main.js
```

### Run checks & tests
```bash
# Frontend
cd app
npm run typecheck && npm run lint && npm run build
npm run check:contrast && npm run check:palette
npm run test:e2e

# Backend (from repo root)
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m bridge.server --self-test
.venv/bin/python tools/smoke_clean.py --python .venv/bin/python
```

---

## Troubleshooting

- **Offline on first run:** Connect to the internet and click **Retry setup** on the *"First-time setup paused"* banner.
- **Low disk space:** Ensure at least 1 GB free in your user app-data/cache drive for model weights and temporary preview proxies.
- **No GPU / hardware encoder:** VVC automatically falls back to software `libx264` if `videotoolbox`, `nvenc`, `qsv`, `amf`, or `vaapi` fails.
- **Full guide:** See [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

---

## Documentation index

| Document | Contents |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Electron → Preload → JSON-RPC bridge → `vvc` engine |
| [`docs/CONTRACTS.md`](docs/CONTRACTS.md) | Public interfaces between modules |
| [`bridge/PROTOCOL.md`](bridge/PROTOCOL.md) | JSON-RPC methods and events |
| [`docs/DESIGN_SYSTEM.md`](docs/DESIGN_SYSTEM.md) | Design system tokens and components |
| [`docs/INSTALL.md`](docs/INSTALL.md) | Detailed installation notes |
| [`docs/PACKAGING_MAC_ARM64.md`](docs/PACKAGING_MAC_ARM64.md) | macOS `arm64` packaging & signing guide |
| [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) | Symptom → cause → fix guide |
| [`app/README.md`](app/README.md) | Electron app development notes |
| [`CHANGELOG.md`](CHANGELOG.md) | Release history |

## License

Proprietary Freeware License. Copyright © 2026 Aryan Singh. All rights reserved.
