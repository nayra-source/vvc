# Viral Video Clipper — Electron Studio UI

Desktop application for **Viral Video Clipper** built with Electron, strict vanilla TypeScript, HTML, and CSS, communicating with the local Python `vvc` backend over newline-delimited JSON-RPC 2.0 (`bridge/server.py`).

## Prerequisites

- **Python 3.10+** with the root project's `.venv` configured (`pip install -r requirements.txt`)
- **FFmpeg & FFprobe** on `PATH`
- **Node.js 20+** and `npm`

## Development

```bash
cd app
npm install
npm run dev
```

In a separate terminal (or via `npm run build && npx electron .`):
```bash
npm run build
npx electron .
```

## Build, Audits & Tests

```bash
npm run build          # Bundle main, preload, renderer, and audit tools
npm run typecheck      # Strict TypeScript check (main + renderer)
npm run lint           # ESLint across src, tools, and tests
npm run check:contrast # WCAG AA contrast verification
npm run check:palette  # CSS palette token audit
npm run test:e2e       # Playwright Electron E2E + performance suites
```

## Packaging

```bash
npm run package
```

Outputs unsigned installers/archives to `app/release/` via `electron-builder`.

### Unsigned Build Behaviour (for End Users)

- **macOS:** Right-click (Control-click) `Viral Video Clipper.app` → **Open** → **Open** to bypass Gatekeeper on unsigned builds.
- **Windows:** In Windows Defender SmartScreen, click **More info** → **Run anyway**.

### Code Signing & Notarization (for Distribution)

- **macOS:** Set `CSC_LINK` / `CSC_KEY_PASSWORD` for Developer ID Application signing, then submit the `.dmg`/`.zip` with `xcrun notarytool submit --wait` and `xcrun stapler staple`.
- **Windows:** Set `WIN_CSC_LINK` / `WIN_CSC_KEY_PASSWORD` (or EV certificate token) before running `npm run package` to sign the NSIS installer.

## Troubleshooting

- **Python not found / backend error:** Click the gear icon in the left ribbon (**Settings & System Setup**), enter the path to your `.venv` Python executable, click **Test Python**, and click **Save & Restart Backend**.
- **FFmpeg missing:** Open **Settings & System Setup** for OS-specific install commands (`brew`, `winget`, `apt`).
