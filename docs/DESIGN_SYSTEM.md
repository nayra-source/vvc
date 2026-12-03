# Design System — Viral Video Clipper Studio

**Palette (mandatory):** Light blue `#E9F1FA` = canvas/ribbon/sidebars/subtle fills · Bright blue `#00ABE4` = THE accent (primary actions, active/selected, progress, focus) · White `#FFFFFF` = cards, panes, inputs, popovers. Derived tokens (the ONLY additions): `--ink #0F2237` text, `--ink-2 #4A5D73`, `--ink-3 #7A8BA0` (non-essential), `--line #D5E2F0`, `--line-strong #BCD0E4`, `--accent-hover #0097CB`, `--accent-press #0084B3`, `--accent-soft rgba(0,171,228,.12)`, `--accent-ink #00729A` (accent used as text/links on white), status `--ok #1E9E6A`, `--warn #C98A0B`, `--danger #D64550` (+12 % tints). **Contrast law:** white text on `#00ABE4` fails AA, so primary buttons use `--ink` text on `#00ABE4`; blue text on white uses `--accent-ink`; body text ≥ 4.5:1, UI text ≥ 3:1, verified by a script that fails the build.

**Tokens:** 4-pt spacing, radii 6/8/12, 1 px hairlines, two soft blue-tinted shadow levels, 120–180 ms ease-out, focus ring = 2 px `#00ABE4` + 2 px white offset. Light theme only.

**Typography:** bundle SIL-OFL fonts as local WOFF2 with licences: **Inter** (UI, variable) and **JetBrains Mono** (timecodes/numbers); `font-feature-settings: "tnum","cv11","ss01"`; preload before first paint (no FOUT). Scale 11/12/13/15/18/24, weights 400/500/600. Custom **wordmark + app icon** (SVG, brand blue play-and-cut mark), exported to `.icns/.ico/.png`.

**Layout (3-step studio):** custom titlebar (drag region · brand emblem + stepper `1 Add video` → `2 Creating` → `3 Export` · window controls) → single focused workspace (`sourceScreen`, `analyzeScreen`, `exportScreen`) → bottom export bar / toast notifications.

**Components (typed DOM factories with hover/active/focus/disabled/loading + ARIA + keyboard):** Button(sm/ghost/export), Card, Checkbox, Modal, ConfirmModal, ConflictModal, TrimModal, CaptionModal, Toast, ProgressBar, ProgressRing, Stepper, AppHeader, Badge, InlineClipPlayer.

**Shortcuts (bare keys disabled while a text field has focus):** ⌘/Ctrl+1–3 steps · Space play/pause focused clip card · ⌘/Ctrl+O open video · ⌘/Ctrl+Shift+D paste link · Esc dismiss/cancel.
