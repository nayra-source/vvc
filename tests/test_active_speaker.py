import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

from vvc.config import _parse_export_settings
from vvc.media.active_speaker import (
    FaceDetection,
    detect_scene_cuts,
    link_face_tracks,
    render_debug_asd_overlay,
    select_active_speaker_series,
    smooth_speaker_targets,
)
from vvc.media.light_asd import LightASD, extract_mfcc_13, select_torch_device


class TestLightASDPipeline(unittest.TestCase):
    def test_extract_mfcc_13_shape(self) -> None:
        wav = np.random.randn(16000).astype(np.float32) * 0.1
        mfcc = extract_mfcc_13(wav, sr=16000)
        self.assertEqual(mfcc.ndim, 2)
        self.assertEqual(mfcc.shape[1], 13)
        self.assertGreaterEqual(mfcc.shape[0], 98)

    def test_light_asd_forward_pass(self) -> None:
        model = LightASD()
        model.eval()
        t_frames = 25
        audio_mfcc = np.random.randn(t_frames * 4, 13).astype(np.float32)
        face_gray = np.random.randint(0, 255, size=(t_frames, 112, 112), dtype=np.uint8)
        scores = model.predict_scores(audio_mfcc, face_gray, torch.device("cpu"))
        self.assertEqual(scores.shape, (t_frames,))
        self.assertTrue(np.isfinite(scores).all())

    def test_select_torch_device(self) -> None:
        dev = select_torch_device()
        self.assertIn(dev.type, ("cuda", "mps", "cpu"))

    def test_scene_cut_splits_tracks_and_snaps_camera(self) -> None:
        # 20 dark frames followed by 20 bright frames -> cut at frame 20
        gray_frames = [np.full((120, 160), 20, dtype=np.uint8) for _ in range(20)]
        gray_frames += [np.full((120, 160), 230, dtype=np.uint8) for _ in range(20)]
        cuts = detect_scene_cuts(gray_frames, sample_fps=25.0)
        self.assertIn(20, cuts)

        dummy_crop = np.zeros((112, 112), dtype=np.uint8)
        dets = []
        crops = []
        for i in range(40):
            # Face in same region across cut should still be split into 2 separate tracks
            x = 350.0 if i < 20 else 1350.0
            dets.append([FaceDetection(x=x, y=400.0, w=200.0, h=200.0)])
            crops.append([dummy_crop])

        tracks = link_face_tracks(dets, crops, sample_fps=25.0, src_w=1920, cut_frames=cuts)
        self.assertEqual(len(tracks), 2)

        for t in tracks:
            for f in t.frames:
                t.scores[f] = 1.5

        raw_cx, raw_cy, raw_bh, chosen_ids = select_active_speaker_series(
            tracks=tracks,
            n_samples=40,
            sample_fps=25.0,
            cut_frames=cuts,
        )
        # Immediately snaps to new track on cut frame 20
        self.assertNotEqual(chosen_ids[19], chosen_ids[20])

        path = smooth_speaker_targets(
            raw_cx=raw_cx,
            raw_cy=raw_cy,
            raw_bh=raw_bh,
            sample_fps=25.0,
            src_w=1920,
            src_h=1080,
            aspect=9.0 / 16.0,
            cut_frames=cuts,
        )
        # At frame 20 (cut), cx snaps immediately to Track 2 (~1450) instead of panning from 450
        self.assertGreater(path[20, 0], 1400.0)
        # Strictly clamped within [cw/2, src_w - cw/2]
        cw = path[0, 2]
        self.assertTrue((path[:, 0] >= cw / 2.0 - 1e-6).all())
        self.assertTrue((path[:, 0] <= 1920.0 - cw / 2.0 + 1e-6).all())

    def test_link_face_tracks_and_switch_cooldown(self) -> None:
        sample_fps = 10.0
        dets = []
        crops = []
        dummy_crop = np.zeros((112, 112), dtype=np.uint8)
        for _ in range(30):
            dets.append([
                FaceDetection(x=300.0, y=400.0, w=200.0, h=200.0),
                FaceDetection(x=1300.0, y=400.0, w=200.0, h=200.0),
            ])
            crops.append([dummy_crop, dummy_crop])

        tracks = link_face_tracks(dets, crops, sample_fps=sample_fps, src_w=1920)
        self.assertEqual(len(tracks), 2)

        for f in range(30):
            tracks[0].scores[f] = 1.5 if f < 10 else -1.5
            tracks[1].scores[f] = 1.8 if (10 <= f <= 12 or f >= 15) else -1.5

        speech = np.ones(30, dtype=bool)
        cx, _, _, _ = select_active_speaker_series(
            tracks=tracks,
            n_samples=30,
            sample_fps=sample_fps,
            speech_active=speech,
            asd_threshold=0.0,
            switch_cooldown_s=0.9,
        )
        self.assertEqual(cx[12], 400.0)
        self.assertEqual(cx[-1], 1400.0)

    def test_render_debug_asd_overlay(self) -> None:
        frames = [np.zeros((360, 640, 3), dtype=np.uint8) for _ in range(5)]
        sampled_path = np.tile([960.0, 540.0, 607.5, 1080.0], (5, 1))
        with tempfile.TemporaryDirectory() as td:
            out = render_debug_asd_overlay(
                frames_bgr=frames,
                tracks=[],
                sampled_path=sampled_path,
                chosen_ids=[None] * 5,
                cut_frames={2},
                src_w=1920,
                src_h=1080,
                dec_w=640,
                dec_h=360,
                dst_path=Path(td) / "debug.mp4",
            )
            self.assertIsNotNone(out)
            assert out is not None
            self.assertTrue(out.is_file())
            self.assertGreater(out.stat().st_size, 0)

    def test_parse_export_settings_speaker_focus(self) -> None:
        self.assertTrue(_parse_export_settings({}).speaker_focus)
        self.assertFalse(_parse_export_settings({"speaker_focus": False}).speaker_focus)


if __name__ == "__main__":
    unittest.main()
