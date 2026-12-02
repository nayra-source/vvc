import unittest

from vvc.media.tracking import Detection, PersonTracker, SubjectSelector, ort_providers


class TestTrackingAndSelector(unittest.TestCase):
    def test_ort_providers_always_includes_cpu(self) -> None:
        provs = ort_providers()
        self.assertIn("CPUExecutionProvider", provs)

    def test_tracker_maintains_id_across_short_occlusion(self) -> None:
        tracker = PersonTracker(max_missed=4)
        t1 = tracker.update([Detection(cx=0.3, cy=0.4, w=0.2, h=0.3)])
        self.assertEqual(len(t1), 1)
        tid = t1[0].id

        # Second frame moves slightly
        t2 = tracker.update([Detection(cx=0.32, cy=0.4, w=0.2, h=0.3)])
        self.assertEqual(t2[0].id, tid)

        # Brief 2-frame occlusion
        _ = tracker.update([])
        _ = tracker.update([])

        # Reappears nearby -> same ID
        t3 = tracker.update([Detection(cx=0.34, cy=0.4, w=0.2, h=0.3)])
        self.assertEqual(t3[0].id, tid)

    def test_subject_selector_respects_dwell_and_cuts_on_speaker_switch(self) -> None:
        sel = SubjectSelector(fps=10.0, min_dwell_s=1.5, margin=1.3, confirm_s=0.4)
        left = Detection(cx=0.2, cy=0.4, w=0.2, h=0.3)
        right = Detection(cx=0.8, cy=0.4, w=0.2, h=0.3)

        tracker = PersonTracker()
        # Establish two tracks
        tracks = tracker.update([left, right])
        id_left, id_right = tracks[0].id, tracks[1].id

        # Pick left initially
        chosen, cut = sel.pick(0, tracks, speaking_id=id_left)
        self.assertIsNotNone(chosen)
        assert chosen is not None
        self.assertEqual(chosen.id, id_left)
        self.assertFalse(cut)

        # Before dwell (1.5s = 15 frames), right speaks -> should NOT flicker
        for f in range(1, 12):
            chosen, cut = sel.pick(f, tracks, speaking_id=id_right)
            assert chosen is not None
            self.assertEqual(chosen.id, id_left)

        # After dwell + confirm (frames 15..20), right speaks -> switches with hard cut!
        switched = False
        for f in range(15, 22):
            chosen, cut = sel.pick(f, tracks, speaking_id=id_right)
            if cut:
                switched = True
                self.assertEqual(chosen.id, id_right)
                break
        self.assertTrue(switched)


if __name__ == "__main__":
    unittest.main()
