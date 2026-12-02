# Cleanup, Optimization & README Report (`chore/cleanup-optimize-readme`)

## 1. Removed (Files, Images, Dependencies)
- **Legacy UI & Dead Code (committed in `d17d9fd` & `13d92b9`):**
  - Removed old 4-tab screens (`reviewScreen.ts`, `review/*`, `export/*`, `kitchenSink.ts`, `settingsScreen.ts`, `reviewModel.ts`), 24 unused `ui/*.ts` primitives, `app/src/renderer/icons/` (`paths.ts`, `sprite.ts`), `app/src/renderer/state/selectors.ts`, and `app/tools/icon-gallery.ts`.
  - Removed 15 outdated legacy Playwright E2E specs and replaced them with `boot.spec.ts`, `a11y.spec.ts`, and `full-flow.spec.ts`.
- **Unused Assets & Fonts (committed in `91cffe2` & `13d92b9`):**
  - Removed old screenshots (`docs/screenshots/*.png`), duplicate `_1` brand files, `JetBrainsMono-Variable.woff2` (~60 KB), and leftover purple SVG/gradient hexes (`assets/vvc-emblem.svg`, `tools/make_icons.ts`).
- **Dependencies:**
  - `npm ls --depth=0`: 0 conflicts; `npm audit --omit=dev`: **0 vulnerabilities**.
  - `pip check`: **No broken requirements found**.

## 2. Optimized (Before vs. After)
| Metric | Baseline (`10a9d72`) | Current (`chore/cleanup-optimize-readme`) | Notes |
|---|---|---|---|
| **Renderer bundle (`dist/renderer/main.js`)** | `50.9 KB` | `51.2 KB` | Minimal (`+0.3 KB` for media element release cleanup) |
| **App `dist/` size** | `2.3 MB` | `2.2 MB` | Reduced after removing `icon-gallery.js` & `JetBrainsMono` |
| **Transcription** | Sequential unbatched `WhisperModel`, reloaded per run, duplicate WAV decode | `_MODEL_CACHE`, `BatchedInferencePipeline`, shared `float32` audio, `mlx-whisper` on `darwin/arm64`, `cv2.setNumThreads(2)` | Eliminates model reload & duplicate WAV decode |
| **UI Media Memory** | `<video>` elements kept decoded buffers across screen switches | `releaseMediaElements()` pauses and clears `src` on switch/re-render | Prevents decoded video frame retention |
| **Export Pipe Reliability** | `reframe_render.py` buffered `enc.stderr` unread (could deadlock at 85% with captions) | Background `stderr` drain thread + `subtitles_filter(ass_path.name)` + live `on_frac` | Eliminates hang & updates progress smoothly |
| **CI Caching** | `npm` cached only | Added `cache: pip` in `.github/workflows/release.yml` | Speeds up 3-OS release builds |

## 3. Fixed (Bugs, Leaks & Reliability)
- **JSON-RPC stdout corruption (`bridge/server.py` & `bridgeProcess.ts`):** Redirected `sys.stdout = sys.stderr` at import time right after capturing `_PROTOCOL_OUT`, preventing library prints from triggering `stdout-nonjson` errors.
- **Export 85% hang (`vvc/media/reframe_render.py`, `vvc/media/export.py`):** Fixed `stderr=subprocess.PIPE` deadlock and relative `captions.ass` path handling.
- **0-clips infinite wait (`app/src/renderer/main.ts`):** Added guard to notify and return to `Add video` if analysis yields 0 clips.
- **Removed `icon-gallery.ts` build break (`app/esbuild.config.mjs`):** Removed deleted entrypoint so `npm run build` succeeds cleanly.

## 4. README & Docs Changes
- Rewrote `README.md` to match the real 3-screen UI (`Add video` → `Creating` → `Export`), added the **How the automation works** section with a Mermaid pipeline diagram, exact scoring weights (`0.40`/`0.35`/`0.25` + `0.08`), adaptive selection, `camera_path` + `warpAffine` reframing, `AnalysisCache` (`PIPELINE_VERSION=2`), and `.github/workflows/release.yml` details.
- Updated `CHANGELOG.md` with an `[Unreleased]` summary.

## 5. Needs Review
- **`AGENT_PROMPT.md`, `AGENT_PROMPT_PHASE2.md`, `UI_SPEC.md`, `reference/`:** Untracked planning/mockup files in repo root — kept untracked in case you want to archive or delete them manually before merging.
- **`vvc/gui/` (Tkinter legacy GUI):** Still in `vvc/gui/` (excluded from `vvc-bridge.spec` and Electron builds). Left untouched to avoid breaking `tests/test_phase5_export_gui.py` / `tests/test_review_workspace.py`.

## 6. Suggested Next Steps
1. Review and merge `chore/cleanup-optimize-readme` into `main`.
2. Tag `v1.3.1` (or `v1.4.0`) to trigger `.github/workflows/release.yml` and verify Windows (`.exe`) and Linux (`.AppImage`) installers in CI.
