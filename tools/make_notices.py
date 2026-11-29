#!/usr/bin/env python3
"""Generate THIRD_PARTY_NOTICES.txt and LICENSE.txt for Viral Video Clipper macOS arm64."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS_MANIFEST = ROOT / "packaging" / "jsruntime-manifest.json"
FF_MANIFEST = ROOT / "packaging" / "ffmpeg-manifest.json"
FFMPEG_BIN = ROOT / "build" / "ffmpeg" / "macos-arm64" / "ffmpeg"
FREEZE_PY = ROOT / "build" / "venv-freeze-arm64" / "bin" / "python"
APP_PKG_JSON = ROOT / "app" / "package.json"
OUT_NOTICES = ROOT / "THIRD_PARTY_NOTICES.txt"
OUT_LICENSE = ROOT / "LICENSE.txt"

BUILD_ONLY_PY = {
    "altgraph",
    "customtkinter",
    "darkdetect",
    "macholib",
    "pip",
    "pyinstaller",
    "pyinstaller-hooks-contrib",
    "pyright",
    "ruff",
    "setuptools",
}


def _collect_python_packages() -> list[tuple[str, str, str]]:
    py = FREEZE_PY if FREEZE_PY.is_file() else Path(sys.executable)
    script = "\n".join([
        "import importlib.metadata as m, json",
        "rows = []",
        "for d in sorted(m.distributions(), key=lambda x: (x.metadata.get('Name') or '').lower()):",
        "    name = d.metadata.get('Name') or ''",
        "    ver = d.metadata.get('Version') or ''",
        "    lic = d.metadata.get('License-Expression') or d.metadata.get('License') or 'See package metadata'",
        "    lic = ' '.join(str(lic).splitlines())[:120]",
        "    rows.append([name, ver, lic])",
        "print(json.dumps(rows))",
    ])
    out = subprocess.check_output([str(py), "-c", script], text=True)
    rows = json.loads(out)
    seen: set[str] = set()
    filtered: list[tuple[str, str, str]] = []
    for name, ver, lic in rows:
        key = name.lower()
        if key in BUILD_ONLY_PY or key in seen:
            continue
        seen.add(key)
        filtered.append((name, ver, lic))
    return filtered


def _ffmpeg_buildconf() -> str:
    if not FFMPEG_BIN.is_file():
        return "(FFmpeg binary not yet fetched; run tools/fetch_ffmpeg.py)"
    res = subprocess.run([str(FFMPEG_BIN), "-buildconf"], capture_output=True, text=True, check=False)
    return (res.stdout or res.stderr or "").strip()


def build_notices() -> str:
    lines = [
        "VIRAL VIDEO CLIPPER — THIRD-PARTY SOFTWARE NOTICES",
        "===================================================",
        "",
        "COPYLEFT & LEGAL REVIEW NOTICE",
        "------------------------------",
        "1. FFmpeg (bundled external binary, with libx264): licensed under GPL-3.0-or-later.",
        "   Invoked as a separate subprocess (not linked into the Electron or Python binaries).",
        "   Written Source Offer: Complete corresponding machine-readable source code for the",
        "   bundled FFmpeg build is available from the upstream source archive listed below,",
        "   or upon written request to the distributor for at least three years from distribution.",
        "2. mutagen (transitive dependency of yt-dlp[default]): licensed under GPL-2.0-or-later.",
        "   NOTE FOR LEGAL REVIEW: Viral Video Clipper's main app license (LICENSE.txt) is",
        "   proprietary freeware; review compatibility of bundling GPL components before public release.",
        "",
    ]

    if FF_MANIFEST.is_file():
        ff = json.loads(FF_MANIFEST.read_text(encoding="utf-8"))
        lines += [
            f"1. FFmpeg & ffprobe {ff.get('version', '')} (build {ff.get('build_id', '')})",
            f"   Provider: {ff.get('provider', '')} ({ff.get('provider_url', '')})",
            f"   License:  {ff.get('license', 'GPL-3.0-or-later')}",
            f"   Source:   {ff.get('source_url', '')}",
            "   Build configuration (`ffmpeg -buildconf`):",
        ]
        for b_line in _ffmpeg_buildconf().splitlines():
            lines.append(f"     {b_line}")
        lines.append("")

    if JS_MANIFEST.is_file():
        m = json.loads(JS_MANIFEST.read_text(encoding="utf-8"))
        lines += [
            f"2. {m.get('runtime', 'deno')} {m.get('version', '')}",
            f"   License: {m.get('license', 'MIT')}",
            f"   Source:  {m.get('license_url', '')}",
            "",
        ]

    lines += [
        "3. Models, Assets & Fonts",
        "   - Faster-Whisper / Systran Whisper base model: MIT License (https://huggingface.co/Systran/faster-whisper-base)",
        "   - CTranslate2: MIT License (https://github.com/OpenNMT/CTranslate2)",
        "   - YuNet Face Detection ONNX (face_detection_yunet_2023mar.onnx): MIT License (https://github.com/opencv/opencv_zoo)",
        "   - Silero VAD ONNX (bundled with faster-whisper): MIT License",
        "   - VADER Sentiment Lexicon: MIT License",
        "   - Inter & JetBrains Mono Fonts: SIL Open Font License 1.1 (see app/assets/fonts/LICENSE-*.txt)",
        "",
        "4. Electron & Production Node Dependencies",
    ]
    if APP_PKG_JSON.is_file():
        pkg = json.loads(APP_PKG_JSON.read_text(encoding="utf-8"))
        elec_ver = pkg.get("devDependencies", {}).get("electron", "33.x")
        deps = pkg.get("dependencies", {})
        lines.append(f"   - Electron ({elec_ver}) — MIT License (https://github.com/electron/electron)")
        if deps:
            for k, v in sorted(deps.items()):
                lines.append(f"   - {k} {v}")
        else:
            lines.append("   - Production npm dependencies: none (all UI code bundled at build time)")
    lines.append("")

    lines.append("5. Frozen Python Runtime Dependencies:")
    for name, ver, lic in _collect_python_packages():
        flag = " [COPYLEFT]" if "GPL" in lic.upper() and "LGPL" not in lic.upper() else ""
        lines.append(f"   - {name} {ver} — {lic}{flag}")

    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    content = build_notices()
    if args.check:
        if not OUT_NOTICES.is_file() or OUT_NOTICES.read_text(encoding="utf-8") != content:
            print("THIRD_PARTY_NOTICES.txt is out of date. Run tools/make_notices.py.")
            return 1
        print("THIRD_PARTY_NOTICES.txt is up to date.")
        return 0

    OUT_NOTICES.write_text(content, encoding="utf-8")
    lic_src = ROOT / "LICENSE"
    if lic_src.is_file():
        shutil.copyfile(lic_src, OUT_LICENSE)
    print(f"Wrote {OUT_NOTICES} ({len(content)} bytes) and {OUT_LICENSE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
