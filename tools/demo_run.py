#!/usr/bin/env python3
"""End-to-End Walkthrough Demo Script for Viral Video Clipper.

Runs an automated end-to-end studio pipeline on a synthetic 3-minute video:
1. Source: Generate 3-minute 1920x1080 video with audio & probe container.
2. Analyze: Run multi-modal feature extraction with injected speech transcriber & viral ranking.
3. Review: Triage candidates, approve Top 3 clips, and nudge/snap boundaries.
4. Export: Render 9:16 vertical clips with face-aware framing and burned karaoke subtitles.
5. Verification: Assert dimensions, codecs, container signatures, and reports via ffprobe.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# Ensure viral-video-clipper root is on sys.path
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vvc.config import default_settings
from vvc.core.events import CancelToken, Emitter, ProgressFn
from vvc.core.pipeline import AnalysisPipeline
from vvc.hardware import detect_hardware
from vvc.media.export import export_clips, verify_output
from vvc.media.probe import probe
from vvc.models import (
    AnalysisSettings,
    ExportSettings,
    ScoredClip,
    Segment,
    Transcript,
    Word,
)
from vvc.platform_utils import AppDirs, resolve_tool


class MockSpeechTranscriber:
    """Fast, reliable synthetic transcriber with rich spoken dialogue across 180 seconds."""

    name: str = "mock-dialogue"

    def transcribe(
        self,
        wav_path: Path,
        language: str | None,
        cancel: CancelToken,
        on_progress: ProgressFn | None = None,
        **kwargs: Any,
    ) -> Transcript:
        if on_progress:
            on_progress(0.5, "Transcribing dialogue...")

        # Rich conversation segments with viral keywords, questions, and numbers
        phrases = [
            (3.0, 18.0, "Why does everyone get this completely wrong? Here is the secret truth."),
            (22.0, 38.0, "The number one reason startups fail in the first 3 years is cash flow."),
            (45.0, 62.0, "Imagine discovering that 90 percent of your daily habits are holding you back."),
            (70.0, 88.0, "This single technique changed everything about how we design video algorithms."),
            (95.0, 115.0, "Stop doing this immediately if you want your content to reach millions of viewers."),
            (122.0, 142.0, "How much money do the top creators actually make per million views?"),
            (150.0, 172.0, "The final takeaway is simple: consistency beats perfection every single time."),
        ]

        segments: list[Segment] = []
        for s_start, s_end, text in phrases:
            words_raw = text.split()
            dt = (s_end - s_start) / max(1, len(words_raw))
            words: list[Word] = []
            for i, w in enumerate(words_raw):
                w_t0 = round(s_start + i * dt, 2)
                w_t1 = round(w_t0 + dt * 0.85, 2)
                words.append(Word(text=w, start=w_t0, end=w_t1, prob=0.99))
            segments.append(Segment(text=text, start=s_start, end=s_end, words=words))

        if on_progress:
            on_progress(1.0, "Transcription complete")

        return Transcript(language="en", segments=segments)


def run_demo() -> int:
    t0_all = time.time()
    print("=" * 72)
    print(" Viral Video Clipper — Automated End-to-End Studio Walkthrough")
    print("=" * 72)

    checklist: list[tuple[str, bool, str]] = []

    with tempfile.TemporaryDirectory() as td:
        temp_dir = Path(td)
        src_video = temp_dir / "demo_podcast_3m.mp4"
        out_dir = temp_dir / "exported_clips"
        out_dir.mkdir(parents=True, exist_ok=True)

        ffmpeg_bin = resolve_tool("ffmpeg") or Path("ffmpeg")
        ffprobe_bin = resolve_tool("ffprobe") or Path("ffprobe")

        # --------------------------------------------------------------------
        # Stage 1: Source (Generate 3-minute video & probe)
        # --------------------------------------------------------------------
        print("\n[Stage 1/5] Source: Generating 3-minute synthetic 1920x1080 video...")
        t0 = time.time()
        cmd = [
            str(ffmpeg_bin),
            "-y",
            "-f", "lavfi",
            "-i", "testsrc=size=1920x1080:rate=25:duration=180",
            "-f", "lavfi",
            "-i", "sine=frequency=440:duration=180",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            str(src_video),
        ]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if res.returncode != 0:
            print("  FAIL: FFmpeg video generation failed")
            return 1

        vinfo = probe(ffprobe_bin, src_video)
        probe_ok = (vinfo.width == 1920 and vinfo.height == 1080 and abs(vinfo.duration - 180.0) < 1.0)
        checklist.append(("1. Source Ingest & Container Probe (1920x1080, 180s)", probe_ok, f"{time.time() - t0:.2f}s"))
        print(f"  ✓ Probed: {vinfo.width}x{vinfo.height}, {vinfo.duration:.1f}s, codec={vinfo.video_codec}")

        # --------------------------------------------------------------------
        # Stage 2: Analyze (Multi-modal AI Pipeline with Injected Transcriber)
        # --------------------------------------------------------------------
        print("\n[Stage 2/5] Analyze: Executing multi-modal analysis pipeline...")
        t0 = time.time()
        settings = default_settings()
        hw = detect_hardware(settings)
        dirs = AppDirs(
            config=temp_dir / "config",
            cache=temp_dir / "cache",
            logs=temp_dir / "logs",
            models=temp_dir / "models",
            temp=temp_dir / "tmp",
        )
        for d in (dirs.config, dirs.cache, dirs.logs, dirs.models, dirs.temp):
            d.mkdir(parents=True, exist_ok=True)

        ana_settings = AnalysisSettings(
            min_duration=12.0,
            max_duration=35.0,
            top_n=10,
            min_score=30,
            whisper_model="base",
            device="cpu",
            language="en",
            use_llm=False,
        )

        pipeline = AnalysisPipeline(
            hw=hw,
            settings=ana_settings,
            dirs=dirs,
            cache=None,
            emit=Emitter("analyze", lambda e: None),
            cancel=CancelToken(),
            transcriber=MockSpeechTranscriber(),
        )

        analysis = pipeline.analyze(src_video)
        scored_clips = pipeline.rank(analysis)
        analyze_ok = (len(scored_clips) >= 3 and analysis.transcript is not None)
        checklist.append((f"2. Multi-Modal Analysis & Ranking ({len(scored_clips)} viral clips found)", analyze_ok, f"{time.time() - t0:.2f}s"))
        print(f"  ✓ Discovered {len(scored_clips)} candidate clips (Top score: {scored_clips[0].final_score}/100)")

        # --------------------------------------------------------------------
        # Stage 3: Review (Triage & Approve Top 3 Clips)
        # --------------------------------------------------------------------
        print("\n[Stage 3/5] Review: Triaging and approving Top 3 clips...")
        t0 = time.time()
        top3 = scored_clips[:3]
        approved_clips: list[ScoredClip] = []
        for i, clip in enumerate(top3):
            # Nudge start time slightly on clip #1 to simulate user trim adjustment
            start_nudge = clip.start + (0.5 if i == 0 else 0.0)
            approved = ScoredClip(
                id=clip.id,
                rank=i + 1,
                start=start_nudge,
                end=clip.end,
                final_score=clip.final_score,
                text_score=clip.text_score,
                audio_score=clip.audio_score,
                visual_score=clip.visual_score,
                sentiment=clip.sentiment,
                wpm=clip.wpm,
                boundary_quality=clip.boundary_quality,
                hook_text=clip.hook_text,
                text=clip.text,
                hook_mode=clip.hook_mode,
                approved=True,
            )
            approved_clips.append(approved)
            print(f"  ✓ Approved Clip #{approved.rank} (Score: {approved.final_score}) [{approved.start:.1f}s -> {approved.end:.1f}s]: '{approved.hook_text[:45]}...'")

        checklist.append(("3. Review Workspace Triage & Boundary Trimming", len(approved_clips) == 3, f"{time.time() - t0:.2f}s"))

        # --------------------------------------------------------------------
        # Stage 4: Export (9:16 Vertical, Face-Aware, Burned Subtitles)
        # --------------------------------------------------------------------
        print("\n[Stage 4/5] Export: Rendering 9:16 Vertical clips with face-aware framing & captions...")
        t0 = time.time()
        exp_settings = ExportSettings(
            output_dir=out_dir,
            ext=".mp4",
            quality=1,
            fast_copy=False,
            aspect="9:16 Vertical",
            fit="Crop to fill",
            face_aware=True,
            captions=hw.has_subtitles_filter,
            use_hw_encoder=hw.h264_encoder.hardware,
        )

        results = export_clips(
            video=vinfo,
            clips=approved_clips,
            settings=exp_settings,
            transcript=analysis.transcript,
            visual=analysis.visual,
            hw=hw,
            emit=Emitter("export", lambda e: None),
            cancel=CancelToken(),
        )

        export_ok = (len(results) == 3 and all(r.ok and r.path is not None and r.path.exists() for r in results))
        checklist.append(("4. Batch Export 9:16 Vertical with Captions", export_ok, f"{time.time() - t0:.2f}s"))

        # --------------------------------------------------------------------
        # Stage 5: Output Verification & Report Inspection
        # --------------------------------------------------------------------
        print("\n[Stage 5/5] Verify: Validating exported media files and viral reports...")
        t0 = time.time()
        verify_all_ok = True
        for r in results:
            assert r.path is not None
            out_info = probe(ffprobe_bin, r.path)
            # Verify dimensions 606x1080 (1920x1080 cropped to 9:16)
            dim_ok = (out_info.width == 606 and out_info.height == 1080)
            audio_ok = out_info.has_audio
            dur_ok = out_info.duration > 0
            # Run formal integrity verifier
            verify_output(ffprobe_bin, r.path, ext=".mp4", has_audio=True, mode="encode", expect_size=(606, 1080))
            if not (dim_ok and audio_ok and dur_ok):
                verify_all_ok = False
            print(f"  ✓ Verified '{r.path.name}': {out_info.width}x{out_info.height}, duration={out_info.duration:.2f}s, encoder={r.encoder}")

        # Check viral_report.csv and viral_report.json
        csv_file = out_dir / "viral_report.csv"
        json_file = out_dir / "viral_report.json"
        reports_ok = csv_file.exists() and json_file.exists() and csv_file.stat().st_size > 50 and json_file.stat().st_size > 50
        checklist.append(("5. Output Video Integrity & CSV/JSON Reports", verify_all_ok and reports_ok, f"{time.time() - t0:.2f}s"))

    # ------------------------------------------------------------------------
    # Final Summary Checklist
    # ------------------------------------------------------------------------
    print("\n" + "=" * 72)
    print(" Studio Pipeline Walkthrough Checklist")
    print("=" * 72)
    all_passed = True
    for name, ok, elapsed in checklist:
        status_str = "PASS" if ok else "FAIL"
        if not ok:
            all_passed = False
        print(f"[{status_str:4s}] {name:<56} ({elapsed})")

    total_elapsed = time.time() - t0_all
    print("-" * 72)
    print(f"Result: {'ALL 5 STAGES PASSED' if all_passed else 'SOME STAGES FAILED'} in {total_elapsed:.2f}s")
    print("=" * 72)

    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(run_demo())
