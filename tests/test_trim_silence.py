import unittest

from vvc.media.trim_silence import build_concat_filter, find_speech_segments
from vvc.models import Segment, Transcript, Word


class TestTrimSilence(unittest.TestCase):
    def test_no_long_gaps_keeps_single_segment(self) -> None:
        t = Transcript(
            "en",
            [
                Segment(
                    "hello world",
                    0.0,
                    3.0,
                    [Word("hello", 0.2, 0.8, 0.9), Word("world", 1.1, 1.8, 0.9)],
                )
            ],
        )
        segs = find_speech_segments(t, 0.0, 5.0, min_gap_s=1.5)
        self.assertEqual(segs, [(0.0, 5.0)])
        self.assertEqual(build_concat_filter(segs, 0.0), "")

    def test_long_gap_splits_and_builds_concat_filter(self) -> None:
        t = Transcript(
            "en",
            [
                Segment(
                    "first second",
                    0.0,
                    10.0,
                    [Word("first", 0.5, 1.5, 0.9), Word("second", 5.0, 6.0, 0.9)],
                )
            ],
        )
        segs = find_speech_segments(t, 0.0, 8.0, min_gap_s=1.5, pad_s=0.2)
        self.assertEqual(len(segs), 2)
        self.assertAlmostEqual(segs[0][0], 0.0)
        self.assertAlmostEqual(segs[0][1], 1.7)
        self.assertAlmostEqual(segs[1][0], 4.8)
        self.assertAlmostEqual(segs[1][1], 8.0)

        fc = build_concat_filter(segs, 0.0, has_audio=True)
        self.assertIn("concat=n=2:v=1:a=1[vcat][acat]", fc)


if __name__ == "__main__":
    unittest.main()
