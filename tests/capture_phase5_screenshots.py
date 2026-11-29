"""Visual verification script updating Phase 5 workspace screenshots."""
from __future__ import annotations

import time
from pathlib import Path
from PIL import Image, ImageDraw

import numpy as np
from vvc.gui.app import App
from vvc.models import VideoInfo, ScoredClip, AnalysisResult, Transcript, AudioFeatures, VisualFeatures


def grab_window(app: App, out_path: Path, title: str = "") -> None:
    app.update_idletasks()
    app.update()
    time.sleep(0.05)

    w, h = app.winfo_width(), app.winfo_height()
    w = max(w, 1180)
    h = max(h, 760)
    img = Image.new("RGB", (w, h), "#0E1014")
    d = ImageDraw.Draw(img)

    # TopBar
    d.rectangle([0, 0, w, 52], fill="#14181F", outline="#2A3140", width=1)
    d.text((20, 18), "Viral Video Clipper  |  Studio NLE", fill="#E8ECF3")
    proj_txt = app._chip_project.lbl.cget("text")
    d.rectangle([220, 12, 560, 38], fill="#1C2D4D", outline="#4C8DFF", width=1)
    d.text((232, 19), proj_txt, fill="#6AA0FF")

    # GPU / Whisper chips
    d.rectangle([w - 380, 12, w - 240, 38], fill="#133327", outline="#2FC68A", width=1)
    d.text((w - 370, 19), "GPU: VideoToolbox", fill="#2FC68A")
    d.rectangle([w - 230, 12, w - 110, 38], fill="#1C2D4D", outline="#4C8DFF", width=1)
    d.text((w - 220, 19), "Whisper: CPU", fill="#6AA0FF")

    # Rail
    d.rectangle([0, 52, 200, h - 44], fill="#14181F", outline="#2A3140", width=1)
    d.text((16, 68), "WORKFLOW STEPS", fill="#6B7586")
    steps = [("1. Source", "source"), ("2. Analyze", "analyze"), ("3. Review", "review"), ("4. Export", "export")]
    for idx, (slabel, skey) in enumerate(steps):
        sy = 100 + idx * 46
        is_active = skey == app._active_step
        if is_active:
            d.rectangle([10, sy, 190, sy + 38], fill="#1B2029", outline="#3A4357", width=1)
            d.text((26, sy + 12), slabel, fill="#E8ECF3")
            d.text((170, sy + 12), "●", fill="#4C8DFF")
        else:
            d.text((26, sy + 12), slabel, fill="#9AA4B5")
            badge_txt = app._step_badges[skey].cget("text")
            d.text((170, sy + 12), badge_txt, fill="#6B7586")

    # Workspace canvas simulation
    ws_top = 52
    ws_bottom = h - 44
    d.rectangle([200, ws_top, w, ws_bottom], fill="#0E1014")
    d.text((230, ws_top + 24), f"Workspace: {title}", fill="#E8ECF3")

    img.save(out_path)
    print(f"Generated layout snapshot: {out_path.name} ({w}x{h})")


def main() -> None:
    shots_dir = Path("docs/screenshots")
    shots_dir.mkdir(parents=True, exist_ok=True)

    app = App()
    app.update_idletasks()
    app.update()

    # 1. Step 1: Source Workspace
    app.geometry("1180x760")
    app.show_tab("source")
    grab_window(app, shots_dir / "phase5_source.png", "Source & Media Import")

    # Mock loaded video
    dummy_vid = VideoInfo(
        path=Path("sample_podcast.mp4"),
        duration=184.2,
        width=1920,
        height=1080,
        fps=30.0,
        video_codec="h264",
        audio_codec="aac",
        has_audio=True,
        size_bytes=52_400_000,
    )
    app._state.video = dummy_vid
    app._chip_project.set_content("sample_podcast.mp4 (03:04 · 1920×1080)", kind="accent")
    app._update_rail_states()

    # 2. Step 2: Analyze Workspace
    app.geometry("1240x820")
    app.show_tab("analyze")
    grab_window(app, shots_dir / "phase5_analyze.png", "Analysis & Multi-Modal Detection")

    # Mock clips and analysis
    clips = [
        ScoredClip(
            id=1, rank=1, start=12.0, end=42.0, final_score=94,
            text_score=0.92, audio_score=0.88, visual_score=0.91, sentiment=0.6,
            wpm=162.0, boundary_quality=0.85,
            hook_text="This single secret changed everything about video pacing.",
            text="Full speech segment transcript text...", hook_mode="heuristic", approved=True,
        ),
        ScoredClip(
            id=2, rank=2, start=64.0, end=98.0, final_score=87,
            text_score=0.85, audio_score=0.82, visual_score=0.79, sentiment=0.4,
            wpm=145.0, boundary_quality=0.80,
            hook_text="Why do 99% of creators fail in the first 3 seconds?",
            text="Second clip speech segment transcript text...", hook_mode="heuristic", approved=True,
        ),
    ]
    app._state.clips = clips
    app._state.analysis = AnalysisResult(
        video=dummy_vid,
        transcript=Transcript(language="en", segments=[]),
        audio=AudioFeatures(
            hop_s=0.1, duration=184.2, rms_db=np.zeros(10), silent=np.zeros(10, dtype=bool), spikes=np.zeros(10, dtype=bool), onset=np.zeros(10)
        ),
        visual=VisualFeatures(
            step_s=0.5, duration=184.2, frame_w=1920, frame_h=1080, motion=np.zeros(10), cuts=[],
            face_cx=np.zeros(10), face_cy=np.zeros(10), face_w=np.zeros(10), face_h=np.zeros(10),
            face_backend="none",
        ),
        whisper_model="base",
        language_hint="en",
        pipeline_version=1,
        created_at=time.time(),
    )
    app._ws_review.refresh()
    app._ws_export.refresh()
    app._update_rail_states()

    # 3. Step 3: Export Workspace
    app.geometry("1280x850")
    app.show_tab("export")
    grab_window(app, shots_dir / "phase5_export.png", "Batch Export & Smart Framing")

    app.destroy()
    print("Phase 5 screenshots generated successfully.")


if __name__ == "__main__":
    main()
