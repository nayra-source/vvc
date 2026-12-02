import unittest

import numpy as np

from vvc.media.camera_path import plan_path


class TestCameraPath(unittest.TestCase):
    def test_static_subject_has_near_zero_jitter(self) -> None:
        n = 90  # 3s @ 30fps
        subj = np.zeros((n, 3), dtype=np.float64)
        subj[:, 0] = 960.0 + np.sin(np.arange(n) * 0.5) * 3.0  # tiny 3px micro-jitter inside deadzone
        subj[:, 1] = 400.0
        subj[:, 2] = 450.0

        path = plan_path(subj, cuts=[], fps=30.0, src_w=1920, src_h=1080)
        self.assertEqual(path.shape, (n, 4))
        # Second derivative of crop center x should be near 0 when inside deadzone
        d2 = np.abs(np.diff(path[:, 0], n=2))
        self.assertLess(float(np.max(d2)), 0.05)

    def test_walking_subject_stays_in_frame_with_headroom(self) -> None:
        n = 150
        subj = np.zeros((n, 3), dtype=np.float64)
        subj[:, 0] = np.linspace(400.0, 1500.0, n)
        subj[:, 1] = 350.0
        subj[:, 2] = 420.0

        path = plan_path(subj, cuts=[], fps=30.0, src_w=1920, src_h=1080)
        cx, cy, cw, ch = path[:, 0], path[:, 1], path[:, 2], path[:, 3]

        # Subject center stays inside [cx - cw/2, cx + cw/2] for >= 98% of frames
        in_x = np.abs(subj[:, 0] - cx) <= (cw * 0.5 + 1e-3)
        self.assertGreaterEqual(float(np.mean(in_x)), 0.98)

        # Headroom: crop center y is below face center y (eyes in upper third)
        self.assertTrue(np.all(cy >= subj[:, 1] - 1.0))

        # Window strictly inside source bounds
        self.assertTrue(np.all(cx - cw / 2.0 >= -1e-6))
        self.assertTrue(np.all(cx + cw / 2.0 <= 1920.0 + 1e-6))
        self.assertTrue(np.all(cy - ch / 2.0 >= -1e-6))
        self.assertTrue(np.all(cy + ch / 2.0 <= 1080.0 + 1e-6))

    def test_shot_cut_resets_path_without_panning_across_cut(self) -> None:
        n = 120
        subj = np.zeros((n, 3), dtype=np.float64)
        subj[:60, 0] = 350.0
        subj[60:, 0] = 1550.0
        subj[:, 1] = 400.0
        subj[:, 2] = 450.0

        path = plan_path(subj, cuts=[60], fps=30.0, src_w=1920, src_h=1080)
        # Before cut, camera stays near 350; immediately at frame 60 it snaps near 1550
        self.assertLess(path[59, 0], 500.0)
        self.assertGreater(path[60, 0], 1400.0)

    def test_no_subject_fallback_and_portrait_source(self) -> None:
        subj = np.full((60, 3), np.nan)
        path = plan_path(subj, cuts=[], fps=30.0, src_w=1920, src_h=1080)
        self.assertTrue(np.allclose(path[:, 0], 960.0))
        self.assertTrue(np.allclose(path[:, 1], 540.0))

        # Portrait source should fit width without crashing
        p_port = plan_path(subj, cuts=[], fps=30.0, src_w=720, src_h=1280)
        self.assertTrue(np.allclose(p_port[:, 2], 720.0))
        self.assertTrue(np.allclose(p_port[:, 3], 1280.0))


if __name__ == "__main__":
    unittest.main()
