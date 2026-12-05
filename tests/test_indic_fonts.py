"""Tests for bundled static Noto Sans Indic fonts, script mapping, and libass rendering."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from fontTools.ttLib import TTFont

from vvc.languages import get_asr_code, get_nllb_code
from vvc.media.captions import build_ass, bundled_fonts_dir, default_caption_font, subtitles_filter
from vvc.models import CaptionStyle, Segment, Transcript, Word

FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
MANIFEST_PATH = FONTS_DIR / "FONTS-MANIFEST.json"

INDIC_SAMPLES: dict[str, tuple[str, str]] = {
    "hi-deva": ("Noto Sans Devanagari", "नमस्ते दुनिया। आज यह वीडियो देखें 123"),
    "mr": ("Noto Sans Devanagari", "नमस्कार जग। हा व्हिडिओ पहा 123"),
    "bn": ("Noto Sans Bengali", "নমস্কার বিশ্ব। আজ এই ভিডিও দেখুন 123"),
    "as": ("Noto Sans Bengali", "নমস্কাৰ বিশ্ব। আজি এই ভিডিঅ' চাওক 123"),
    "pa": ("Noto Sans Gurmukhi", "ਸਤ ਸ੍ਰੀ ਅਕਾਲ। ਅੱਜ ਇਹ ਵੀਡੀਓ ਦੇਖੋ 123"),
    "gu": ("Noto Sans Gujarati", "નમસ્તે દુનિયા। આજે આ વિડિયો જુઓ 123"),
    "or": ("Noto Sans Oriya", "ନମସ୍କାର ବିଶ୍ୱ। ଆଜି ଏହି ଭିଡିଓ ଦେଖନ୍ତୁ 123"),
    "ta": ("Noto Sans Tamil", "வணக்கம் உலகம்। இன்று இந்த வீடியோ பாருங்கள் 123"),
    "te": ("Noto Sans Telugu", "నమస్కారం ప్రపంచం। ఈరోజు ఈ వీడియో చూడండి 123"),
    "kn": ("Noto Sans Kannada", "ನಮಸ್ಕಾರ ಪ್ರಪಂಚ। ಇಂದು ಈ ವೀಡಿಯೊ ನೋಡಿ 123"),
    "ml": ("Noto Sans Malayalam", "നമസ്കാരം ലോകം। ഇന്ന് ഈ വീഡിയോ കാണൂ 123"),
}


class IndicFontsTests(unittest.TestCase):
    def test_manifest_and_static_font_tables(self) -> None:
        self.assertTrue(MANIFEST_PATH.is_file(), f"Missing {MANIFEST_PATH}")
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        entries = manifest["fonts"]
        self.assertEqual(len(entries), 20)

        for entry in entries:
            ttf_path = FONTS_DIR / entry["file"]
            self.assertTrue(ttf_path.is_file(), f"Missing font file {ttf_path}")
            data = ttf_path.read_bytes()
            self.assertEqual(len(data), entry["size"], entry["file"])
            self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"], entry["file"])

            ofl_path = FONTS_DIR / entry["license_file"]
            self.assertTrue(ofl_path.is_file(), f"Missing OFL file {ofl_path}")

            font = TTFont(ttf_path)
            self.assertNotIn("fvar", font, f"{entry['file']} must be static, not variable")
            os2 = font["OS/2"]
            head = font["head"]
            name_tbl = font["name"]
            n1 = name_tbl.getName(1, 3, 1, 0x0409).toUnicode()
            n2 = name_tbl.getName(2, 3, 1, 0x0409).toUnicode()
            self.assertEqual(n1, entry["family_name"])
            self.assertEqual(n2, entry["subfamily_name"])

            if entry["file"].endswith("-Bold.ttf"):
                self.assertEqual(os2.usWeightClass, 700, entry["file"])
                self.assertTrue(bool(os2.fsSelection & 0x20), f"{entry['file']} missing OS/2 bold bit")
                self.assertTrue(bool(head.macStyle & 0x01), f"{entry['file']} missing macStyle bold bit")
            else:
                self.assertEqual(os2.usWeightClass, 400, entry["file"])

    def test_cmap_coverage_per_script_and_mixed_latin(self) -> None:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        family_to_files: dict[str, list[Path]] = {}
        for entry in manifest["fonts"]:
            family_to_files.setdefault(entry["family_name"], []).append(FONTS_DIR / entry["file"])

        required_common = (
            list("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.,!?-")
            + ["\u200c", "\u200d", "\u0964", "\u0965"]
        )

        for code, (family, sample) in INDIC_SAMPLES.items():
            for ttf_path in family_to_files[family]:
                font = TTFont(ttf_path)
                cmap = font.getBestCmap() or {}
                for ch in sample:
                    if ch.isspace():
                        continue
                    self.assertIn(
                        ord(ch), cmap, f"{ttf_path.name} ({code}) missing U+{ord(ch):04X} ({ch!r})"
                    )
                for ch in required_common:
                    self.assertIn(
                        ord(ch), cmap, f"{ttf_path.name} ({code}) missing common U+{ord(ch):04X} ({ch!r})"
                    )

    def test_language_mapping_and_auto_detect_script(self) -> None:
        self.assertEqual(default_caption_font("en"), "Noto Sans")
        self.assertEqual(default_caption_font("hi-latn"), "Noto Sans")
        self.assertEqual(default_caption_font("en", text="WAIT UNTIL YOU SEE THIS"), "Noto Sans")

        for code, (expected_family, sample) in INDIC_SAMPLES.items():
            self.assertEqual(default_caption_font(code), expected_family)
            # Auto-detect (language=None) picks the right font from text
            self.assertEqual(default_caption_font(None, text=sample), expected_family)
            # Mixed Indic + English text picks the Indic font
            self.assertEqual(default_caption_font(None, text=f"Watch {sample.split()[0]} now"), expected_family)

        # Odia has no Whisper ASR support, only NLLB translation target
        self.assertIsNone(get_asr_code("or"))
        self.assertEqual(get_nllb_code("or"), "ory_Orya")
        # Assamese has both ASR and NLLB
        self.assertEqual(get_asr_code("as"), "as")
        self.assertEqual(get_nllb_code("as"), "asm_Beng")

    def test_libass_render_uses_bundled_fonts_no_missing_glyphs(self) -> None:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.skipTest("ffmpeg not available")

        fdir = bundled_fonts_dir()
        self.assertIsNotNone(fdir)
        assert fdir is not None

        # Deduplicate by script family + include a mixed Indic/English case
        cases: list[tuple[str, str, str]] = [
            ("hi-deva", "Noto Sans Devanagari", "नमस्ते Hello दुनिया 123"),
            ("bn", "Noto Sans Bengali", "নমস্কার Hello বিশ্ব 123"),
            ("pa", "Noto Sans Gurmukhi", "ਸਤ ਸ੍ਰੀ ਅਕਾਲ"),
            ("gu", "Noto Sans Gujarati", "નમસ્તે દુનિયા"),
            ("or", "Noto Sans Oriya", "ନମସ୍କାର ବିଶ୍ୱ"),
            ("ta", "Noto Sans Tamil", "வணக்கம் உலகம்"),
            ("te", "Noto Sans Telugu", "నమస్కారం ప్రపంచం"),
            ("kn", "Noto Sans Kannada", "ನಮಸ್ಕಾರ ಪ್ರಪಂಚ"),
            ("ml", "Noto Sans Malayalam", "നമസ്കാരം ലോകം"),
        ]

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            bg = tmp / "bg.png"
            subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=navy:s=640x180:d=1", "-frames:v", "1", str(bg)],
                check=True,
                capture_output=True,
            )

            for code, expected_family, text in cases:
                words = [Word(w, i * 0.4, (i + 1) * 0.4, 0.99) for i, w in enumerate(text.split())]
                tr = Transcript(language=code, segments=[Segment(text=text, start=0.0, end=2.0, words=words)])
                ass_path = tmp / f"{code}.ass"
                generated = build_ass(
                    tr, 0.0, 2.0, 640, 180, CaptionStyle(position="middle", size_ratio=0.18, uppercase=False), ass_path
                )
                self.assertIsNotNone(generated)
                self.assertIn(f"Style: Viral,{expected_family},", ass_path.read_text(encoding="utf-8"))

                out_png = tmp / f"{code}.png"
                filt = subtitles_filter(ass_path.name)
                proc = subprocess.run(
                    [ffmpeg, "-y", "-loglevel", "verbose", "-i", str(bg), "-vf", filt, "-frames:v", "1", str(out_png)],
                    cwd=str(tmp),
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, 0, f"ffmpeg failed for {code}: {proc.stderr[-400:]}")
                self.assertTrue(out_png.is_file() and out_png.stat().st_size > 0)

                stderr = proc.stderr
                self.assertNotRegex(
                    stderr,
                    r"Glyph 0x[0-9A-Fa-f]+ not found",
                    f"Missing glyph fallback triggered for {code} ({expected_family}):\n{stderr}",
                )
                fontselect_lines = [ln for ln in stderr.splitlines() if "fontselect:" in ln]
                self.assertTrue(fontselect_lines, f"No fontselect output for {code}")
                for ln in fontselect_lines:
                    self.assertNotIn("/System/Library/Fonts", ln, f"OS font used for {code}: {ln}")
                    self.assertNotIn("/Library/Fonts", ln, f"OS font used for {code}: {ln}")
                    self.assertNotIn("/usr/share/fonts", ln, f"OS font used for {code}: {ln}")
                    self.assertNotIn("C:\\Windows", ln, f"OS font used for {code}: {ln}")
                    expected_prefix = expected_family.replace(" ", "")
                    self.assertIn(f"{expected_prefix}-Bold", ln, f"Expected bundled Bold font for {code}, got: {ln}")
