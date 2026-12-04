from __future__ import annotations

import argparse
import math
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np

# Ensure viral-video-clipper root is on sys.path
SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from vvc.analysis.audio import analyze_audio, window_audio_score
from vvc.analysis.candidates import generate_candidates
from vvc.analysis.scoring import score_candidates, select_top
from vvc.analysis.text import OllamaClient, TextScorer
from vvc.analysis.visual import analyze_visual
from vvc.config import PIPELINE_VERSION, default_settings, load_settings, save_settings
from vvc.core.cache import AnalysisCache
from vvc.core.events import CancelToken, DoneEvent, Emitter, ErrorEvent, Event
from vvc.core.workers import BackgroundTask, UiBridge
from vvc.hardware import (
    HardwareInfo,
    detect_hardware,
    run_self_test,
    self_test_ok,
    test_encoder,
)
from vvc.media.captions import build_ass, subtitles_filter
from vvc.media.export import export_clips, verify_output
from vvc.media.probe import probe
from vvc.media.reframe import piecewise_linear_expr, static_reframe
from vvc.models import (
    AnalysisResult,
    AnalysisSettings,
    AudioFeatures,
    Candidate,
    CaptionStyle,
    ExportSettings,
    ScoredClip,
    Segment,
    Transcript,
    VideoInfo,
    VisualFeatures,
    VVCError,
    Word,
)
from vvc.platform_utils import (
    fmt_time,
    force_ext,
    get_app_dirs,
    parse_time,
    resolve_tool,
    safe_filename,
    unique_path,
)
from tests.test_contracts import test_contracts
from tests.test_event_pump import test_event_pump_resilience
from tests.test_settings_migration import (
    test_aspect_migrations,
    test_fit_migrations,
    test_load_settings_corrupted_json,
    test_load_settings_legacy_json,
    test_round_trip,
)
from tests.test_timeline_perf import (
    test_model_mutation_perf,
    test_waveform_downsampling_perf,
    test_word_snap_perf,
)
from tests.test_reframe_matrix import test_reframe_matrix

# Test execution state
FAILED = 0
PASSED = 0
SKIPPED = 0


def record_result(name: str, status: str, elapsed: float, detail: str = "") -> None:
    global FAILED, PASSED, SKIPPED
    if status == "PASS":
        PASSED += 1
        print(f"  [PASS] {name} ({elapsed:.3f}s)")
    elif status == "SKIP":
        SKIPPED += 1
        msg = f" : {detail}" if detail else ""
        print(f"  [SKIP] {name} ({elapsed:.3f}s){msg}")
    else:
        FAILED += 1
        msg = f"\n    {detail}" if detail else ""
        print(f"  [FAIL] {name} ({elapsed:.3f}s){msg}")


def run_test_fn(name: str, fn: Any, *args: Any, **kwargs: Any) -> None:
    t0 = time.time()
    try:
        fn(*args, **kwargs)
        elapsed = time.time() - t0
        record_result(name, "PASS", elapsed)
    except unittest.SkipTest as st:
        elapsed = time.time() - t0
        record_result(name, "SKIP", elapsed, str(st))
    except Exception as exc:
        import traceback
        elapsed = time.time() - t0
        tb = traceback.format_exc().strip()
        record_result(name, "FAIL", elapsed, f"{exc}\n{tb}")


# -----------------------------------------------------------------------------
# 1. Models & Config Test
# -----------------------------------------------------------------------------
def test_models_and_config(temp_dir: Path) -> None:
    words = [
        Word("Hello", 0.0, 0.5, 0.95),
        Word("world", 0.6, 1.2, 0.98),
        Word("this", 1.5, 1.8, 0.90),
        Word("is", 1.9, 2.0, 0.85),
        Word("great", 2.1, 2.8, 0.99),
    ]
    seg1 = Segment("Hello world", 0.0, 1.2, words[:2])
    seg2 = Segment("this is great", 1.5, 2.8, words[2:])
    tr = Transcript(language="en", segments=[seg1, seg2])

    # words_between / text_between
    sub_words = tr.words_between(0.5, 2.0)
    assert len(sub_words) >= 2, f"Expected >= 2 words, got {len(sub_words)}"
    assert tr.text_between(0.0, 1.5) == "Hello world"

    # wpm_between
    wpm = tr.wpm_between(0.0, 2.8)
    assert wpm > 0.0, "WPM should be positive"

    # Settings round-trip & clamping
    cfg_file = temp_dir / "settings.json"
    s = default_settings()
    s.analysis.min_duration = 15.0
    s.analysis.max_duration = 45.0
    s.export.ext = ".mkv"
    save_settings(s, cfg_file)

    loaded = load_settings(cfg_file)
    assert loaded.analysis.min_duration == 15.0
    assert loaded.analysis.max_duration == 45.0
    assert loaded.export.ext == ".mkv"

    # Corrupt JSON tolerance
    cfg_file.write_text("{bad-json::;", encoding="utf-8")
    fallback = load_settings(cfg_file)
    assert fallback.analysis.min_duration == default_settings().analysis.min_duration


# -----------------------------------------------------------------------------
# 2. Platform Utils Test
# -----------------------------------------------------------------------------
def test_platform_utils(temp_dir: Path) -> None:
    # parse_time / fmt_time
    assert parse_time("01:23.450") == 83.45
    assert parse_time("02:00") == 120.0
    assert parse_time("45") == 45.0
    assert fmt_time(83.45) == "00:01:23.450"

    # safe_filename
    assert safe_filename('CON.mp4') == "_CON.mp4"
    assert safe_filename('test/file:name*?.mov') == "test_file_name__.mov"
    long_name = "a" * 150 + ".mp4"
    assert len(safe_filename(long_name, max_len=60)) <= 60

    # unique_path
    f1 = temp_dir / "clip.mp4"
    f1.touch()
    u1 = unique_path(f1)
    assert u1.name == "clip_2.mp4"

    # force_ext
    p = Path("video.mov")
    assert force_ext(p, ".mp4") == Path("video.mp4")

    # resolve_tool override
    fake_tool = temp_dir / "my_custom_ffmpeg"
    fake_tool.touch()
    fake_tool.chmod(0o755)
    res = resolve_tool("ffmpeg", override=str(fake_tool))
    assert res == fake_tool.resolve()


# -----------------------------------------------------------------------------
# 3. Hardware Test
# -----------------------------------------------------------------------------
def test_hardware() -> None:
    hw = detect_hardware()
    assert hw.ffmpeg_path.is_file(), "FFmpeg binary must exist"
    assert hw.ffprobe_path.is_file(), "FFprobe binary must exist"

    # Nonsense encoder returns False
    ok, _ = test_encoder(hw.ffmpeg_path, "definitely_not_a_real_encoder_12345")
    assert ok is False

    # run_self_test
    dirs = get_app_dirs()
    report = run_self_test(hw, dirs)
    assert self_test_ok(report), "Fatal self-test items must pass"


# -----------------------------------------------------------------------------
# 4. Cache Test
# -----------------------------------------------------------------------------
def test_cache(temp_dir: Path) -> None:
    cache = AnalysisCache(temp_dir / "cache")
    dummy_vid = temp_dir / "dummy_video.mp4"
    dummy_vid.touch()

    vinfo = VideoInfo(
        path=dummy_vid,
        duration=10.0,
        width=1280,
        height=720,
        fps=30.0,
        video_codec="h264",
        audio_codec="aac",
        has_audio=True,
        size_bytes=1024,
    )
    tr = Transcript(language="en", segments=[])
    af = AudioFeatures(
        hop_s=0.1,
        duration=10.0,
        rms_db=np.zeros(100, dtype=np.float32),
        silent=np.zeros(100, dtype=bool),
        spikes=np.zeros(100, dtype=bool),
        onset=np.zeros(100, dtype=np.float32),
    )
    # Include NaN in face arrays
    cx = np.full(20, np.nan, dtype=np.float32)
    cx[5] = 0.5
    vf = VisualFeatures(
        step_s=0.5,
        duration=10.0,
        frame_w=1280,
        frame_h=720,
        motion=np.zeros(20, dtype=np.float32),
        cuts=[],
        face_cx=cx,
        face_cy=np.copy(cx),
        face_w=np.copy(cx),
        face_h=np.copy(cx),
        face_backend="none",
    )
    res = AnalysisResult(
        video=vinfo,
        transcript=tr,
        audio=af,
        visual=vf,
        whisper_model="base",
        language_hint="en",
        pipeline_version=PIPELINE_VERSION,
        created_at=time.time(),
    )

    cache.save(res, "en")
    loaded = cache.load(dummy_vid, "base", "en")
    assert loaded is not None, "Cache load failed"
    assert math.isnan(loaded.visual.face_cx[0]), "NaN array values must round-trip"
    assert loaded.visual.face_cx[5] == 0.5

    # Miss after mtime update
    time.sleep(0.01)
    dummy_vid.touch()
    assert cache.load(dummy_vid, "base", "en") is None, "Cache should miss after mtime change"

    # Clear
    cache.save(res, "en")
    n = cache.clear_all()
    assert n >= 1
    assert cache.load(dummy_vid, "base", "en") is None


# -----------------------------------------------------------------------------
# 5. Events & Workers Test
# -----------------------------------------------------------------------------
def test_events_and_workers() -> None:
    bridge = UiBridge()
    # 1. Success task
    def success_worker(cancel: CancelToken, emit: Emitter) -> str:
        emit.progress("work", 0.5, "halfway")
        return "all_done"

    t1 = BackgroundTask("test_ok", success_worker, bridge)
    t1.start()
    t1.join(timeout=2.0)
    events = bridge.drain()
    done_ev = [e for e in events if isinstance(e, DoneEvent)]
    assert len(done_ev) == 1, "Exactly one terminal event required"
    assert done_ev[0].payload == "all_done"

    # 2. VVCError task
    def err_worker(cancel: CancelToken, emit: Emitter) -> None:
        raise VVCError("Something went wrong")

    t2 = BackgroundTask("test_err", err_worker, bridge)
    t2.start()
    t2.join(timeout=2.0)
    events2 = bridge.drain()
    err_ev = [e for e in events2 if isinstance(e, ErrorEvent)]
    assert len(err_ev) == 1
    assert "Something went wrong" in err_ev[0].message

    # 3. CancelToken subprocess termination
    token = CancelToken()
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    token.register_process(proc)
    assert proc.poll() is None
    token.cancel()
    time.sleep(0.2)
    assert proc.poll() is not None, "Registered subprocess must be terminated upon cancel"


# -----------------------------------------------------------------------------
# 6. Audio Analysis Test
# -----------------------------------------------------------------------------
def test_audio_analysis() -> None:
    # 10 seconds of 16kHz audio: 9 seconds silence, 1 second loud sine
    sr = 16000
    samples = np.zeros(sr * 10, dtype=np.float32)
    # 5.0 to 6.0 seconds loud 440Hz burst
    t = np.linspace(0, 1.0, sr, endpoint=False)
    samples[sr * 5 : sr * 6] = np.sin(2 * np.pi * 440 * t) * 0.9

    cancel = CancelToken()
    feats = analyze_audio(samples, sr, hop_s=0.1, cancel=cancel)
    assert feats.spikes.any(), "Loud audio burst must produce spikes"
    spike_idx = np.where(feats.spikes)[0]
    # Spikes should occur around 50-60 hops (5.0s-6.0s)
    assert any(45 <= idx <= 65 for idx in spike_idx)

    # Window scoring: loud window vs silent window
    s_loud = window_audio_score(feats, 4.5, 6.5)
    s_silent = window_audio_score(feats, 0.0, 2.0)
    assert s_loud > s_silent, f"Loud window ({s_loud}) must outscore silent window ({s_silent})"


# -----------------------------------------------------------------------------
# 7. Candidates & Scoring Test
# -----------------------------------------------------------------------------
def test_candidates_and_scoring() -> None:
    # Generate 120s synthetic data with words at every second
    dur = 120.0
    words = [Word(f"word{i}.", float(i), float(i) + 0.8) for i in range(120)]
    segs = [Segment(f"Sentence {i}", float(i * 4), float(i * 4 + 3.8), words[i * 4 : (i + 1) * 4]) for i in range(30)]
    tr = Transcript(language="en", segments=segs)
    af = AudioFeatures(
        hop_s=0.1,
        duration=dur,
        rms_db=np.full(int(dur / 0.1), -25.0, dtype=np.float32),
        silent=np.zeros(int(dur / 0.1), dtype=bool),
        spikes=np.zeros(int(dur / 0.1), dtype=bool),
        onset=np.zeros(int(dur / 0.1), dtype=np.float32),
    )
    vf = VisualFeatures(
        step_s=0.5,
        duration=dur,
        frame_w=1280,
        frame_h=720,
        motion=np.zeros(int(dur / 0.5), dtype=np.float32),
        cuts=[20.0, 40.0, 60.0, 80.0, 100.0],
        face_cx=np.full(int(dur / 0.5), 0.5, dtype=np.float32),
        face_cy=np.full(int(dur / 0.5), 0.5, dtype=np.float32),
        face_w=np.full(int(dur / 0.5), 0.2, dtype=np.float32),
        face_h=np.full(int(dur / 0.5), 0.3, dtype=np.float32),
        face_backend="none",
    )
    vinfo = VideoInfo(
        path=Path("synthetic.mp4"),
        duration=dur,
        width=1280,
        height=720,
        fps=30.0,
        video_codec="h264",
        audio_codec="aac",
        has_audio=True,
        size_bytes=1000,
    )
    anl = AnalysisResult(
        video=vinfo,
        transcript=tr,
        audio=af,
        visual=vf,
        whisper_model="base",
        language_hint="en",
        pipeline_version=PIPELINE_VERSION,
        created_at=time.time(),
    )

    cands = generate_candidates(tr, af, vf, dur, min_len=15.0, max_len=30.0)
    assert len(cands) > 0
    assert all(15.0 <= (c.end - c.start) <= 30.5 for c in cands)
    assert all(0.0 <= c.start and c.end <= dur for c in cands)

    # 2,000 candidates scoring benchmark (< 5s)
    synthetic_2000 = [Candidate(start=float(i % 90), end=float((i % 90) + 20), boundary_quality=0.8) for i in range(2000)]
    settings = AnalysisSettings(min_duration=15.0, max_duration=30.0, top_n=5, min_score=50)

    t0 = time.time()
    scored = score_candidates(synthetic_2000, anl, settings, llm=None, cancel=CancelToken())
    score_elapsed = time.time() - t0
    assert score_elapsed < 5.0, f"Scoring 2,000 candidates took {score_elapsed:.2f}s (must be < 5.0s)"

    # NMS & Top-N
    top_clips = select_top(scored, top_n=5, min_score=50, max_overlap=0.25)
    assert len(top_clips) <= 5
    for i in range(len(top_clips)):
        for j in range(i + 1, len(top_clips)):
            overlap = max(0.0, min(top_clips[i].end, top_clips[j].end) - max(top_clips[i].start, top_clips[j].start))
            ratio = overlap / min(top_clips[i].duration, top_clips[j].duration)
            assert ratio <= 0.25, f"Overlap {ratio:.2f} exceeded threshold 0.25"


# -----------------------------------------------------------------------------
# 8. Visual Analysis Test
# -----------------------------------------------------------------------------
def test_visual_analysis(temp_dir: Path, ffmpeg_bin: Path) -> None:
    clip_path = temp_dir / "vis_clip.mp4"
    # Generate 5s 640x360 lavfi video
    cmd = [
        str(ffmpeg_bin), "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=10",
        "-t", "5", "-pix_fmt", "yuv420p", str(clip_path)
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

    vinfo = VideoInfo(
        path=clip_path,
        duration=5.0,
        width=640,
        height=360,
        fps=10.0,
        video_codec="h264",
        audio_codec=None,
        has_audio=False,
        size_bytes=clip_path.stat().st_size,
    )

    cancel = CancelToken()
    vf = analyze_visual(clip_path, vinfo, temp_dir / "models", temp_dir / "assets", cancel=cancel)
    assert vf.duration == 5.0
    assert len(vf.motion) == len(vf.face_cx)
    assert vf.face_backend in ("yunet", "haar", "none")


# -----------------------------------------------------------------------------
# 9. Text Hook Scorer Test
# -----------------------------------------------------------------------------
def test_text_scorer() -> None:
    # Hooky opening with question & numbers vs dull filler
    hooky_tr = Transcript("en", [
        Segment("Why did 3 million people suddenly quit their jobs?", 0.0, 4.0, [
            Word("Why", 0.1, 0.4),
            Word("did", 0.5, 0.7),
            Word("3", 0.8, 1.0),
            Word("million", 1.1, 1.5),
            Word("people", 1.6, 2.0),
            Word("suddenly", 2.1, 2.5),
            Word("quit", 2.6, 2.9),
            Word("their", 3.0, 3.2),
            Word("jobs?", 3.3, 3.8),
        ])
    ])
    dull_tr = Transcript("en", [
        Segment("Um, so yeah, basically this happened yesterday.", 0.0, 4.0, [
            Word("Um,", 0.1, 0.5),
            Word("so", 0.6, 0.8),
            Word("yeah,", 0.9, 1.2),
            Word("basically", 1.3, 1.8),
            Word("this", 1.9, 2.1),
            Word("happened", 2.2, 2.7),
            Word("yesterday.", 2.8, 3.5),
        ])
    ])

    s_hook = TextScorer(hooky_tr).score(0.0, 4.0)
    s_dull = TextScorer(dull_tr).score(0.0, 4.0)
    assert s_hook.score > s_dull.score, f"Hooky ({s_hook.score}) should outscore dull ({s_dull.score})"

    # OllamaClient unreachable does not raise
    client = OllamaClient("http://127.0.0.1:54321", "nonexistent-model", lambda m: None)
    assert client.available() is False


# -----------------------------------------------------------------------------
# 10. Reframe Test
# -----------------------------------------------------------------------------
def test_reframe(temp_dir: Path, ffmpeg_bin: Path) -> None:
    # 1920x1080 -> 9:16, 4:5, 1:1
    for ar in ("9:16 Vertical", "4:5 Vertical", "1:1 Square"):
        # crop-to-fill
        filt, w, h = static_reframe(ar, "Crop to fill", 1920, 1080)
        assert w % 2 == 0 and h % 2 == 0, f"Dimensions {w}x{h} must be even"

        # fit-with-pad
        filt_pad, w_pad, h_pad = static_reframe(ar, "Fit with bars", 1920, 1080)
        assert w_pad % 2 == 0 and h_pad % 2 == 0

    # compute_crop_path & piecewise_linear_expr
    points = [(0.0, 100.0), (1.0, 150.0), (2.0, 200.0)]
    expr = piecewise_linear_expr(points)
    assert "if(" in expr

    # Test real FFmpeg crop using expression
    clip_path = temp_dir / "crop_test.mp4"
    out_crop = temp_dir / "crop_out.mp4"
    subprocess.run([
        str(ffmpeg_bin), "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=10",
        "-t", "1", "-pix_fmt", "yuv420p", str(clip_path)
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

    test_filt = f"crop=w=200:h=360:x='{expr}':y=0"
    cmd_crop = [str(ffmpeg_bin), "-y", "-i", str(clip_path), "-vf", test_filt, "-c:v", "libx264", str(out_crop)]
    subprocess.run(cmd_crop, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    assert out_crop.is_file() and out_crop.stat().st_size > 0


# -----------------------------------------------------------------------------
# 11. Captions Test
# -----------------------------------------------------------------------------
def test_captions(temp_dir: Path, ffmpeg_bin: Path) -> None:
    ass_path = temp_dir / "test_subs.ass"
    words = [
        Word("LOOK", 0.0, 0.5),
        Word("AT", 0.6, 1.0),
        Word("THIS", 1.1, 2.0),
    ]
    style = CaptionStyle(
        primary_color="#FFFFFF",
        highlight_color="#FFD400",
        outline_color="#000000",
        uppercase=True,
    )
    tr = Transcript("en", [Segment("LOOK AT THIS", 0.0, 2.0, words)])
    build_ass(tr, 0.0, 2.0, 1080, 1920, style, ass_path)
    content = ass_path.read_text(encoding="utf-8")
    assert "[Script Info]" in content
    assert "[V4+ Styles]" in content
    assert "[Events]" in content
    assert "LOOK" in content

    # Test subtitle filter string
    filt_name = subtitles_filter("test_subs.ass")
    assert "subtitles=" in filt_name


# -----------------------------------------------------------------------------
# 12. Full Multi-Format Export Integration Test
# -----------------------------------------------------------------------------
def test_export_integration(temp_dir: Path, ffmpeg_bin: Path, ffprobe_bin: Path) -> None:
    # Generate 20s 1280x720 video with sine audio
    src_video = temp_dir / "test_source_20s.mp4"
    subprocess.run([
        str(ffmpeg_bin), "-y",
        "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000",
        "-t", "20",
        "-c:v", "libx264", "-c:a", "aac",
        "-pix_fmt", "yuv420p",
        str(src_video)
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

    vinfo = probe(ffprobe_bin, src_video)
    hw = detect_hardware()

    # Create synthetic approved ScoredClip
    clip = ScoredClip(
        id=1,
        rank=1,
        final_score=88,
        start=2.0,
        end=10.0,
        text_score=85.0,
        audio_score=85.0,
        visual_score=90.0,
        sentiment=0.5,
        wpm=150.0,
        boundary_quality=0.9,
        hook_text="Synthetic viral test hook line",
        text="Synthetic viral test hook line and full clip content",
        hook_mode="heuristic",
        approved=True,
    )

    tr = Transcript("en", [
        Segment("Synthetic viral test hook line", 2.0, 10.0, [
            Word("Synthetic", 2.0, 3.0),
            Word("viral", 3.1, 4.0),
            Word("test", 4.1, 5.0),
            Word("hook", 5.1, 6.0),
            Word("line", 6.1, 7.0),
        ])
    ])

    vf = VisualFeatures(
        step_s=0.5,
        duration=20.0,
        frame_w=1280,
        frame_h=720,
        motion=np.zeros(40, dtype=np.float32),
        cuts=[],
        face_cx=np.full(40, 0.5, dtype=np.float32),
        face_cy=np.full(40, 0.5, dtype=np.float32),
        face_w=np.full(40, 0.2, dtype=np.float32),
        face_h=np.full(40, 0.3, dtype=np.float32),
        face_backend="none",
    )

    out_dir = temp_dir / "exports"
    out_dir.mkdir(parents=True, exist_ok=True)

    test_formats = [
        # (ext, aspect, reframe, fast_copy, captions)
        (".mp4", "9:16", "crop-to-fill", False, True),
        (".mov", "Original", "crop-to-fill", True, False),
        (".mkv", "Original", "crop-to-fill", False, False),
        (".avi", "Original", "crop-to-fill", False, False),
        (".webm", "Original", "crop-to-fill", False, False),
    ]

    emitter = Emitter("export", lambda e: None)
    cancel = CancelToken()

    for ext, aspect, fit, fast_copy, captions in test_formats:
        settings = ExportSettings(
            output_dir=out_dir,
            ext=ext,
            quality=1,
            fast_copy=fast_copy,
            aspect=aspect,
            fit=fit,
            face_aware=True,
            captions=captions and hw.has_subtitles_filter,
            use_hw_encoder=False,
            name_template="clip_{rank:02d}_{score}" + ext,
        )

        results = export_clips(
            video=vinfo,
            clips=[clip],
            settings=settings,
            transcript=tr,
            visual=vf,
            hw=hw,
            emit=emitter,
            cancel=cancel,
        )
        assert len(results) == 1, f"Export failed for {ext}"
        res = results[0]
        assert res.ok is True, f"Export failed for {ext}: {res.error}"
        assert res.path is not None and res.path.is_file(), f"Output file missing for {ext}"
        assert res.path.stat().st_size > 0

        # Duration verification
        actual_tol = 3.0 if fast_copy else 1.5
        verify_output(ffprobe_bin, res.path, expected_duration=8.0, tolerance=actual_tol)

    # Verify no .part leftover files
    part_files = list(out_dir.glob("*.part*"))
    assert len(part_files) == 0, f"Found leftover partial files: {part_files}"

    # Verify report files
    csv_report = out_dir / "viral_report.csv"
    json_report = out_dir / "viral_report.json"
    assert csv_report.is_file(), "viral_report.csv was not written"
    assert json_report.is_file(), "viral_report.json was not written"


# -----------------------------------------------------------------------------
# 13. Export Cancellation Test
# -----------------------------------------------------------------------------
def test_export_cancellation(temp_dir: Path, ffmpeg_bin: Path, ffprobe_bin: Path) -> None:
    src_video = temp_dir / "cancel_source.mp4"
    subprocess.run([
        str(ffmpeg_bin), "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25",
        "-t", "10", "-pix_fmt", "yuv420p", str(src_video)
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

    vinfo = probe(ffprobe_bin, src_video)
    hw = detect_hardware()

    clip1 = ScoredClip(id=1, rank=1, final_score=90, start=1.0, end=4.0, text_score=80.0, audio_score=80.0, visual_score=80.0, sentiment=0.0, wpm=100.0, boundary_quality=0.8, hook_text="h1", text="t1", hook_mode="heuristic", approved=True)
    clip2 = ScoredClip(id=2, rank=2, final_score=80, start=4.0, end=8.0, text_score=80.0, audio_score=80.0, visual_score=80.0, sentiment=0.0, wpm=100.0, boundary_quality=0.8, hook_text="h2", text="t2", hook_mode="heuristic", approved=True)

    cancel = CancelToken()
    out_dir = temp_dir / "cancel_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    settings = ExportSettings(output_dir=out_dir, ext=".mp4", quality=1, fast_copy=False, aspect="Original", fit="crop-to-fill", face_aware=False, captions=False, use_hw_encoder=False)

    # Cancel immediately on first progress callback
    def on_event(ev: Event) -> None:
        if ev.kind == "export" and getattr(ev, "fraction", 0) > 0.05:
            cancel.cancel()

    emitter = Emitter("export", on_event)
    from vvc.models import Cancelled
    try:
        export_clips(vinfo, [clip1, clip2], settings, None, None, hw, emitter, cancel)
    except Cancelled:
        pass

    # Assert no .part files left
    assert len(list(out_dir.glob("*.part*"))) == 0, "Partial files remained after cancel"


# -----------------------------------------------------------------------------
# 14. Hardware Fallback Test
# -----------------------------------------------------------------------------
def test_hardware_fallback(temp_dir: Path, ffmpeg_bin: Path, ffprobe_bin: Path) -> None:
    src_video = temp_dir / "hw_fallback_src.mp4"
    subprocess.run([
        str(ffmpeg_bin), "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25",
        "-t", "5", "-pix_fmt", "yuv420p", str(src_video)
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

    vinfo = probe(ffprobe_bin, src_video)
    hw = detect_hardware()

    clip = ScoredClip(id=1, rank=1, final_score=90, start=1.0, end=4.0, text_score=80.0, audio_score=80.0, visual_score=80.0, sentiment=0.0, wpm=100.0, boundary_quality=0.8, hook_text="h", text="t", hook_mode="heuristic", approved=True)
    out_dir = temp_dir / "fallback_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    settings = ExportSettings(output_dir=out_dir, ext=".mp4", quality=1, fast_copy=False, aspect="Original", fit="crop-to-fill", face_aware=False, captions=False, use_hw_encoder=True)

    # Monkeypatch select_video_encoder to return a bogus hardware encoder that fails
    import vvc.media.export as exp_mod
    from vvc.hardware import EncoderChoice

    orig_select = exp_mod.select_video_encoder

    def _bogus_select(ext: str, hw: HardwareInfo, use_hw: bool, available: frozenset[str]) -> EncoderChoice:
        if use_hw:
            return EncoderChoice(name="nonexistent_gpu_encoder", hardware=True)
        return orig_select(ext, hw, False, available)

    with patch.object(exp_mod, "select_video_encoder", side_effect=_bogus_select):
        results = exp_mod.export_clips(vinfo, [clip], settings, None, None, hw, Emitter("export", lambda e: None), CancelToken())
        assert len(results) == 1
        res = results[0]
        # Should have successfully fallen back to software libx264
        assert res.ok is True, f"Hardware fallback failed: {res.error}"
        assert res.encoder == "libx264"
        assert any("fallback" in note.lower() for note in res.notes)


# -----------------------------------------------------------------------------
# 15. GUI Smoke Test
# -----------------------------------------------------------------------------
def test_gui() -> None:
    try:
        import tkinter as tk
        test_tk = tk.Tk()
        test_tk.withdraw()
        test_tk.destroy()
    except Exception as e:
        raise unittest.SkipTest(f"No graphical display available ({e})") from e

    from vvc.gui.app import App
    app = App()
    t_end = time.time() + 1.2
    while time.time() < t_end:
        app.update()
        time.sleep(0.05)

    for tab in ["1 · Source", "2 · Analyze", "3 · Review", "4 · Export", "1 · Source"]:
        app.show_tab(tab)
        app.update()

    app.destroy()


# -----------------------------------------------------------------------------
# Main Runner
# -----------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description="VVC Comprehensive Smoke & Integration Test Suite")
    parser.add_argument("--quick", action="store_true", help="Run unit tests only (fast)")
    parser.add_argument("--with-gui", action="store_true", help="Include GUI lifecycle smoke test")
    parser.add_argument("--with-whisper", action="store_true", help="Include real Whisper transcription test")
    parser.add_argument("--keep", action="store_true", help="Keep temporary test output directory")
    args = parser.parse_args()

    temp_base = Path(tempfile.mkdtemp(prefix="vvc_smoke_"))
    print(f"=== Running Viral Video Clipper Test Suite (scratch: {temp_base}) ===")

    hw = detect_hardware()
    ffmpeg_bin = hw.ffmpeg_path
    ffprobe_bin = hw.ffprobe_path

    # Core Unit Tests
    run_test_fn("1. models/config", test_models_and_config, temp_base)
    run_test_fn("2. platform_utils", test_platform_utils, temp_base)
    run_test_fn("3. hardware", test_hardware)
    run_test_fn("4. cache", test_cache, temp_base)
    run_test_fn("5. events/workers", test_events_and_workers)
    run_test_fn("6. audio analysis", test_audio_analysis)
    run_test_fn("7. candidates & scoring", test_candidates_and_scoring)
    run_test_fn("8. visual analysis", test_visual_analysis, temp_base, ffmpeg_bin)
    run_test_fn("9. text scoring", test_text_scorer)
    run_test_fn("10. reframe logic & expr", test_reframe, temp_base, ffmpeg_bin)
    run_test_fn("11. captions & ASS generation", test_captions, temp_base, ffmpeg_bin)
    run_test_fn("12. AST contracts verification", test_contracts)
    run_test_fn("13. event pump resilience", test_event_pump_resilience)
    run_test_fn(
        "14. settings migration & corruption recovery",
        lambda: (
            test_aspect_migrations(),
            test_fit_migrations(),
            test_load_settings_legacy_json(),
            test_load_settings_corrupted_json(),
            test_round_trip(),
        ),
    )
    run_test_fn(
        "15. timeline performance budgets",
        lambda: (
            test_waveform_downsampling_perf(),
            test_word_snap_perf(),
            test_model_mutation_perf(),
        ),
    )

    if not args.quick:
        # Full Integration Tests
        run_test_fn("16. multi-format export integration", test_export_integration, temp_base, ffmpeg_bin, ffprobe_bin)
        run_test_fn("17. export cancellation & cleanup", test_export_cancellation, temp_base, ffmpeg_bin, ffprobe_bin)
        run_test_fn("18. hardware encoder fallback", test_hardware_fallback, temp_base, ffmpeg_bin, ffprobe_bin)
        run_test_fn("19. reframe matrix & format verification", test_reframe_matrix)

    if args.with_gui:
        from tests.test_export_ui_binding import test_export_ui_binding
        run_test_fn("20. GUI lifecycle smoke test", test_gui)
        run_test_fn("21. export UI controls binding", test_export_ui_binding)

    print("\n=== Test Summary ===")
    print(f"Passed: {PASSED} | Failed: {FAILED} | Skipped: {SKIPPED}")

    if not args.keep:
        shutil.rmtree(temp_base, ignore_errors=True)

    return 1 if FAILED > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
