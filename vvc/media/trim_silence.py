from __future__ import annotations

from vvc.models import Transcript


def find_speech_segments(
    transcript: Transcript | None,
    clip_start: float,
    clip_end: float,
    min_gap_s: float = 1.5,
    pad_s: float = 0.18,
) -> list[tuple[float, float]]:
    """Split [clip_start, clip_end] around long silent gaps (>= min_gap_s) between words.

    Returns a list of (start, end) sub-segments in source video seconds.
    If there are no long gaps or no transcript, returns [(clip_start, clip_end)].
    """
    if clip_end <= clip_start:
        return []
    if transcript is None or transcript.is_empty:
        return [(clip_start, clip_end)]

    words = transcript.words_between(clip_start, clip_end)
    if len(words) < 2:
        return [(clip_start, clip_end)]

    gaps: list[tuple[float, float]] = []
    for i in range(len(words) - 1):
        w_cur = words[i]
        w_next = words[i + 1]
        gap_start = w_cur.end + pad_s
        gap_end = w_next.start - pad_s
        if (w_next.start - w_cur.end) >= min_gap_s and gap_end > gap_start + 0.1:
            gaps.append((max(clip_start, gap_start), min(clip_end, gap_end)))

    if not gaps:
        return [(clip_start, clip_end)]

    segments: list[tuple[float, float]] = []
    cur_start = clip_start
    for g_start, g_end in gaps:
        if g_start > cur_start + 0.1:
            segments.append((round(cur_start, 3), round(g_start, 3)))
        cur_start = g_end
    if clip_end > cur_start + 0.1:
        segments.append((round(cur_start, 3), round(clip_end, 3)))

    return segments if segments else [(clip_start, clip_end)]


def build_concat_filter(
    segments: list[tuple[float, float]],
    clip_start: float,
    has_audio: bool = True,
) -> str:
    """Build an FFmpeg filter_complex string to trim and join sub-segments smoothly in sync."""
    if len(segments) <= 1:
        return ""

    parts: list[str] = []
    v_labels: list[str] = []
    a_labels: list[str] = []

    for idx, (s, e) in enumerate(segments):
        rel_s = max(0.0, round(s - clip_start, 3))
        rel_e = max(rel_s + 0.05, round(e - clip_start, 3))
        parts.append(f"[0:v]trim=start={rel_s}:end={rel_e},setpts=PTS-STARTPTS[v{idx}]")
        v_labels.append(f"[v{idx}]")
        if has_audio:
            parts.append(f"[0:a]atrim=start={rel_s}:end={rel_e},asetpts=PTS-STARTPTS[a{idx}]")
            a_labels.append(f"[a{idx}]")

    if has_audio:
        joined = "".join(f"{v}{a}" for v, a in zip(v_labels, a_labels, strict=True))
        parts.append(f"{joined}concat=n={len(segments)}:v=1:a=1[vcat][acat]")
    else:
        joined = "".join(v_labels)
        parts.append(f"{joined}concat=n={len(segments)}:v=1:a=0[vcat]")

    return ";".join(parts)
