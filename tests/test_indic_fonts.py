"""Tests for bundled static Noto Sans Indic + CJK fonts, script mapping, golden ASS, and libass rendering."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image

from vvc.languages import detect_dominant_font_script, get_asr_code, get_nllb_code
from vvc.media.captions import build_ass, bundled_fonts_dir, default_caption_font, subtitles_filter
from vvc.models import CaptionStyle, Segment, Transcript, Word

FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
MANIFEST_PATH = FONTS_DIR / "FONTS-MANIFEST.json"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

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

CJK_SAMPLES: dict[str, tuple[str, str]] = {
    "ja": ("Noto Sans JP", "これを見てください。日本語 123 ABC"),
    "ko": ("Noto Sans KR", "이걸 꼭 보세요. 한국어 123 ABC"),
    "zh": ("Noto Sans SC", "等等你看这个。简体中文 123 ABC"),
    "zh-tw": ("Noto Sans TC", "等等你看這個。繁體中文 123 ABC"),
}


class IndicAndCjkFontsTests(unittest.TestCase):
    def test_manifest_and_static_font_tables(self) -> None:
        self.assertTrue(MANIFEST_PATH.is_file(), f"Missing {MANIFEST_PATH}")
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        entries = manifest["fonts"]
        self.assertEqual(len(entries), 24)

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

            if "-Bold." in entry["file"]:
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

        required_indic_common = (
            list("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.,!?-")
            + ["\u200c", "\u200d", "\u0964", "\u0965"]
        )
        for code, (family, sample) in INDIC_SAMPLES.items():
            for ttf_path in family_to_files[family]:
                cmap = TTFont(ttf_path).getBestCmap() or {}
                for ch in sample:
                    if not ch.isspace():
                        self.assertIn(ord(ch), cmap, f"{ttf_path.name} ({code}) missing U+{ord(ch):04X}")
                for ch in required_indic_common:
                    self.assertIn(ord(ch), cmap, f"{ttf_path.name} ({code}) missing common U+{ord(ch):04X}")

        required_cjk_common = list("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.,!?-")
        for code, (family, sample) in CJK_SAMPLES.items():
            for otf_path in family_to_files[family]:
                cmap = TTFont(otf_path).getBestCmap() or {}
                for ch in sample:
                    if not ch.isspace():
                        self.assertIn(ord(ch), cmap, f"{otf_path.name} ({code}) missing U+{ord(ch):04X}")
                for ch in required_cjk_common:
                    self.assertIn(ord(ch), cmap, f"{otf_path.name} ({code}) missing common U+{ord(ch):04X}")

    def test_detect_dominant_font_script_and_han_unification(self) -> None:
        # Pure Latin, Hinglish, digits only, empty
        self.assertEqual(detect_dominant_font_script("WAIT UNTIL YOU SEE THIS", "en"), "latin")
        self.assertEqual(detect_dominant_font_script("RUKO ZARA YEH DEKHO", "hi-latn"), "latin")
        self.assertEqual(detect_dominant_font_script("12345", None), "latin")
        self.assertEqual(detect_dominant_font_script("", None), "latin")
        self.assertEqual(detect_dominant_font_script(None, "hi-deva"), "devanagari")

        # Mixed Devanagari + English
        self.assertEqual(detect_dominant_font_script("नमस्ते Hello दुनिया", None), "devanagari")
        self.assertEqual(default_caption_font("hi-latn", text="RUKO ZARA YEH DEKHO"), "Noto Sans")
        self.assertEqual(default_caption_font("hi-deva", text="नमस्ते Hello दुनिया"), "Noto Sans Devanagari")

        # Two Indic scripts -> dominant wins
        self.assertEqual(detect_dominant_font_script("नमस्ते నమస్కారం ప్రపంచం", None), "telugu")

        # Han unification
        self.assertEqual(default_caption_font(None, text="日本語テスト"), "Noto Sans JP")
        self.assertEqual(default_caption_font("zh", text="等等你看这个"), "Noto Sans SC")
        self.assertEqual(default_caption_font("ja", text="等等你看这个"), "Noto Sans JP")
        self.assertEqual(default_caption_font("zh-tw", text="等等你看這個"), "Noto Sans TC")
        self.assertEqual(default_caption_font("ko", text="等等你看这个"), "Noto Sans KR")
        self.assertEqual(default_caption_font(None, text="等等你看这个"), "Noto Sans SC")
        self.assertEqual(default_caption_font(None, text="이걸 꼭 보세요"), "Noto Sans KR")
        self.assertEqual(default_caption_font(None, text="日本語です Hello"), "Noto Sans JP")
        self.assertEqual(default_caption_font("ja", text="日本語 Hello"), "Noto Sans JP")

        # Odia has no Whisper ASR support, only NLLB translation target
        self.assertIsNone(get_asr_code("or"))
        self.assertEqual(get_nllb_code("or"), "ory_Orya")
        self.assertEqual(get_asr_code("as"), "as")
        self.assertEqual(get_nllb_code("as"), "asm_Beng")

    def test_new_golden_ass_fixtures(self) -> None:
        cases = [
            ("golden_ja.ass", "ja", [("これを見て", 0.0, 1.0), ("ください", 1.0, 2.0)]),
            ("golden_zh.ass", "zh", [("等等你看", 0.0, 1.0), ("这个视频", 1.0, 2.0)]),
            ("golden_ko.ass", "ko", [("이걸", 0.0, 0.6), ("꼭", 0.6, 1.2), ("보세요", 1.2, 2.0)]),
            ("golden_zh_tw.ass", "zh-tw", [("等等你看", 0.0, 1.0), ("這個視頻", 1.0, 2.0)]),
            ("golden_devanagari.ass", "hi-deva", [("रुको", 0.0, 0.5), ("ज़रा", 0.5, 1.0), ("यह", 1.0, 1.5), ("देखो", 1.5, 2.0)]),
            ("golden_telugu.ass", "te", [("నమస్కారం", 0.0, 0.7), ("ప్రపంచం", 0.7, 1.4), ("చూడండి", 1.4, 2.0)]),
        ]
        style = CaptionStyle(position="bottom", primary_color="#FFFFFF", highlight_color="#FFD400")
        with tempfile.TemporaryDirectory() as td:
            for fname, lang, wlist in cases:
                words = [Word(t, s, e, 0.99) for t, s, e in wlist]
                tr = Transcript(language=lang, segments=[Segment(text=" ".join(t for t, _, _ in wlist), start=0.0, end=2.0, words=words)])
                out = Path(td) / fname
                build_ass(tr, 0.0, 2.0, 608, 1080, style, out)
                self.assertEqual(out.read_bytes(), (FIXTURES_DIR / fname).read_bytes(), fname)

    def test_libass_render_uses_bundled_fonts_no_missing_glyphs(self) -> None:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.skipTest("ffmpeg not available")

        fdir = bundled_fonts_dir()
        self.assertIsNotNone(fdir)

        cases: list[tuple[str, str, str, bool]] = [
            ("en", "Noto Sans", "WAIT UNTIL YOU SEE", False),
            ("hi-latn", "Noto Sans", "RUKO ZARA YEH DEKHO", False),
            ("hi-deva", "Noto Sans Devanagari", "नमस्ते Hello दुनिया 123", False),
            ("bn", "Noto Sans Bengali", "নমস্কার Hello বিশ্ব 123", False),
            ("pa", "Noto Sans Gurmukhi", "ਸਤ ਸ੍ਰੀ ਅਕਾਲ", False),
            ("gu", "Noto Sans Gujarati", "નમસ્તે દુનિયા", False),
            ("or", "Noto Sans Oriya", "ନମସ୍କାର ବିଶ୍ୱ", False),
            ("ta", "Noto Sans Tamil", "வணக்கம் உலகம்", False),
            ("te", "Noto Sans Telugu", "నమస్కారం ప్రపంచం", False),
            ("kn", "Noto Sans Kannada", "ನಮಸ್ಕಾರ ಪ್ರಪಂಚ", False),
            ("ml", "Noto Sans Malayalam", "നമസ്കാരം ലോകം", False),
            ("ja", "Noto Sans JP", "これを見てください", True),
            ("zh", "Noto Sans SC", "等等你看这个视频", True),
            ("zh-tw", "Noto Sans TC", "等等你看這個視頻", True),
            ("ko", "Noto Sans KR", "이걸 꼭 보세요", True),
        ]

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            bg = tmp / "bg.png"
            subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=navy:s=608x1080:d=1", "-frames:v", "1", str(bg)],
                check=True,
                capture_output=True,
            )

            for code, expected_family, text, check_single_line in cases:
                words = [Word(w, i * 0.4, (i + 1) * 0.4, 0.99) for i, w in enumerate(text.split())]
                tr = Transcript(language=code, segments=[Segment(text=text, start=0.0, end=2.0, words=words)])
                ass_path = tmp / f"{code}.ass"
                style = CaptionStyle(position="middle", size_ratio=0.055, uppercase=False)
                generated = build_ass(tr, 0.0, 2.0, 608, 1080, style, ass_path)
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

                if check_single_line:
                    arr = np.array(Image.open(out_png))
                    mask = (arr[:, :, 0] > 10) | (arr[:, :, 1] > 10)
                    ys, _ = np.where(mask)
                    self.assertTrue(len(ys) > 0, f"No rendered pixels for {code}")
                    bbox_h = int(ys.max() - ys.min() + 1)
                    font_size = max(12, int(round(style.size_ratio * 1080)))
                    self.assertLess(bbox_h, int(font_size * 1.8), f"{code} wrapped to 2 lines (h={bbox_h}, fs={font_size})")
