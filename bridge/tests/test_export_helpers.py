"""Unit tests for bridge.export_helpers (R8/R9/R10)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bridge.export_helpers import (
    compose_name_template,
    find_free_rank_offset,
    preflight_export,
    renumber_clips_for_export,
    run_export_with_conflicts,
)
from vvc.core.events import CancelToken, Emitter
from vvc.hardware import HardwareInfo
from vvc.models import (
    AnalysisResult,
    ExportResult,
    ExportSettings,
    ScoredClip,
    Transcript,
    VideoInfo,
)


def _make_clip(cid: int, rank: int = 1) -> ScoredClip:
    return ScoredClip(
        id=cid,
        rank=rank,
        start=0.0,
        end=5.0,
        final_score=85,
        text_score=80.0,
        audio_score=80.0,
        visual_score=80.0,
        sentiment=0.0,
        wpm=120.0,
        boundary_quality=1.0,
        hook_text="hook",
        text="hook text",
        hook_mode="heuristic",
        approved=True,
    )


def _make_analysis(video_path: Path) -> AnalysisResult:
    info = VideoInfo(
        path=video_path,
        duration=20.0,
        width=640,
        height=360,
        fps=30.0,
        video_codec="h264",
        audio_codec="aac",
        has_audio=True,
        size_bytes=1024,
        bit_rate=500_000,
        rotation=0,
    )
    return AnalysisResult(
        video=info,
        transcript=Transcript(language="en", segments=[]),
        audio=None,  # type: ignore[arg-type]
        visual=None,  # type: ignore[arg-type]
        whisper_model="tiny",
        language_hint=None,
        pipeline_version=1,
        created_at=0.0,
    )


def _make_hw() -> HardwareInfo:
    return SimpleNamespace(
        ffmpeg_path=Path("ffmpeg"),
        ffprobe_path=Path("ffprobe"),
    )  # type: ignore[return-value]


class ExportHelpersTests(unittest.TestCase):
    def test_compose_name_template_braces_and_padding(self) -> None:
        tpl = compose_name_template(
            {"base_name": "My{Clip}", "add_score_prefix": True, "add_source_stem": True},
            clip_count=105,
            fallback="fallback",
        )
        self.assertEqual(tpl, "score_{score:02d}_My{{Clip}}_{stem}_{rank:03d}")
        formatted = tpl.format(score=90, stem="vid", rank=7)
        self.assertEqual(formatted, "score_90_My{Clip}_vid_007")

    def test_preflight_and_keep_both_offset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "Clip_01.mp4").write_bytes(b"old1")
            (tmp_path / "Clip_02.mp4").write_bytes(b"old2")
            clips = [_make_clip(1), _make_clip(2)]
            items = preflight_export(tmp_path, tmp_path / "src.mp4", clips, ".mp4", "Clip_{rank:02d}")
            self.assertEqual([i["exists"] for i in items], [True, True])
            self.assertEqual(items[0]["size_bytes"], 4)

            offset = find_free_rank_offset(tmp_path, tmp_path / "src.mp4", clips, ".mp4", "Clip_{rank:02d}")
            self.assertEqual(offset, 2)
            shifted = renumber_clips_for_export(clips, rank_offset=offset)
            self.assertEqual([c.rank for c in shifted], [3, 4])

    def test_replace_restores_backup_on_cancel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            target = tmp_path / "Clip_01.mp4"
            target.write_bytes(b"original-bytes")
            analysis = _make_analysis(tmp_path / "src.mp4")
            clips = [_make_clip(1)]
            settings = ExportSettings(output_dir=tmp_path, ext=".mp4", name_template="Clip_{rank:02d}")
            cancel = CancelToken()
            emit = Emitter(kind="export", sink=lambda _ev: None)

            def _fake_export_cancel(**kwargs: object) -> list[ExportResult]:
                target.write_bytes(b"partial-new-bytes")
                cancel.cancel()
                return []

            with patch("bridge.export_helpers.export_clips", side_effect=_fake_export_cancel):
                with self.assertRaises(Exception):
                    run_export_with_conflicts(
                        analysis=analysis,
                        approved_clips=clips,
                        settings=settings,
                        hw=_make_hw(),
                        conflict_mode="replace",
                        emit=emit,
                        cancel=cancel,
                    )

            self.assertEqual(target.read_bytes(), b"original-bytes")
            self.assertEqual(list(tmp_path.glob(".vvc-bak-*")), [])

    def test_skip_conflict_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "Clip_01.mp4").write_bytes(b"keep-me")
            analysis = _make_analysis(tmp_path / "src.mp4")
            clips = [_make_clip(1)]
            settings = ExportSettings(output_dir=tmp_path, ext=".mp4", name_template="Clip_{rank:02d}")
            results = run_export_with_conflicts(
                analysis=analysis,
                approved_clips=clips,
                settings=settings,
                hw=_make_hw(),
                conflict_mode="skip",
                emit=Emitter(kind="export", sink=lambda _ev: None),
                cancel=CancelToken(),
            )
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0].mode, "skipped")
            self.assertEqual((tmp_path / "Clip_01.mp4").read_bytes(), b"keep-me")


if __name__ == "__main__":
    unittest.main()
