#!/usr/bin/env python3
"""Generate deterministic, cross-platform THIRD_PARTY_NOTICES.txt and LICENSE.txt."""
from __future__ import annotations

import argparse
import difflib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS_MANIFEST = ROOT / "packaging" / "jsruntime-manifest.json"
FF_MANIFEST = ROOT / "packaging" / "ffmpeg-manifest.json"
REQUIREMENTS_TXT = ROOT / "requirements.txt"
APP_PKG_JSON = ROOT / "app" / "package.json"
OUT_NOTICES = ROOT / "THIRD_PARTY_NOTICES.txt"
OUT_LICENSE = ROOT / "LICENSE.txt"


def _collect_declared_python_deps() -> list[str]:
    if not REQUIREMENTS_TXT.is_file():
        return []
    deps: list[str] = []
    for raw in REQUIREMENTS_TXT.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        deps.append(line)
    return sorted(deps, key=str.lower)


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
        targets = ", ".join(sorted(ff.get("targets", {}).keys()))
        lines += [
            f"1. FFmpeg & ffprobe {ff.get('version', '')} (build {ff.get('build_id', '')})",
            f"   Provider: {ff.get('provider', '')} ({ff.get('provider_url', '')})",
            f"   License:  {ff.get('license', 'GPL-3.0-or-later')}",
            f"   Source:   {ff.get('source_url', '')}",
            f"   Targets:  {targets}",
            "",
        ]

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
        "   - Noto Sans Fonts (Latin, Cyrillic, Devanagari, Bengali, Gurmukhi, Gujarati, Oriya, Tamil, Telugu, Kannada, Malayalam, Arabic, CJK JP/KR/SC/TC): SIL Open Font License 1.1 (see assets/fonts/OFL*.txt and assets/fonts/FONTS-MANIFEST.json)",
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

    lines.append("5. Python Runtime Dependencies (from requirements.txt):")
    for dep in _collect_declared_python_deps():
        lines.append(f"   - {dep}")
    lines.append("   - Note: yt-dlp[default] includes mutagen (GPL-2.0-or-later) [COPYLEFT]")

    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    content = build_notices()
    if args.check:
        if not OUT_NOTICES.is_file():
            print("THIRD_PARTY_NOTICES.txt is missing. Run tools/make_notices.py.")
            return 1
        existing = OUT_NOTICES.read_text(encoding="utf-8").replace("\r\n", "\n")
        if existing != content:
            print("THIRD_PARTY_NOTICES.txt is out of date. Run tools/make_notices.py.")
            diff = difflib.unified_diff(
                existing.splitlines(keepends=True),
                content.splitlines(keepends=True),
                fromfile="THIRD_PARTY_NOTICES.txt (current)",
                tofile="THIRD_PARTY_NOTICES.txt (expected)",
            )
            print("".join(diff))
            return 1
        print("THIRD_PARTY_NOTICES.txt is up to date.")
        return 0

    with OUT_NOTICES.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    lic_src = ROOT / "LICENSE"
    if lic_src.is_file():
        shutil.copyfile(lic_src, OUT_LICENSE)
    print(f"Wrote {OUT_NOTICES} ({len(content)} bytes) and {OUT_LICENSE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
