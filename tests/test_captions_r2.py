"""Unit and render tests for vvc.media.captions.plan_caption_events & build_ass."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from vvc.media.captions import build_ass, plan_caption_events, subtitles_filter
from vvc.models import CaptionStyle, Segment, Transcript, Word


def _ffmpeg_has_subtitles_filter(ffmpeg: str) -> bool:
    """Return True if the active ffmpeg binary includes the libass subtitles filter."""
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except Exception:
        return False
    if proc.returncode != 0:
        return False
    for line in proc.stdout.splitlines():
        parts = line.strip().split()
        for i, tok in enumerate(parts):
            if "->" in tok and i > 0 and parts[i - 1].lower() == "subtitles":
                return True
    return False


def _overlapping_transcript() -> Transcript:
    return Transcript(
        language="en",
        segments=[
            Segment(
                text="Hello world today",
                start=0.0,
                end=1.2,
                words=[
                    Word("Hello", 0.10, 0.35, 0.9),
                    Word("world", 0.36, 0.42, 0.9),
                    Word("today", 0.43, 0.95, 0.9),
                ],
            ),
            Segment(
                text="today is great",
                start=0.40,
                end=1.8,
                words=[
                    Word("today", 0.44, 0.96, 0.9),  # duplicate within 80ms
                    Word("is", 0.97, 1.20, 0.9),
                    Word("great.", 1.21, 1.60, 0.9),
                ],
            ),
            Segment(
                text="Next line here",
                start=2.4,
                end=3.5,
                words=[
                    Word("Next", 2.40, 2.65, 0.9),
                    Word("line", 2.66, 2.95, 0.9),
                    Word("here", 2.96, 3.40, 0.9),
                ],
            ),
        ],
    )


class CaptionsR2Tests(unittest.TestCase):
    def test_invariants_no_overlap_and_dedupe(self) -> None:
        t = _overlapping_transcript()
        events = plan_caption_events(t, 0.0, 4.0, CaptionStyle(words_per_line=4))
        self.assertGreater(len(events), 0)
        # Duplicate "TODAY" removed
        first_line_texts = [w.text for w in events[0].words]
        self.assertEqual(first_line_texts, ["HELLO", "WORLD", "TODAY", "IS"])
        # Strictly non-overlapping, clamped to [0, 4.0]
        for i, ev in enumerate(events):
            self.assertGreaterEqual(ev.start, 0.0)
            self.assertLessEqual(ev.end, 4.0)
            self.assertGreater(ev.end, ev.start)
            if i < len(events) - 1:
                self.assertLessEqual(ev.end, events[i + 1].start)

    def test_highlight_off_single_event_per_line(self) -> None:
        t = _overlapping_transcript()
        style = CaptionStyle(words_per_line=4, highlight_active_word=False, uppercase=False)
        events = plan_caption_events(t, 0.0, 4.0, style)
        # Expect 3 lines -> 3 events, no active words
        self.assertEqual(len(events), 3)
        for ev in events:
            self.assertTrue(all(not w.active for w in ev.words))

    def test_black_canvas_render_single_text_cluster(self) -> None:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.skipTest("ffmpeg not available")
        if not _ffmpeg_has_subtitles_filter(ffmpeg):
            self.skipTest("ffmpeg lacks libass 'subtitles' filter")
        t = _overlapping_transcript()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            ass_path = tmp_dir / "test.ass"
            build_ass(t, 0.0, 4.0, 606, 1080, CaptionStyle(words_per_line=2), ass_path)
            self.assertTrue(ass_path.is_file())

            for ts in (0.40, 0.45, 1.30, 2.70):
                png_path = tmp_dir / f"frame_{ts:.2f}.png"
                proc = subprocess.run(
                    [
                        ffmpeg,
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        "color=c=black:s=606x1080:d=4",
                        "-ss",
                        str(ts),
                        "-vf",
                        subtitles_filter(ass_path.name),
                        "-frames:v",
                        "1",
                        str(png_path),
                    ],
                    cwd=str(tmp_dir),
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"ffmpeg failed at t={ts} (rc={proc.returncode}): {proc.stderr}",
                )
                img = cv2.imread(str(png_path), cv2.IMREAD_GRAYSCALE)
                self.assertIsNotNone(img)
                # Count horizontal bands with bright text pixels -> at most 1 cluster
                row_has_text = (img > 40).any(axis=1)
                bands = 0
                in_band = False
                for v in row_has_text:
                    if v and not in_band:
                        bands += 1
                        in_band = True
                    elif not v:
                        in_band = False
                self.assertLessEqual(bands, 1, f"Expected <=1 text cluster at t={ts}, got {bands}")


if __name__ == "__main__":
    unittest.main()
