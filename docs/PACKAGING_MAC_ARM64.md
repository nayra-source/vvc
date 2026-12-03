# macOS Apple Silicon (`arm64`) Packaging Plan — `vvc`

Target: standalone, downloadable `.dmg` and `.zip` for **macOS Apple Silicon (`arm64`) only** (`vvc.app`, user-visible name **Viral Video Clipper**), with zero external prerequisites (no Python, Node, Homebrew, FFmpeg, pip, or project checkout required on the recipient's Mac).

---

## 1. Minimum macOS Version (Derived from `LC_BUILD_VERSION`)

Measured via `otool -l <binary> | grep -A4 LC_BUILD_VERSION` on the actual binaries in the workspace:

| Component | Version | `minos` | `sdk` |
|---|---|---|---|
| Electron | `33.3.1` | `11.0` | `14.0` |
| Deno JS runtime | `2.9.8` (`darwin-arm64`) | `12.0` | `14.5` |
| `ctranslate2`, `tokenizers`, `PIL`, `Cryptodome`, `brotli`, `websockets`, `yaml`, `hf_xet` | `.venv` wheels | `11.0` | — |
| `google` (`protobuf 7.36.2`) | `.venv` wheel | `12.0` | — |
| `cv2` (`opencv-python-headless 4.14.0.94`) | `.venv` wheel | `13.0` | — |
| `av` (`19.0.2`), `numpy` (`2.5.5`), `onnxruntime` (`1.32.0`), `scipy` (`1.18.1`) | `.venv` wheels | **`14.0`** | — |
| Build Python (`python-build-standalone` `3.12.16`) | `build/python-arm64/` | `11.0` | `15.0` |

**Target minimum macOS:** **macOS 14.0 (Sonoma)** (`LSMinimumSystemVersion: 14.0`), set by the highest wheel floor (`av`, `numpy`, `onnxruntime`, `scipy` at `minos 14.0`) above Electron (`11.0`), `python-build-standalone` (`11.0`), and Deno (`12.0`). `tools/freeze_bridge.py` refuses any interpreter with `minos > 14.0` (e.g., Homebrew Python at `minos 27.0`), and `tools/build_release.py` scans every Mach-O in `vvc.app` at build time to enforce `max_minos <= 14.0`.

---

## 2. Runtime Inventory (Python Sidecar `vvc-bridge`)

All Python packages from `requirements.txt` and their transitive native/runtime dependencies in `.venv` (`arm64` only):

| Package | Version | Role | Native / Binary Notes | Measured Size (`.venv`) |
|---|---|---|---|---|
| `faster-whisper` | `1.2.1` | Speech transcription | Bundles Silero VAD `.onnx` assets | 1.5 MB |
| `ctranslate2` | `4.9.1` | Whisper inference engine | Native `.dylib` / `.so` (`arm64`) | 6.5 MB |
| `av` (PyAV) | `19.0.2` | Audio/video demux & decode for `faster-whisper` | Bundles FFmpeg `.dylib`s (`minos 14.0`) | 45 MB |
| `onnxruntime` | `1.32.0` | Silero VAD / ONNX runtime | Native `.dylib` / `.so` (`minos 14.0`) | 85 MB |
| `tokenizers` | `0.23.3` | Whisper tokenizer | Rust native `.so` | 9.6 MB |
| `huggingface_hub` | `2.4.0` | Whisper model download/cache | Pure Python + `hf-xet` (`1.8.0`), `filelock`, `fsspec`, `tqdm`, `PyYAML` | 7.2 MB |
| `opencv-python-headless` | `4.14.0.94` | Visual analysis, YuNet face detection, Haar fallback | Native `cv2.abi3.so` + bundled dylibs (`minos 13.0`) | 120 MB |
| `numpy` | `2.5.5` | Numerical arrays | Native `.so` (`minos 14.0`) | 34 MB |
| `scipy` | `1.18.1` | Signal/audio peak & DSP analysis | Native `.so` + `libscipy_openblas` (`minos 14.0`) | 98 MB |
| `vaderSentiment` | `3.3.2` | Sentiment scoring | Includes `vader_lexicon.txt` & `emoji_utf8_lexicon.txt` | 624 KB |
| `platformdirs` | `4.14.8` | OS config/cache/data/log paths (`ViralVideoClipper`) | Pure Python | < 200 KB |
| `requests` | `2.34.2` | HTTP client (Ollama, YuNet fallback) | + `urllib3`, `charset-normalizer`, `idna`, `certifi` | ~1 MB |
| `certifi` | `2026.11.20` | TLS root CA bundle | `cacert.pem` (required for frozen SSL) | 256 KB |
| `Pillow` | `12.3.0` | Image processing / thumbnails | Native `.so` + imaging dylibs | 14 MB |
| `yt-dlp[default]` | `2026.11.23` | Video downloader (`vvc/download/`) | Lazy extractors (`collect_submodules`); + `brotli`, `mutagen`, `pycryptodomex`, `websockets` | 24 MB |
| `yt-dlp-ejs` | `0.8.0` | YouTube JS challenge solver | Bundles JS challenge scripts (`collect_all`) | 188 KB |

- **Explicitly excluded from `vvc-bridge`:** `tkinter`, `customtkinter`, `darkdetect`, `matplotlib`, `pytest`, `IPython`, `pyright`, `ruff`, `vvc.gui`, and all `tests/` modules.
- **macOS `libavdevice` dedupe:** `tools/dedupe_macos_dylibs.py` deduplicates `cv2/.dylibs/libavdevice*.dylib` against `av/.dylibs/` to prevent Objective-C class collision warnings.

---

## 3. Data Files & Assets

| Asset | Source Path | Bundle Location | Size |
|---|---|---|---|
| YuNet ONNX face detector | `assets/face_detection_yunet_2023mar.onnx` | `Resources/assets/` (and PyInstaller `assets/`) | 228 KB |
| Silero VAD ONNX | `faster_whisper/assets/` | Inside `vvc-bridge` (`collect_all('faster_whisper')`) | Included in `faster_whisper` |
| VADER lexicon | `vaderSentiment/` | Inside `vvc-bridge` (`collect_all('vaderSentiment')`) | Included in `vaderSentiment` |
| `yt-dlp-ejs` JS scripts | `yt_dlp_ejs/` | Inside `vvc-bridge` (`collect_all('yt_dlp_ejs')`) | 188 KB |
| TLS CA bundle | `certifi/cacert.pem` | Inside `vvc-bridge` (`collect_all('certifi')`) | 256 KB |
| Caption font (if needed in Stage 3) | `packaging/fonts/` | `Resources/fonts/` | ~300 KB |
| Whisper `base` model | Downloaded on first use (`models.ensure`), or `--bundle-model base` | User `Application Support/ViralVideoClipper/models` (or `Resources/models/` if bundled) | ~140 MB (on-demand by default) |

---

## 4. External Binaries (`extraResources`)

| Binary | Source / Manifest | Bundle Path | Size (est.) |
|---|---|---|---|
| `ffmpeg` + `ffprobe` (static `arm64`, no `ffplay`) | `packaging/ffmpeg-manifest.json` (SHA-256 verified) | `Resources/bin/darwin-arm64/ffmpeg`, `ffprobe` | ~70–120 MB |
| `deno` (`v2.9.8`, `darwin-arm64`) | `packaging/jsruntime-manifest.json` (SHA-256 verified) | `Resources/bin/darwin-arm64/deno` | 77.7 MiB (81.5 MB) |

---

## 5. Estimated Bundle & Artifact Sizes

| Artifact | Estimated Size |
|---|---|
| Electron runtime (`Electron.app` `arm64`) | ~233 MB |
| Frozen `vvc-bridge` (one-folder) | ~480–580 MB |
| `ffmpeg` + `ffprobe` (static `arm64`) | ~80–120 MB |
| `deno` (`v2.9.8`) | 78 MiB |
| App JS/CSS (`app.asar`) + assets | ~5 MB |
| **Total unpacked `vvc.app`** | **~880 MB – 1.02 GB** |
| **Compressed `.dmg`** | **~360 – 450 MB** |
| **Compressed `.zip` (`ditto`)** | **~390 – 480 MB** |
| Optional `--bundle-model base` | + ~140 MB |

---

## 6. Key Risks & Mitigations

1. **FFmpeg GPL & Copyleft Obligations:**
   - Static FFmpeg builds with `libx264` (plus `mutagen` GPL-2.0-or-later in `yt-dlp[default]`) trigger GPL obligations.
   - **Mitigation:** Include `LICENSE.txt` and `THIRD_PARTY_NOTICES.txt` containing the exact FFmpeg `-buildconf`, component licenses, and a written source offer with upstream source URL + version. Flag all copyleft components for legal review.
2. **Gatekeeper on Unsigned / Ad-Hoc Builds:**
   - Apple Silicon requires every Mach-O binary to be signed; unsigned arm64 binaries are killed by `amfid`/kernel.
   - **Mitigation:** Sign inside-out with Developer ID + hardened runtime + notarization when `CSC_LINK` / `APPLE_ID` secrets are present; otherwise ad-hoc sign (`codesign --force -s -`) every nested Mach-O and `.app`, and clearly document the recipient's first-launch steps (Right-click → Open, or `xattr -dr com.apple.quarantine`).
3. **Hardened Runtime Entitlements for Frozen Python:**
   - PyInstaller-frozen Python + C extensions (`ctranslate2`, `onnxruntime`, `scipy`, `cv2`) require `com.apple.security.cs.allow-unsigned-executable-memory` and `com.apple.security.cs.disable-library-validation` under hardened runtime when Developer ID signed.
4. **Bundle Size:**
   - `cv2` (120 MB), `scipy` (98 MB), `onnxruntime` (85 MB), `av` (45 MB), `deno` (78 MiB), `ffmpeg`/`ffprobe` (~100 MB), and Electron (233 MB) bring the unpacked `.app` near ~1 GB.
   - **Mitigation:** Exclude `tkinter`/`customtkinter`/`matplotlib`/`pytest`/`vvc.gui`, omit `ffplay`, keep Whisper `base` model on-demand by default (`--bundle-model base` opt-in), and strip source/test/map files.
5. **macOS `userData` Path Preservation:**
   - Renaming the bundle to `vvc.app` while keeping `productName: Viral Video Clipper` must still resolve `userData` to `~/Library/Application Support/ViralVideoClipper` so existing `settings.json` / `app-config.json` files are preserved. Pin `app.setPath('userData', ...)` if needed and verify with an automated test.
