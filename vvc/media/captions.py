from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from vvc.languages import (
    detect_dominant_font_script,
    is_cjk_language,
    is_rtl_language,
    tokenize_caption_text,
)
from vvc.models import CaptionStyle, Transcript, Word
from vvc.platform_utils import assets_dir, os_name

logger = logging.getLogger("vvc.media.captions")


@dataclass
class CaptionWord:
    text: str
    start: float
    end: float
    active: bool


@dataclass
class CaptionEvent:
    start: float
    end: float
    line_index: int
    words: list[CaptionWord]


def default_caption_font(language: str | None = None, text: str | None = None) -> str:
    """Return bundled Noto Sans font when present, else platform-native sans-serif font."""
    script = detect_dominant_font_script(text=text, language=language)

    if bundled_fonts_dir() is not None:
        noto_map = {
            "devanagari": "Noto Sans Devanagari",
            "bengali": "Noto Sans Bengali",
            "gurmukhi": "Noto Sans Gurmukhi",
            "gujarati": "Noto Sans Gujarati",
            "oriya": "Noto Sans Oriya",
            "tamil": "Noto Sans Tamil",
            "telugu": "Noto Sans Telugu",
            "kannada": "Noto Sans Kannada",
            "malayalam": "Noto Sans Malayalam",
            "arabic": "Noto Sans Arabic",
            "cjk_jp": "Noto Sans JP",
            "cjk_kr": "Noto Sans KR",
            "cjk_sc": "Noto Sans SC",
            "cjk_tc": "Noto Sans TC",
        }
        return noto_map.get(script, "Noto Sans")

    os_sys = os_name()
    if os_sys == "windows":
        win_map = {
            "devanagari": "Nirmala UI",
            "arabic": "Tahoma",
            "cjk_jp": "Yu Gothic",
            "cjk_kr": "Malgun Gothic",
            "cjk_sc": "Microsoft YaHei",
            "cjk_tc": "Microsoft JhengHei",
        }
        return win_map.get(script, "Arial")

    if os_sys == "macos":
        mac_map = {
            "devanagari": "Kohinoor Devanagari",
            "arabic": "Geeza Pro",
            "cjk_jp": "Hiragino Maru Gothic ProN",
            "cjk_kr": "Apple SD Gothic Neo",
            "cjk_sc": "Hiragino Sans GB",
            "cjk_tc": "Heiti TC",
        }
        return mac_map.get(script, "Helvetica Neue")

    linux_map = {
        "devanagari": "Noto Sans Devanagari",
        "arabic": "Noto Sans Arabic",
        "cjk_jp": "Noto Sans CJK JP",
        "cjk_kr": "Noto Sans CJK KR",
        "cjk_sc": "Noto Sans CJK SC",
        "cjk_tc": "Noto Sans CJK TC",
        "cyrillic": "Noto Sans",
    }
    return linux_map.get(script, "DejaVu Sans")


def _hex_to_ass(hex_color: str, alpha: int = 0) -> str:
    """Convert #RRGGBB hex color to ASS &HAABBGGRR format."""
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(c * 2 for c in cleaned)
    if len(cleaned) != 6:
        cleaned = "FFFFFF"

    r = int(cleaned[0:2], 16)
    g = int(cleaned[2:4], 16)
    b = int(cleaned[4:6], 16)
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def _format_ass_time(seconds: float) -> str:
    """Convert float seconds to ASS timecode H:MM:SS.cc."""
    s = max(0.0, seconds)
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    sec = int(s % 60)
    cs = int(round((s - int(s)) * 100))
    if cs >= 100:
        sec += 1
        cs -= 100
        if sec >= 60:
            m += 1
            sec -= 60
            if m >= 60:
                h += 1
                m -= 60
    return f"{h}:{m:02d}:{sec:02d}.{cs:02d}"


def bundled_fonts_dir() -> Path | None:
    """Return bundled fonts directory if it contains at least one font file."""
    for cand in (assets_dir() / "fonts", Path(__file__).resolve().parent.parent.parent / "app" / "assets" / "fonts"):
        if cand.is_dir() and any(cand.glob("*.ttf")) or (cand.is_dir() and any(cand.glob("*.otf"))):
            return cand
    return None


def subtitles_filter(ass_filename: str, fonts_dir: Path | None = None) -> str:
    """Return subtitles filter string with bare filename (run with cwd = folder holding .ass)."""
    fdir = fonts_dir if fonts_dir is not None else bundled_fonts_dir()
    if fdir is not None:
        escaped = str(fdir).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
        return f"subtitles=filename='{ass_filename}':fontsdir='{escaped}'"
    return f"subtitles=filename='{ass_filename}'"


def _clean_word_text(txt: str, uppercase: bool) -> str:
    t = txt.replace("\\", "").replace("{", "").replace("}", "").strip()
    return t.upper() if uppercase else t


def _dedupe_words(words: list[Word]) -> list[Word]:
    """Sort and remove duplicate words from overlapping transcript segments."""
    ordered = sorted(words, key=lambda w: (w.start, w.end))
    out: list[Word] = []
    for w in ordered:
        cleaned = w.text.replace("\\", "").replace("{", "").replace("}", "").strip()
        if not cleaned:
            continue
        if out:
            prev = out[-1]
            prev_cleaned = prev.text.replace("\\", "").replace("{", "").replace("}", "").strip()
            same_text_near = cleaned.lower() == prev_cleaned.lower() and abs(w.start - prev.start) <= 0.08
            inside_prev = w.start >= prev.start and w.end <= prev.end + 0.005
            if same_text_near or inside_prev:
                continue
        out.append(w)
    return out


def _expand_cjk_words(words: list[Word], language: str | None) -> list[Word]:
    """Split overly long unspaced CJK word tokens into short timed chunks for clean wrapping."""
    if not words:
        return words
    out: list[Word] = []
    for w in words:
        toks = tokenize_caption_text(w.text, language, cjk_chunk_size=3)
        if len(toks) <= 1:
            out.append(w)
            continue
        span = max(0.02, w.end - w.start)
        weights = [max(1, len(t)) for t in toks]
        total_w = float(sum(weights))
        cur = w.start
        for tok, wt in zip(toks, weights, strict=True):
            dur = span * (wt / total_w)
            nxt = min(w.end, cur + dur)
            out.append(Word(text=tok, start=round(cur, 3), end=round(max(cur + 0.01, nxt), 3), prob=w.prob))
            cur = nxt
    return out


def plan_caption_events(
    transcript: Transcript,
    t0: float,
    t1: float,
    style: CaptionStyle,
    *,
    out_w: int = 0,
    out_h: int = 0,
) -> list[CaptionEvent]:
    """Plan non-overlapping, clip-relative caption events for [t0, t1]."""
    raw_words = transcript.words_between(t0, t1)
    words = _dedupe_words(raw_words)
    cjk_mode = is_cjk_language(transcript.language)
    if cjk_mode:
        words = _expand_cjk_words(words, transcript.language)
    if not words:
        return []

    clip_dur = max(0.1, t1 - t0)
    max_cjk_chars = max(8, max(1, style.words_per_line) * 3)
    if cjk_mode and out_w > 0 and out_h > 0:
        font_size = max(12, int(round(style.size_ratio * out_h)))
        avail_w = max(font_size, out_w - 40)  # PlayResX minus MarginL (20) + MarginR (20)
        max_cjk_chars = min(max_cjk_chars, max(1, avail_w // font_size))

    # Group words into lines of <= words_per_line (or char budget for CJK), breaking also on gaps >= 0.6s or sentence punctuation
    lines: list[list[Word]] = []
    current_line: list[Word] = []
    current_chars = 0
    for idx, w in enumerate(words):
        current_line.append(w)
        current_chars += len(w.text)
        is_last = idx == len(words) - 1
        next_w = words[idx + 1] if not is_last else None

        gap_break = (next_w is not None) and (next_w.start - w.end >= 0.6)
        punct_break = bool(re.search(r"[\.\!\?\u3002\uff01\uff1f\u061f\u0964]$", w.text))
        if cjk_mode:
            len_break = current_chars >= max_cjk_chars or len(current_line) >= max(1, style.words_per_line) + 1
        else:
            len_break = len(current_line) >= max(1, style.words_per_line)

        if gap_break or punct_break or len_break or is_last:
            lines.append(current_line)
            current_line = []
            current_chars = 0

    raw_events: list[CaptionEvent] = []
    for line_idx, line in enumerate(lines):
        if not line:
            continue
        if style.highlight_active_word:
            for active_idx, target_word in enumerate(line):
                w_start = max(0.0, min(clip_dur, target_word.start - t0))
                if active_idx < len(line) - 1:
                    raw_end = line[active_idx + 1].start - t0
                else:
                    raw_end = target_word.end - t0
                w_end = max(w_start, min(clip_dur, raw_end))
                ev_words = [
                    CaptionWord(
                        text=_clean_word_text(w.text, style.uppercase),
                        start=max(0.0, min(clip_dur, w.start - t0)),
                        end=max(0.0, min(clip_dur, w.end - t0)),
                        active=(i == active_idx),
                    )
                    for i, w in enumerate(line)
                ]
                raw_events.append(CaptionEvent(start=w_start, end=w_end, line_index=line_idx, words=ev_words))
        else:
            line_start = max(0.0, min(clip_dur, line[0].start - t0))
            line_end = max(line_start, min(clip_dur, line[-1].end - t0))
            ev_words = [
                CaptionWord(
                    text=_clean_word_text(w.text, style.uppercase),
                    start=max(0.0, min(clip_dur, w.start - t0)),
                    end=max(0.0, min(clip_dur, w.end - t0)),
                    active=False,
                )
                for w in line
            ]
            raw_events.append(CaptionEvent(start=line_start, end=line_end, line_index=line_idx, words=ev_words))

    # Enforce strict non-overlap invariant: events[i].end <= events[i+1].start, and end > start
    events: list[CaptionEvent] = []
    for i, ev in enumerate(raw_events):
        start = max(0.0, min(clip_dur, ev.start))
        if events and start < events[-1].end:
            start = events[-1].end
        next_start = max(start, min(clip_dur, raw_events[i + 1].start)) if i < len(raw_events) - 1 else clip_dur
        end = min(clip_dur, ev.end, next_start)
        if i < len(raw_events) - 1 and raw_events[i + 1].line_index == ev.line_index:
            end = max(end, next_start)
        elif end <= start and next_start > start:
            end = min(next_start, start + 0.1)
        if end <= start:
            continue
        events.append(CaptionEvent(start=start, end=end, line_index=ev.line_index, words=ev.words))

    return events


def build_ass(
    transcript: Transcript,
    t0: float,
    t1: float,
    out_w: int,
    out_h: int,
    style: CaptionStyle,
    out_path: Path,
) -> Path | None:
    """Generate an Advanced SubStation Alpha (.ass) subtitle file for the clip [t0, t1]."""
    events = plan_caption_events(transcript, t0, t1, style, out_w=out_w, out_h=out_h)
    if not events:
        return None

    caption_text = " ".join(w.text for ev in events for w in ev.words)
    font_name = style.font if style.font else default_caption_font(transcript.language, text=caption_text)
    cjk_mode = is_cjk_language(transcript.language)
    rtl_mode = is_rtl_language(transcript.language)
    font_size = max(12, int(round(style.size_ratio * out_h)))
    margin_v = max(10, int(round(style.margin_v_ratio * out_h)))
    outline_val = max(0.0, style.outline)

    # Position alignment: 2=bottom-center, 5=middle-center, 8=top-center
    pos = style.position.lower()
    if pos == "top":
        align = 8
    elif pos == "middle":
        align = 5
    else:
        align = 2

    c_primary = _hex_to_ass(style.primary_color)
    c_highlight = _hex_to_ass(style.highlight_color)
    c_outline = _hex_to_ass(style.outline_color)
    c_shadow = "&H80000000"

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {out_w}",
        f"PlayResY: {out_h}",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Viral,{font_name},{font_size},{c_primary},&H000000FF,{c_outline},{c_shadow},"
        f"1,0,0,0,100,100,0,0,1,{outline_val},1,{align},20,20,{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    dialogues: list[str] = []
    for ev in events:
        t_start_str = _format_ass_time(ev.start)
        t_end_str = _format_ass_time(ev.end)
        if t_end_str == t_start_str:
            continue
        parts: list[str] = []
        for w in ev.words:
            if w.active:
                parts.append(f"{{\\c{c_highlight}}}{w.text}{{\\c{c_primary}}}")
            else:
                parts.append(w.text)
        joiner = "" if cjk_mode else " "
        line_text = joiner.join(parts)
        if rtl_mode:
            line_text = f"\u200F{line_text}"
        dialogues.append(f"Dialogue: 0,{t_start_str},{t_end_str},Viral,,0,0,0,,{line_text}")

    if not dialogues:
        return None

    full_content = "\n".join(header + dialogues) + "\n"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(full_content, encoding="utf-8")
    return out_path
