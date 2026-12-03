<p align="center">
  <img src="./assets/vvc-emblem.svg" alt="Viral Video Clipper logo" width="120">
</p>

<h1 align="center">Viral Video Clipper (v1.3.1)</h1>

<p align="center">
  <strong>Turn long videos into short, ready-to-post vertical clips. Automatically, and entirely on your own computer.</strong>
</p>

<p align="center">
  <a href="#install--run-on-each-os">Install & Run</a> ·
  <a href="#upgrading--breaking-changes-v130">Upgrading</a> ·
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
| **Installers** | macOS (`.dmg` / `.zip`), Windows (`.exe` NSIS), Linux (`.AppImage`) |
| **Cost** | Free. No account or login |
| **Internet** | Needed once on first run if any runtime tool/model is downloaded, and for **Paste link** downloads; offline thereafter |

---

## Install & Run on Each OS

### macOS (Apple Silicon)
1. **Download:** Grab `vvc-1.3.1-macos-arm64.dmg` (or `.zip`) from [**GitHub Releases**](https://github.com/nayra-source/vvc/releases/latest).
2. **Install & Launch:** Open the `.dmg` and drag **Viral Video Clipper** to **Applications**. On first launch, unsigned/ad-hoc builds trigger Gatekeeper — open **System Settings → Privacy & Security** and click **Open Anyway** once.
3. **First-Run Auto-Setup:** VVC checks for FFmpeg, Deno, YuNet, Light-ASD, and Whisper `base` in your per-user app-data folder (`~/Library/Application Support/ViralVideoClipper`). Any missing component is downloaded automatically once with a *"Getting things ready…"* progress bar; subsequent runs work completely offline.
4. **Create Clips (3 Steps):**
   - **Step 1 — Add video:** Drag & drop a video file (`Cmd+O`), pick a recent video, or paste a public URL (`Cmd+Shift+D`). Click **Create my clips**.
   - **Step 2 — Creating:** Wait while VVC transcribes speech, tracks speakers, and ranks moments. It advances automatically at 100%.
   - **Step 3 — Export:** Play any clip inline directly inside its card (`Space` toggles play/pause; only one plays at a time), adjust **Trim**, click **Customize captions** for colors/position, **Delete** (+ **Undo**) unwanted clips, and click **Export N clips**.
5. **Storage Locations:**
   - **Exports:** `~/Movies/Viral Clips` (or the folder you pick)
   - **App Data & Models:** `~/Library/Application Support/ViralVideoClipper/`
   - **Cache & Logs:** `~/Library/Caches/ViralVideoClipper/` and `~/Library/Logs/ViralVideoClipper/`
6. **Troubleshooting & Cache Reset:** If offline on first run, connect to the internet and click **Retry setup**. To reset cached analyses/models, delete `~/Library/Caches/ViralVideoClipper/`.

### Windows (64-bit)
1. **Download:** Grab `vvc-1.3.1-windows-x64.exe` from [**GitHub Releases**](https://github.com/nayra-source/vvc/releases/latest).
2. **Install & Launch:** Run the installer. If Windows SmartScreen displays *"Windows protected your PC"*, click **More info** → **Run anyway**.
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
   *(Pass `--no-sandbox` if your kernel restricts Electron's SUID sandbox.)*
3. **First-Run Auto-Setup:** Any missing tools/models are automatically downloaded into `~/.local/share/ViralVideoClipper` once; offline runs work from cache afterward.
4. **Create Clips (3 Steps):** Same 3-step workflow (`Ctrl+O`, `Ctrl+Shift+D`, `Space`, `Ctrl+1/2/3`).
5. **Storage Locations:**
   - **Exports:** `~/Videos/Viral Clips` (`.mp4` default)
   - **App Data & Models:** `~/.local/share/ViralVideoClipper/`
   - **Cache & Logs:** `~/.cache/ViralVideoClipper/` and `~/.local/state/ViralVideoClipper/`
6. **Troubleshooting & Cache Reset:** If no GPU/VA-API render node is available, VVC automatically falls back to software `libx264`. To reset cache, run `rm -rf ~/.cache/ViralVideoClipper`.

---

## Upgrading & Breaking Changes (v1.3.1)

- **`PIPELINE_VERSION` 1 → 2:** Analysis caches created by v1.x are automatically invalidated and purged on next save. Previously analyzed videos show *"Re-analyzing (app updated)..."* on first run and will take full analysis time once.
- **`ExportSettings.speaker_focus` (`bool = True`):** Smart Speaker Focus (Light-ASD active-speaker reframing) is now enabled by default. Old saved settings files load safely with `speaker_focus = True`, and you can toggle it anytime on the Export screen.
- **Legacy Tk GUI Removed from Dependencies:** `customtkinter` has been removed from `requirements.txt` and `pyproject.toml`. The Electron + TypeScript UI is the sole supported desktop frontend.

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
