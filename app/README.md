# Viral Video Clipper — Electron Studio UI

Desktop application for **Viral Video Clipper (v1.3.1)** built with Electron, strict vanilla TypeScript, HTML, and CSS, communicating with the local Python `vvc` backend over newline-delimited JSON-RPC 2.0 (`bridge/server.py` / PyInstaller `vvc-bridge`).

## 3-Step Workflow

1. **Add video (`sourceScreen.ts`):** Drop zone, `Cmd/Ctrl+O` file picker, `Cmd/Ctrl+Shift+D` URL download modal, recent/analyzed videos, and first-run *"Getting things ready…"* asset provisioning banner (`assets.ensure`).
2. **Creating (`analyzeScreen.ts`):** Pre-analysis caption preset/language picker and organic progress screen with automatic transition to Export.
3. **Export (`exportScreen.ts`):** 2-column clip cards with inline 9:16 video preview players (one-at-a-time playback, scrubber, mute, `Space` toggle), **Trim**, **Customize captions** (`CaptionModal`), **Delete** (+ **Undo**), Smart Speaker Focus toggle, and batch export.

## Prerequisites (From Source)

- **Python 3.10–3.12** with the root project's `.venv` configured (`pip install -r requirements.txt`)
- **Node.js 20+** and `npm`
- **FFmpeg & FFprobe** (optional on `PATH`; auto-provisioned into per-user app-data on first run if absent)

## Development & Audits

```bash
cd app
npm ci
npm run build          # Bundle main, preload, renderer, and audit tools
npm run typecheck      # Strict TypeScript check (main + renderer)
npm run lint           # ESLint across src, tools, and tests
npm run check:contrast # WCAG AA contrast verification
npm run check:palette  # CSS palette token audit
npm run test:e2e       # Playwright Electron E2E suite
```

## Packaging

```bash
npm run package
```

Outputs installers/archives to `app/release/` via `electron-builder` (`.dmg`/`.zip` on macOS, `.exe` NSIS on Windows, `.AppImage` on Linux).
