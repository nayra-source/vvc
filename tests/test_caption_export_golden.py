"""Export-safety golden tests for .ass burn-in, trimmed export duration, v4 cache, and CaptionStyle fallbacks."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from vvc.config import PIPELINE_VERSION, AppSettings, _parse_caption_style
from vvc.core.cache import AnalysisCache
from vvc.core.events import CancelToken, Emitter
from vvc.core.pipeline import run_export_job
from vvc.hardware import detect_hardware
from vvc.media.captions import _hex_to_ass, build_ass
from vvc.media.probe import probe
from vvc.models import (
    AnalysisResult,
    AudioFeatures,
    CaptionStyle,
    ExportSettings,
    ScoredClip,
    Segment,
    Transcript,
    VideoInfo,
    VisualFeatures,
    Word,
)

GOLDEN_ASS_PATH = Path(__file__).resolve().parent / "fixtures" / "golden_trimmed_top.ass"


def _sample_transcript() -> Transcript:
    return Transcript(
        language="en",
        segments=[
            Segment(
                text="Skip this intro",
                start=0.5,
                end=1.8,
                words=[
                    Word("Skip", 0.5, 0.9, 0.95),
                    Word("this", 0.9, 1.3, 0.95),
                    Word("intro", 1.3, 1.8, 0.95),
                ],
            ),
            Segment(
                text="Wait until you see this trick!",
                start=2.0,
                end=5.0,
                words=[
                    Word("Wait", 2.1, 2.5, 0.98),
                    Word("until", 2.5, 3.0, 0.98),
                    Word("you", 3.0, 3.3, 0.98),
                    Word("see", 3.3, 3.7, 0.98),
                    Word("this", 3.7, 4.1, 0.98),
                    Word("trick!", 4.1, 4.8, 0.98),
                ],
            ),
            Segment(
                text="It saves hours",
                start=5.8,
                end=8.2,
                words=[
                    Word("It", 5.9, 6.2, 0.97),
                    Word("saves", 6.2, 6.8, 0.97),
                    Word("hours", 6.8, 7.6, 0.97),
                ],
            ),
        ],
    )


class CaptionExportGoldenTests(unittest.TestCase):
    def test_golden_ass_byte_for_byte(self) -> None:
        tr = _sample_transcript()
        style = CaptionStyle(position="top", primary_color="#00FFAA", highlight_color="#FF0055")
        with tempfile.TemporaryDirectory() as td:
            out_ass = Path(td) / "actual.ass"
            generated = build_ass(tr, 2.0, 8.5, 608, 1080, style, out_ass)
            self.assertIsNotNone(generated)
            assert generated is not None
            self.assertEqual(generated.read_bytes(), GOLDEN_ASS_PATH.read_bytes())

    def test_export_trimmed_clip_libx264_duration_and_output(self) -> None:
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            self.skipTest("ffmpeg/ffprobe not available")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_video = root / "input.mp4"
            out_dir = root / "out"
            out_dir.mkdir()

            proc = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f", "lavfi", "-i", "color=c=navy:s=640x360:r=30:d=6",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:d=6",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    str(src_video),
                ],
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                self.skipTest(f"Could not synthesize test video: {proc.stderr[:200]}")

            hw = detect_hardware(AppSettings(ffmpeg_override=ffmpeg, ffprobe_override=ffprobe))
            info = probe(Path(ffprobe), src_video)
            tr = _sample_transcript()
            audio = AudioFeatures(
                hop_s=0.1,
                duration=info.duration,
                rms_db=np.zeros(10, dtype=np.float32),
                silent=np.zeros(10, dtype=bool),
                spikes=np.zeros(10, dtype=bool),
                onset=np.zeros(10, dtype=np.float32),
            )
            visual = VisualFeatures(
                step_s=0.5,
                duration=info.duration,
                frame_w=info.width,
                frame_h=info.height,
                motion=np.zeros(10, dtype=np.float32),
                cuts=[],
                face_cx=np.full(10, np.nan, dtype=np.float32),
                face_cy=np.full(10, np.nan, dtype=np.float32),
                face_w=np.zeros(10, dtype=np.float32),
                face_h=np.zeros(10, dtype=np.float32),
                face_backend="none",
            )
            analysis = AnalysisResult(
                video=info,
                transcript=tr,
                audio=audio,
                visual=visual,
                whisper_model="base",
                language_hint="en",
                pipeline_version=PIPELINE_VERSION,
                created_at=1.0,
            )
            clip = ScoredClip(
                id=1,
                rank=1,
                start=2.0,
                end=5.0,
                final_score=90,
                text_score=0.9,
                audio_score=0.8,
                visual_score=0.8,
                sentiment=0.5,
                wpm=120.0,
                boundary_quality=1.0,
                hook_text="Wait until you",
                text="Wait until you see this trick!",
                hook_mode="heuristic",
                approved=True,
            )
            settings = ExportSettings(
                output_dir=out_dir,
                ext=".mp4",
                captions=True,
                caption_style=CaptionStyle(position="top", primary_color="#00FFAA", highlight_color="#FF0055"),
                face_aware=False,
                speaker_focus=False,
                use_hw_encoder=False,
            )
            results = run_export_job(
                analysis=analysis,
                clips=[clip],
                settings=settings,
                hw=hw,
                emit=Emitter(kind="export", sink=lambda _ev: None),
                cancel=CancelToken(),
            )
            self.assertEqual(len(results), 1)
            res = results[0]
            self.assertTrue(res.ok, f"Export failed: {res.error}")
            self.assertIsNotNone(res.path)
            assert res.path is not None
            self.assertTrue(res.path.is_file())
            out_info = probe(Path(ffprobe), res.path)
            self.assertAlmostEqual(out_info.duration, clip.end - clip.start, delta=0.35)

    def test_load_v4_cache_with_translations_key(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vid = root / "sample.mp4"
            vid.write_bytes(b"fake-video-bytes")
            cache = AnalysisCache(root / "cache")
            tr = _sample_transcript()
            res = AnalysisResult(
                video=VideoInfo(
                    path=vid,
                    duration=10.0,
                    width=1920,
                    height=1080,
                    fps=30.0,
                    video_codec="h264",
                    audio_codec="aac",
                    has_audio=True,
                    size_bytes=vid.stat().st_size,
                ),
                transcript=tr,
                audio=AudioFeatures(
                    hop_s=0.1,
                    duration=10.0,
                    rms_db=np.zeros(4, dtype=np.float32),
                    silent=np.zeros(4, dtype=bool),
                    spikes=np.zeros(4, dtype=bool),
                    onset=np.zeros(4, dtype=np.float32),
                ),
                visual=VisualFeatures(
                    step_s=0.5,
                    duration=10.0,
                    frame_w=1920,
                    frame_h=1080,
                    motion=np.zeros(4, dtype=np.float32),
                    cuts=[],
                    face_cx=np.full(4, np.nan, dtype=np.float32),
                    face_cy=np.full(4, np.nan, dtype=np.float32),
                    face_w=np.zeros(4, dtype=np.float32),
                    face_h=np.zeros(4, dtype=np.float32),
                    face_backend="none",
                ),
                whisper_model="base",
                language_hint="en",
                pipeline_version=PIPELINE_VERSION,
                created_at=1.0,
            )
            cache.save(res, "en")
            entry_dir = cache._analysis_dir / cache.key(vid, "base", "en")
            meta_path = entry_dir / "meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["translations"] = {"en": meta["transcript"], "es": meta["transcript"]}
            meta_path.write_text(json.dumps(meta), encoding="utf-8")

            loaded = cache.load(vid, "base", "en")
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.transcript.language, "en")
            self.assertEqual(len(loaded.transcript.segments), 3)

    def test_parse_caption_style_invalid_fallbacks(self) -> None:
        parsed = _parse_caption_style({
            "position": "diagonal",
            "size_ratio": "not-a-float",
            "outline": "bad",
            "margin_v_ratio": "bad",
            "words_per_line": 0,
        })
        self.assertEqual(parsed.position, "bottom")
        self.assertEqual(parsed.size_ratio, 0.055)
        self.assertEqual(parsed.outline, 3.0)
        self.assertEqual(parsed.margin_v_ratio, 0.08)
        self.assertEqual(parsed.words_per_line, 1)
        self.assertEqual(_hex_to_ass("not-a-color"), "&H00FFFFFF")


if __name__ == "__main__":
    unittest.main()
