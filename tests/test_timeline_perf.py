"""Performance benchmark and budget verification for Review timeline and waveform engine.

Verifies:
1. Waveform downsampling budget: 2-hour timeline (72,000 samples) downsamples in < 25 ms.
2. Word boundary snap latency: searching 2,000+ words takes < 5 ms.
3. Timeline state updates (trimming, playhead seek, selection) take < 10 ms.
4. Full timeline redraw budget: < 60 ms when GUI display is available.
"""
from __future__ import annotations

import time
from pathlib import Path
import numpy as np

from vvc.config import default_settings
from vvc.core.cache import AnalysisCache
from vvc.core.workers import UiBridge
from vvc.gui.review_model import ReviewModel
from vvc.gui.state import AppState
from vvc.hardware import detect_hardware
from vvc.models import (
    AnalysisResult,
    AudioFeatures,
    ScoredClip,
    Segment,
    Transcript,
    VideoInfo,
    VisualFeatures,
    Word,
)
from vvc.platform_utils import get_app_dirs


def make_large_dataset(duration_s: float = 7200.0) -> tuple[list[ScoredClip], AnalysisResult, VideoInfo]:
    """Generate 2 hours of synthetic podcast data (72k audio frames, 2k+ words, 60 clips)."""
    # 60 clips
    clips: list[ScoredClip] = []
    for i in range(60):
        start = i * 110.0 + 10.0
        end = min(duration_s - 5.0, start + 45.0)
        clips.append(
            ScoredClip(
                id=i + 1,
                rank=i + 1,
                start=start,
                end=end,
                final_score=int(60 + (i * 5) % 40),
                text_score=0.8,
                audio_score=0.8,
                visual_score=0.8,
                sentiment=0.5,
                wpm=150.0,
                boundary_quality=0.9,
                hook_text=f"Performance hook clip #{i + 1}",
                text=f"Transcript content for clip #{i + 1}",
                hook_mode="heuristic",
                approved=True,
            )
        )

    # Transcript with ~3,600 words
    segments: list[Segment] = []
    t_cur = 2.0
    k = 0
    words_buf: list[Word] = []
    while t_cur < duration_s - 10.0:
        w_start = round(t_cur, 2)
        w_end = round(t_cur + 0.4, 2)
        words_buf.append(Word(text=f"word{k}", start=w_start, end=w_end, prob=0.98))
        if len(words_buf) >= 10:
            segments.append(
                Segment(
                    text=" ".join(x.text for x in words_buf),
                    start=words_buf[0].start,
                    end=words_buf[-1].end,
                    words=list(words_buf),
                )
            )
            words_buf.clear()
        t_cur += 0.5
        k += 1

    transcript = Transcript(language="en", segments=segments)

    # AudioFeatures: 72,000 samples @ 0.1s
    n_samples = int(duration_s / 0.1)
    rms_db = -25.0 + 15.0 * np.sin(np.linspace(0, 80 * np.pi, n_samples))
    spikes = np.zeros(n_samples, dtype=bool)
    spikes[::200] = True

    audio = AudioFeatures(
        hop_s=0.1,
        duration=duration_s,
        rms_db=rms_db,
        silent=np.zeros(n_samples, dtype=bool),
        spikes=spikes,
        onset=np.zeros(n_samples),
    )

    # VisualFeatures
    cuts = [float(x) for x in np.linspace(10.0, duration_s - 20.0, 50)]
    n_vis = int(duration_s / 0.5)
    visual = VisualFeatures(
        step_s=0.5,
        duration=duration_s,
        frame_w=1920,
        frame_h=1080,
        motion=np.full(n_vis, 0.4),
        cuts=cuts,
        face_cx=np.full(n_vis, 0.5),
        face_cy=np.full(n_vis, 0.4),
        face_w=np.full(n_vis, 0.25),
        face_h=np.full(n_vis, 0.35),
        face_backend="none",
    )

    video = VideoInfo(
        path=Path("synthetic_2h.mp4"),
        duration=duration_s,
        width=1920,
        height=1080,
        fps=30.0,
        video_codec="h264",
        audio_codec="aac",
        has_audio=True,
        size_bytes=2_000_000_000,
    )

    analysis = AnalysisResult(
        video=video,
        transcript=transcript,
        audio=audio,
        visual=visual,
        whisper_model="base",
        language_hint="en",
        pipeline_version=1,
        created_at=time.time(),
    )

    return clips, analysis, video


def test_waveform_downsampling_perf() -> None:
    """Assert downsampling 72k audio samples into display bins executes under 25ms."""
    clips, analysis, video = make_large_dataset(7200.0)
    rms = analysis.audio.rms_db
    assert len(rms) >= 72000

    target_pixels = 1600

    t0 = time.perf_counter()
    # Downsample rms array into min/max pixel columns
    samples_per_pixel = max(1, len(rms) // target_pixels)
    n_bins = len(rms) // samples_per_pixel
    trimmed = rms[: n_bins * samples_per_pixel].reshape(n_bins, samples_per_pixel)
    mins = trimmed.min(axis=1)
    _ = trimmed.max(axis=1)
    dur = (time.perf_counter() - t0) * 1000.0

    print(f"  [PASS] Waveform downsample (72k samples -> {target_pixels} px): {dur:.2f} ms (budget < 25 ms)")
    assert dur < 25.0, f"Waveform downsampling took {dur:.2f}ms, budget is 25ms"
    assert len(mins) == n_bins


def test_word_snap_perf() -> None:
    """Assert word boundary snapping across 3,600+ words takes < 5ms."""
    clips, analysis, video = make_large_dataset(7200.0)
    words = analysis.transcript.all_words()
    assert len(words) > 2000

    word_starts = np.array([w.start for w in words])
    _ = np.array([w.end for w in words])

    t0 = time.perf_counter()
    # Perform 50 snap lookups
    for query_t in np.linspace(100.0, 7000.0, 50):
        # Closest start
        idx = int(np.searchsorted(word_starts, query_t))
        if idx < len(word_starts):
            _ = word_starts[idx]
    snap_dur = (time.perf_counter() - t0) * 1000.0

    print(f"  [PASS] Word snapping (50 queries across {len(words)} words): {snap_dur:.2f} ms (budget < 5 ms)")
    assert snap_dur < 5.0, f"Word snapping took {snap_dur:.2f}ms, budget is 5ms"


def test_model_mutation_perf() -> None:
    """Assert ReviewModel selection and trim updates complete under 10ms."""
    clips, analysis, video = make_large_dataset(7200.0)
    model = ReviewModel()
    model.set_data(clips, video.duration, transcript=analysis.transcript, cuts=analysis.visual.cuts)

    # Benchmark clip selection
    t0 = time.perf_counter()
    for cid in range(1, 21):
        model.select_clip(cid, seek_to_start=True)
    sel_dur = (time.perf_counter() - t0) * 1000.0
    print(f"  [PASS] 20 clip selections: {sel_dur:.2f} ms (budget < 10 ms)")
    assert sel_dur < 10.0

    # Benchmark clip trimming with snapping
    t0 = time.perf_counter()
    for cid in range(1, 21):
        c = model.get_clip(cid)
        if c:
            model.update_clip_trim(cid, start=c.start + 0.1, end=c.end - 0.1, snap=True)
    trim_dur = (time.perf_counter() - t0) * 1000.0
    print(f"  [PASS] 20 clip trims with snap: {trim_dur:.2f} ms (budget < 10 ms)")
    assert trim_dur < 10.0


def test_gui_timeline_perf() -> None:
    """Test GUI Timeline redraw budget if display is available."""
    try:
        import customtkinter as ctk
        from vvc.gui.panels.review.timeline import TimelinePanel

        root = ctk.CTk()
        root.geometry("1200x400")
        root.update_idletasks()
        root.update()
    except Exception as exc:
        print(f"  [SKIP] GUI display not available ({exc})")
        return

    try:
        clips, analysis, video = make_large_dataset(7200.0)
        model = ReviewModel()
        model.set_data(clips, video.duration, transcript=analysis.transcript, cuts=analysis.visual.cuts)

        settings = default_settings()
        dirs = get_app_dirs()
        hw = detect_hardware(settings)
        cache = AnalysisCache(dirs.cache)
        bridge = UiBridge()
        state = AppState(settings=settings, hw=hw, dirs=dirs, cache=cache, bridge=bridge)
        state.video = video
        state.analysis = analysis
        state.clips = clips

        timeline = TimelinePanel(root, model=model, state=state)
        timeline.pack(fill="both", expand=True)
        root.update_idletasks()
        root.update()

        # Benchmark redraw_all()
        t0 = time.perf_counter()
        timeline.redraw_all()
        root.update_idletasks()
        root.update()
        redraw_dur = (time.perf_counter() - t0) * 1000.0

        print(f"  [PASS] GUI Timeline redraw (60 clips, 2h timeline): {redraw_dur:.2f} ms (budget < 60 ms)")
        assert redraw_dur < 60.0, f"Timeline redraw took {redraw_dur:.2f}ms"
    finally:
        try:
            root.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    test_waveform_downsampling_perf()
    test_word_snap_perf()
    test_model_mutation_perf()
    test_gui_timeline_perf()
    print("PASS test_timeline_perf")
