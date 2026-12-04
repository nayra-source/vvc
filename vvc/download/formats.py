from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from vvc.platform_utils import safe_filename

QUALITY_BEST = "Best Available (Auto Max — 8K/4K/Highest)"
QUALITY_OPTIONS: dict[str, int | None] = {
    QUALITY_BEST: None,
    "4K Ultra HD (2160p)": 2160,
    "2K QHD (1440p)": 1440,
    "Full HD (1080p)": 1080,
    "HD (720p)": 720,
    "SD (480p)": 480,
}
TIER_FLOOR: dict[int, int] = {2160: 1440, 1440: 1080, 1080: 720, 720: 480, 480: 360}
FORMAT_SORT: list[str] = [
    "res",
    "fps",
    "hdr:12",
    "vcodec:h264",
    "channels",
    "acodec",
    "br",
    "size",
]
QUALITY_HINT = (
    "Every option downloads the best video stream plus the best audio at or below "
    "that resolution, preferring 60 fps."
)
INFO_MAX_AGE = 3 * 3600

MODE_AUTO = "auto"
MODE_PRORES = "prores"
MODE_COPY = "copy"
MODE_ORIGINAL_MKV = "original_mkv"

MODE_ALIASES: dict[str, str] = {
    "auto": MODE_AUTO,
    "auto (recommended)": MODE_AUTO,
    "compatible mov": MODE_AUTO,
    "prores": MODE_PRORES,
    "prores 422": MODE_PRORES,
    "editing mov (prores)": MODE_PRORES,
    "copy": MODE_COPY,
    "stream copy": MODE_COPY,
    "original streams (copy)": MODE_COPY,
    "original_mkv": MODE_ORIGINAL_MKV,
    "original mkv": MODE_ORIGINAL_MKV,
    "original mkv (fastest)": MODE_ORIGINAL_MKV,
}

PRORES_PROFILES: dict[str, int] = {"422 HQ (profile 3)": 3, "422 Standard (profile 2)": 2}
PRORES_NAMES: dict[int, str] = {3: "ProRes 422 HQ", 2: "ProRes 422"}
PRORES_MBPS_2160P30: dict[int, int] = {3: 707, 2: 471}

SPEED_FAST = "fast"
SPEED_BALANCED = "balanced"
SPEED_BEST = "best"

SPEED_ALIASES: dict[str, str] = {
    "fast": SPEED_FAST,
    "balanced": SPEED_BALANCED,
    "best": SPEED_BEST,
    "best quality": SPEED_BEST,
}

# (x264 preset, CRF, approximate Mbit/s at 3840x2160 @ 30fps)
H264_SOFTWARE: dict[str, tuple[str, str, int]] = {
    SPEED_FAST: ("veryfast", "18", 40),
    SPEED_BALANCED: ("fast", "16", 55),
    SPEED_BEST: ("slow", "14", 80),
}

AAC_BITRATE = "320k"
MOV_COPY_AUDIO: set[str] = {"aac", "alac", "mp3", "ac3", "eac3", "pcm_s16le", "pcm_s24le"}
MOV_COPY_VIDEO: set[str] = {"h264", "hevc", "prores", "mpeg4", "mjpeg"}

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')


def normalize_mode(mode: str) -> str:
    return MODE_ALIASES.get(mode.strip().lower(), MODE_AUTO)


def normalize_speed(speed: str) -> str:
    return SPEED_ALIASES.get(speed.strip().lower(), SPEED_FAST)


def mode_ext(mode: str) -> str:
    return ".mkv" if normalize_mode(mode) == MODE_ORIGINAL_MKV else ".mov"


BEST_AUDIO_ORIG = (
    "(bestaudio[format_note*=original]/"
    "bestaudio[format_note*=Original]/"
    "bestaudio[format_note!*=dubbed]/"
    "bestaudio)"
)


def build_selector(cap: int | None) -> str:
    """Separate best video + original audio up to the cap; pre-muxed streams are fallback."""
    if not cap:
        return f"bestvideo+{BEST_AUDIO_ORIG}/best"
    return f"bestvideo[height<={cap}]+{BEST_AUDIO_ORIG}/best[height<={cap}]/bestvideo+{BEST_AUDIO_ORIG}/best"


FORMAT_SELECTOR = build_selector(None)


def build_copy_selector(cap: int | None) -> str:
    """Strict Stream Copy: best H.264 / HEVC stream (what a .mov can hold) + original audio up to the cap."""
    v = "[vcodec~='^(avc|hev|hvc)']"
    h = f"[height<={cap}]" if cap else ""
    return f"bestvideo{v}{h}+{BEST_AUDIO_ORIG}/best{v}{h}"


def video_family(codec: str) -> str:
    """Normalize yt-dlp codec strings (avc1..., vp09..., av01...) and ffprobe names."""
    c = (codec or "").lower()
    if c.startswith(("avc", "h264")):
        return "h264"
    if c.startswith(("hev", "hvc", "h265")):
        return "hevc"
    if c.startswith(("vp09", "vp9")):
        return "vp9"
    if c.startswith(("av01", "av1")):
        return "av1"
    if c.startswith(("vp08", "vp8")):
        return "vp8"
    return c.split(".")[0] if c else "unknown"


def audio_family(codec: str) -> str:
    c = (codec or "").lower()
    if c.startswith("mp4a.6b") or c == "mp3":
        return "mp3"
    if c.startswith(("mp4a", "aac")):
        return "aac"
    if c.startswith("ec-3"):
        return "eac3"
    if c.startswith("ac-3"):
        return "ac3"
    return c.split(".")[0] if c else ""


def family_name(family: str) -> str:
    return {
        "h264": "H.264",
        "hevc": "HEVC",
        "vp9": "VP9",
        "av1": "AV1",
    }.get(family, family.upper())


def codec_label(raw: str, family: str) -> str:
    names = {
        "h264": "avc1 (H.264)",
        "hevc": "hvc1 (HEVC)",
        "vp9": "vp9",
        "av1": "av01 (AV1)",
    }
    return names.get(family, raw or family or "unknown")


def quality_name(cap: int | None) -> str:
    return "best available" if not cap else f"{cap}p"


def tier_offered(heights: Iterable[int], cap: int) -> bool:
    floor = TIER_FLOOR.get(cap, 0)
    return any(floor < h <= cap for h in heights)


def predict_quality(
    available: tuple[tuple[int, float], ...],
    cap: int | None,
) -> tuple[int, float, bool] | None:
    """Return (height, fps, offered) the selector will pick, or None if unknown."""
    if not available:
        return None
    heights = sorted({h for h, _ in available}, reverse=True)
    if cap is None:
        h, offered = heights[0], True
    else:
        under = [x for x in heights if x <= cap]
        h = under[0] if under else heights[-1]
        offered = tier_offered(heights, cap)
    fps = max(f for x, f in available if x == h)
    return h, fps, offered


def format_available(available: tuple[tuple[int, float], ...]) -> str:
    parts = [f"{h}p{int(round(fps))}" if fps > 30.5 else f"{h}p" for h, fps in available]
    return ", ".join(parts) if parts else "-"


def sanitize_title(name: str, fallback: str = "video", max_len: int = 120) -> str:
    """NFKC-normalize and sanitize a video title for safe cross-platform filenames."""
    s = unicodedata.normalize("NFKC", name or "")
    s = "".join(ch for ch in s if unicodedata.category(ch) not in ("Cc", "Cf"))
    s = _INVALID_CHARS.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    if not s:
        s = fallback or "video"
    return safe_filename(s, max_len=max_len)
