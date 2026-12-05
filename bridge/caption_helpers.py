"""Bridge helpers for captions.events, captions.exact_frame, and word-edit patching."""
from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from vvc.config import _parse_caption_style
from vvc.languages import is_cjk_language, is_rtl_language
from vvc.media.captions import build_ass, default_caption_font, plan_caption_events, subtitles_filter
from vvc.media.reframe import final_size, preview_filter
from vvc.models import Segment, Transcript, VVCError, Word


def compute_transcript_hash(transcript: Transcript) -> str:
    """Return a stable SHA-256 hex digest of transcript language and word timings/texts."""
    h = hashlib.sha256()
    h.update(str(transcript.language).encode("utf-8"))
    for seg in transcript.segments:
        h.update(b"\nS:")
        for w in seg.words:
            h.update(f"{w.text}|{w.start:.4f}|{w.end:.4f};".encode("utf-8"))
    return h.hexdigest()[:24]


def compute_caption_events_key(
    *,
    transcript_hash: str,
    t0: float,
    t1: float,
    video_w: int,
    video_h: int,
    aspect: str,
    fit: str,
    output_height: int,
    raw_style: dict[str, Any] | None,
    word_edits: dict[str, str] | None,
) -> str:
    """Compute cache key from ONLY inputs that change caption events (excludes position/colors)."""
    style = _parse_caption_style(raw_style) if isinstance(raw_style, dict) else _parse_caption_style({})
    key_obj = {
        "v": 1,
        "th": transcript_hash,
        "t0": round(float(t0), 4),
        "t1": round(float(t1), 4),
        "vw": int(video_w),
        "vh": int(video_h),
        "aspect": str(aspect),
        "fit": str(fit),
        "oh": int(output_height),
        "wpl": int(style.words_per_line),
        "sr": round(float(style.size_ratio), 4),
        "uc": bool(style.uppercase),
        "haw": bool(style.highlight_active_word),
        "font": str(style.font),
        "we": sorted((str(k), str(v)) for k, v in word_edits.items()) if word_edits else [],
    }
    raw = json.dumps(key_obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


def precompute_caption_events_for_clips(
    *,
    transcript: Transcript,
    clips: list[Any],
    video_w: int,
    video_h: int,
    aspect: str,
    fit: str,
    output_height: int,
    raw_style: dict[str, Any] | None,
    word_edits: dict[str, str] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Compute caption event payloads for all clips.

    Returns (disk_entries_by_key, renderer_payloads_by_clip_id).
    """
    th = compute_transcript_hash(transcript)
    disk_entries: dict[str, dict[str, Any]] = {}
    by_clip_id: dict[str, dict[str, Any]] = {}
    for clip in clips:
        key = compute_caption_events_key(
            transcript_hash=th,
            t0=clip.start,
            t1=clip.end,
            video_w=video_w,
            video_h=video_h,
            aspect=aspect,
            fit=fit,
            output_height=output_height,
            raw_style=raw_style,
            word_edits=word_edits,
        )
        payload = build_caption_events_payload(
            transcript=transcript,
            t0=clip.start,
            t1=clip.end,
            video_w=video_w,
            video_h=video_h,
            aspect=aspect,
            fit=fit,
            output_height=output_height,
            raw_style=raw_style,
            word_edits=word_edits,
        )
        disk_entries[key] = {"clip_id": int(clip.id), "payload": payload}
        by_clip_id[str(int(clip.id))] = {"key": key, **payload}
    return disk_entries, by_clip_id


def apply_word_edits(transcript: Transcript, word_edits: dict[str, str] | None) -> Transcript:
    """Return a copy of transcript with word text replaced by start-time key (timing preserved)."""
    if not word_edits:
        return transcript
    new_segs: list[Segment] = []
    for seg in transcript.segments:
        new_words: list[Word] = []
        for w in seg.words:
            key = f"{w.start:.3f}"
            if key in word_edits:
                edited = str(word_edits[key]).strip()
                new_words.append(dataclasses.replace(w, text=edited if edited else w.text))
            else:
                new_words.append(w)
        new_segs.append(dataclasses.replace(seg, words=new_words, text=" ".join(w.text for w in new_words)))
    return dataclasses.replace(transcript, segments=new_segs)


def build_caption_events_payload(
    *,
    transcript: Transcript,
    t0: float,
    t1: float,
    video_w: int,
    video_h: int,
    aspect: str,
    fit: str,
    output_height: int,
    raw_style: dict[str, Any] | None,
    word_edits: dict[str, str] | None,
) -> dict[str, Any]:
    style = _parse_caption_style(raw_style) if isinstance(raw_style, dict) else _parse_caption_style({})
    out_w, out_h = final_size(aspect, fit, video_w, video_h, output_height)
    patched = apply_word_edits(transcript, word_edits)
    events = plan_caption_events(patched, t0, t1, style, out_w=out_w, out_h=out_h)
    caption_text = " ".join(w.text for ev in events for w in ev.words)
    return {
        "out_w": int(out_w),
        "out_h": int(out_h),
        "font_family": style.font if style.font else default_caption_font(patched.language, text=caption_text),
        "rtl": is_rtl_language(patched.language),
        "cjk": is_cjk_language(patched.language),
        "events": [
            {
                "start": float(ev.start),
                "end": float(ev.end),
                "line_index": int(ev.line_index),
                "words": [
                    {
                        "text": w.text,
                        "start": float(w.start),
                        "end": float(w.end),
                        "active": bool(w.active),
                    }
                    for w in ev.words
                ],
            }
            for ev in events
        ],
    }


def render_exact_captioned_frame(
    *,
    ffmpeg_path: Path,
    video_info: Any,
    visual: Any,
    transcript: Transcript | None,
    t0: float,
    t1: float,
    t: float,
    aspect: str,
    fit: str,
    face_aware: bool,
    output_height: int,
    burn_captions: bool,
    raw_style: dict[str, Any] | None,
    word_edits: dict[str, str] | None,
    has_subtitles_filter: bool,
) -> dict[str, Any]:
    out_w, out_h = final_size(aspect, fit, video_info.width, video_info.height, output_height)
    vf_str, _, _ = preview_filter(
        aspect=aspect,
        fit=fit,
        info=video_info,
        visual=visual,
        t0=t0,
        t1=t1,
        face_aware=face_aware,
    )
    filters: list[str] = []
    if vf_str:
        filters.append(vf_str)
    if output_height > 0 and out_w > 0 and out_h > 0:
        filters.append(f"scale={out_w}:{out_h}:flags=lanczos")

    with tempfile.TemporaryDirectory(prefix="vvc_exact_cap_") as tmp:
        tmp_dir = Path(tmp)
        if burn_captions and has_subtitles_filter and transcript is not None:
            style = _parse_caption_style(raw_style) if isinstance(raw_style, dict) else _parse_caption_style({})
            patched = apply_word_edits(transcript, word_edits)
            ass_path = tmp_dir / "captions.ass"
            # Generate clip-relative ASS starting at t0, then seek to t - t0 after -ss t0
            generated = build_ass(patched, t0, t1, out_w, out_h, style, ass_path)
            if generated is not None:
                filters.append(subtitles_filter(ass_path.name))

        t_rel = max(0.0, t - t0)
        cmd = [
            str(ffmpeg_path),
            "-y",
            "-ss",
            f"{t0:.3f}",
            "-i",
            str(video_info.path),
            "-ss",
            f"{t_rel:.3f}",
        ]
        if filters:
            cmd.extend(["-vf", ",".join(filters)])
        cmd.extend(["-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"])

        proc = subprocess.run(cmd, cwd=str(tmp_dir), capture_output=True, timeout=15)
        if proc.returncode != 0 or not proc.stdout:
            raise VVCError(f"Failed to render exact frame: {proc.stderr.decode(errors='replace')[:200]}")

        b64 = base64.b64encode(proc.stdout).decode("ascii")
        return {"data_url": f"data:image/png;base64,{b64}", "width": int(out_w), "height": int(out_h)}
