# Baseline Measurements (`chore/cleanup-optimize-readme` @ `10a9d72`)

Recorded on macOS (`Darwin arm64`, Python 3.12.16, Node 20+) before cleanup & optimization.

## 1. Build & Test Status
| Check | Command | Result |
|---|---|---|
| TypeScript | `cd app && npm run typecheck` | PASS (0 errors) |
| ESLint | `cd app && npm run lint` | PASS (0 errors) |
| Bundle | `cd app && npm run build` | PASS (`dist/renderer/main.js` 50.9 KB, `dist/main/main.js` 27.6 KB) |
| Palette & Contrast | `cd app && npm run check:palette && npm run check:contrast` | PASS (5 CSS files, 9/9 pairs) |
| Playwright E2E | `cd app && npx playwright test` | PASS (3/3: `a11y`, `boot`, `full-flow`) |
| Python Unit Tests | `.venv/bin/python -m unittest discover -s tests -p "test_*.py" -q` | PASS (36/36) |
| Python Bridge Tests | `.venv/bin/python -m unittest discover -s bridge/tests -q` | PASS (4/4) |
| Python Self-Test | `PYTHONPATH=. .venv/bin/python -u bridge/server.py --self-test` | PASS (16/16 items) |

## 2. Disk Sizes
- `app/node_modules`: **631 MB**
- `app/dist`: **2.3 MB**
- `app/assets`: **2.0 MB**
- `assets`: **1.1 MB**
- `packaging`: **1.1 MB**
- `docs`: **228 KB**
- `reference`: **4.2 MB**

## 3. Runtime Performance (20s 720p30 synthetic clip, `_FakeTranscriber`)
- Python bridge `app.init` handshake cold-start: **0.04s** (subprocess spawn + import)
- Analysis (`AnalysisPipeline.run`): **2.65s**
- Export 1 clip (`9:16 Vertical`, sub-pixel `warpAffine` + captions): **1.27s**
- Peak Python RSS (`ru_maxrss`): **263.6 MB**
