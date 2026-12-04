"""Tests for settings migration, legacy format compatibility, and corruption handling.

Verifies:
- Legacy aspect strings ('9:16 TikTok/Reels', '16:9 Landscape', shorthands) map to valid canonical keys.
- Corrupted/garbage aspect and fit strings safely fall back to valid presets.
- Missing, partial, and malformed JSON configuration files load cleanly without exceptions.
- Round-trip serialization preserves canonical configurations.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from vvc.config import (
    ASPECTS,
    FIT_MODES,
    FIT_CROP,
    FIT_BARS,
    FIT_BLUR,
    ASPECT_ORIGINAL,
    _migrate_aspect,
    _migrate_fit,
    load_settings,
    save_settings,
    default_settings,
)


def test_aspect_migrations() -> None:
    # 1. Legacy aspect labels
    assert _migrate_aspect("9:16 TikTok/Reels") == "9:16 Vertical"
    assert _migrate_aspect("16:9 Landscape") == "16:9 Landscape"
    assert _migrate_aspect("4:5 Vertical") == "4:5 Vertical"
    assert _migrate_aspect("1:1 Square") == "1:1 Square"
    assert _migrate_aspect("Original") == ASPECT_ORIGINAL

    # 2. Shorthands & variations
    assert _migrate_aspect("9:16") == "9:16 Vertical"
    assert _migrate_aspect("9/16") == "9:16 Vertical"
    assert _migrate_aspect("portrait") == "9:16 Vertical"
    assert _migrate_aspect("tiktok") == "9:16 Vertical"
    assert _migrate_aspect("reels") == "9:16 Vertical"
    assert _migrate_aspect("shorts") == "9:16 Vertical"

    assert _migrate_aspect("16:9") == "16:9 Landscape"
    assert _migrate_aspect("16/9") == "16:9 Landscape"
    assert _migrate_aspect("landscape") == "16:9 Landscape"
    assert _migrate_aspect("widescreen") == "16:9 Landscape"

    assert _migrate_aspect("1:1") == "1:1 Square"
    assert _migrate_aspect("square") == "1:1 Square"
    assert _migrate_aspect("4:5") == "4:5 Vertical"

    # 3. Garbage / unrecognized
    assert _migrate_aspect("garbage_aspect_key") == ASPECT_ORIGINAL
    assert _migrate_aspect("invalid_xyz_123") == ASPECT_ORIGINAL
    assert _migrate_aspect("") == ASPECT_ORIGINAL
    assert _migrate_aspect(None) == ASPECT_ORIGINAL  # type: ignore

    # Assert every migrated aspect is a valid key in ASPECTS
    test_inputs = [
        "9:16 TikTok/Reels", "16:9 Landscape", "4:5 Vertical", "1:1 Square",
        "Original", "portrait", "landscape", "square", "nonsense", "",
    ]
    for inp in test_inputs:
        res = _migrate_aspect(inp)
        assert res in ASPECTS, f"Migrated aspect '{res}' for input '{inp}' is not in ASPECTS dictionary"


def test_fit_migrations() -> None:
    assert _migrate_fit("Crop to fill") == FIT_CROP
    assert _migrate_fit("crop") == FIT_CROP
    assert _migrate_fit("fill") == FIT_CROP

    assert _migrate_fit("Fit with bars") == FIT_BARS
    assert _migrate_fit("Letterbox bars") == FIT_BARS
    assert _migrate_fit("bars") == FIT_BARS
    assert _migrate_fit("pad") == FIT_BARS

    assert _migrate_fit("Blur background") == FIT_BLUR
    assert _migrate_fit("blur") == FIT_BLUR

    assert _migrate_fit("garbage_mode") == FIT_CROP
    assert _migrate_fit("") == FIT_CROP
    assert _migrate_fit(None) == FIT_CROP  # type: ignore

    for inp in ["Crop to fill", "Fit with bars", "Letterbox bars", "blur", "garbage", ""]:
        res = _migrate_fit(inp)
        assert res in FIT_MODES, f"Migrated fit '{res}' for input '{inp}' is not in FIT_MODES"


def test_load_settings_legacy_json() -> None:
    with tempfile.TemporaryDirectory() as td:
        cfg_file = Path(td) / "settings.json"

        # Write legacy JSON with old aspect and fit names
        legacy_data = {
            "export": {
                "aspect": "9:16 TikTok/Reels",
                "fit": "Letterbox bars",
                "ext": ".mp4",
                "quality": 2,
                "fast_copy": False,
                "captions": True,
            },
            "analysis": {
                "whisper_model": "base",
                "min_duration": "25.0",
                "max_duration": "55.0",
                "top_n": "15",
                "min_score": "70",
            },
            "appearance": "dark",
        }
        cfg_file.write_text(json.dumps(legacy_data), encoding="utf-8")

        loaded = load_settings(cfg_file)
        assert loaded.export.aspect == "9:16 Vertical", f"Got {loaded.export.aspect}"
        assert loaded.export.fit == FIT_BARS, f"Got {loaded.export.fit}"
        assert loaded.analysis.min_duration == 25.0
        assert loaded.analysis.max_duration == 55.0
        assert loaded.analysis.top_n == 15
        assert loaded.analysis.min_score == 70


def test_load_settings_corrupted_json() -> None:
    with tempfile.TemporaryDirectory() as td:
        cfg_file = Path(td) / "corrupt_settings.json"

        # 1. Syntax error JSON
        cfg_file.write_text("{ this is not valid json : [", encoding="utf-8")
        s1 = load_settings(cfg_file)
        assert s1.export.aspect in ASPECTS
        assert s1.export.fit in FIT_MODES

        # 2. Non-dict JSON
        cfg_file.write_text("[\"item1\", \"item2\"]", encoding="utf-8")
        s2 = load_settings(cfg_file)
        assert s2.export.aspect in ASPECTS
        assert s2.export.fit in FIT_MODES

        # 3. Garbage values inside fields
        garbage_data = {
            "export": {
                "aspect": "!@#UNKNOWN_ASPECT_RATIO$%^",
                "fit": "INVALID_FIT_XYZ",
                "quality": "not_an_int",
                "fast_copy": "maybe",
            },
            "analysis": {
                "min_duration": "too_short",
                "top_n": -99,
            },
        }
        cfg_file.write_text(json.dumps(garbage_data), encoding="utf-8")
        s3 = load_settings(cfg_file)
        assert s3.export.aspect == ASPECT_ORIGINAL
        assert s3.export.fit in FIT_MODES
        assert s3.analysis.min_duration >= 5.0
        assert s3.analysis.top_n >= 1


def test_round_trip() -> None:
    with tempfile.TemporaryDirectory() as td:
        cfg_file = Path(td) / "roundtrip.json"
        s = default_settings()
        s.export.aspect = "4:5 Vertical"
        s.export.fit = FIT_BLUR
        s.export.captions = True

        save_settings(s, cfg_file)
        loaded = load_settings(cfg_file)

        assert loaded.export.aspect == "4:5 Vertical"
        assert loaded.export.fit == FIT_BLUR
        assert loaded.export.captions is True


class TestSettingsMigration(unittest.TestCase):
    def test_old_settings_without_speaker_focus_defaults_true(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_file = Path(td) / "old_settings.json"
            old_payload = {
                "export": {
                    "aspect": "9:16 Vertical",
                    "fit": FIT_CROP,
                    "captions": True,
                }
            }
            cfg_file.write_text(json.dumps(old_payload), encoding="utf-8")
            loaded = load_settings(cfg_file)
            self.assertTrue(loaded.export.speaker_focus)

    def test_aspect_and_fit_migrations(self) -> None:
        test_aspect_migrations()
        test_fit_migrations()
        test_round_trip()


if __name__ == "__main__":
    test_aspect_migrations()
    test_fit_migrations()
    test_load_settings_legacy_json()
    test_load_settings_corrupted_json()
    test_round_trip()
    print("PASS test_settings_migration")
