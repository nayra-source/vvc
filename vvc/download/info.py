from __future__ import annotations

import copy
import re
import time
import unicodedata
from typing import Any, cast
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import yt_dlp
from yt_dlp.networking.exceptions import RequestError as YdlRequestError
from yt_dlp.utils import DownloadError as YdlDownloadError
from yt_dlp.utils import YoutubeDLError

from vvc.core.events import CancelToken, Emitter
from vvc.download.errors import friendly_error
from vvc.download.formats import (
    FORMAT_SELECTOR,
    FORMAT_SORT,
    MODE_COPY,
    MOV_COPY_VIDEO,
    audio_family,
    build_copy_selector,
    build_selector,
    format_available,
    normalize_mode,
    predict_quality,
    video_family,
)
from vvc.download.models import DownloadError, StreamInfo
from vvc.models import Cancelled

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}


def normalize_url(text: str) -> str:
    """Validate and normalize an http(s) URL, stripping invisible characters."""
    cleaned = "".join(
        ch for ch in (text or "") if unicodedata.category(ch) not in ("Cc", "Cf")
    ).strip()
    cleaned = cleaned.rstrip(".,;:!?")
    if not cleaned:
        raise DownloadError(
            "Enter a valid http:// or https:// video link.",
            code="invalid_url",
            action="focus_url",
        )
    if re.match(r"^(file|javascript|data|blob|ftp):", cleaned, re.I):
        raise DownloadError(
            "Only http:// and https:// links are supported.",
            code="invalid_url",
            action="focus_url",
        )
    if cleaned.startswith(("/", "\\", "~")) or re.match(r"^[A-Za-z]:[\\/]", cleaned):
        raise DownloadError(
            "Local file paths are not links. Use Open file instead.",
            code="invalid_url",
            action="focus_url",
        )
    parts = urlsplit(cleaned)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise DownloadError(
            "Enter a valid http:// or https:// video link.",
            code="invalid_url",
            action="focus_url",
        )
    host = (parts.hostname or "").lower()
    if not host or ("." not in host and host not in ("localhost", "::1")):
        raise DownloadError(
            "Enter a valid http:// or https:// video link.",
            code="invalid_url",
            action="focus_url",
        )
    return cleaned


from urllib.parse import parse_qs

_SENSITIVE_QUERY_KEYS = {
    "token", "auth", "key", "sig", "signature", "password", "passwd", "secret",
    "access_token", "refresh_token", "cookie", "session", "sid", "expires", "x-amz-credential",
}


def redact_url(url: str) -> str:
    """Redact userinfo and sensitive query tokens from a URL for safe logging/history."""
    try:
        parts = urlsplit(url)
        netloc = parts.netloc
        if "@" in netloc:
            netloc = "***@" + netloc.split("@", 1)[1]
        qs = parse_qsl(parts.query, keep_blank_values=True)
        redacted_qs = [
            (k, "***" if k.lower() in _SENSITIVE_QUERY_KEYS else v)
            for k, v in qs
        ]
        return urlunsplit((parts.scheme, netloc, parts.path, urlencode(redacted_qs), ""))
    except Exception:
        return url


def classify_url(url: str) -> dict[str, Any]:
    """Classify a normalized URL into site, playlist hint, and YouTube flag."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    is_youtube = host in _YOUTUBE_HOSTS
    qs = parse_qs(parts.query)
    is_playlist = "list" in qs or parts.path.lower().startswith("/playlist")
    if is_youtube:
        site = "YouTube"
    else:
        site = host.removeprefix("www.") or "Web"
    return {"site": site, "is_playlist": is_playlist, "is_youtube": is_youtube}


def apply_js_runtime(opts: dict[str, Any]) -> dict[str, Any]:
    """Wire external JS runtime (Deno) into yt-dlp options."""
    from vvc.download.engine_mgmt import apply_js_runtime as _apply_js_runtime

    return _apply_js_runtime(opts)


class YDLLogger:
    """Routes yt-dlp messages into Emitter.log."""

    def __init__(self, emit: Emitter) -> None:
        self.emit = emit
        self._seen: set[str] = set()

    def debug(self, msg: str) -> None:
        clean = _ANSI.sub("", msg)
        if clean.startswith("[info]"):
            self.emit.log(clean, level="debug")

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        clean = re.sub(r"^WARNING:\s*", "", _ANSI.sub("", msg)).strip()
        if clean and clean not in self._seen:
            self._seen.add(clean)
            self.emit.log(f"Warning: {clean[:300]}", level="warning")

    def error(self, msg: str) -> None:
        clean = _ANSI.sub("", msg).strip()
        if clean:
            self.emit.log(clean, level="error")


def _has_stream(fmt: dict[str, Any], key: str) -> bool:
    val = fmt.get(key)
    return val is not None and str(val).lower() != "none"


def parse_info(
    url: str,
    raw: dict[str, Any] | None,
    selector: str = FORMAT_SELECTOR,
    cap: int | None = None,
) -> StreamInfo:
    """Parse a yt-dlp info_dict into StreamInfo, tolerating sparse direct-link metadata."""
    if not raw:
        raise DownloadError("No video information could be read from this link.")
    if raw.get("_type") in ("playlist", "multi_video"):
        raise DownloadError(
            "This link is a playlist. Paste a link to a single video.",
            code="playlist",
        )

    live_status = str(raw.get("live_status") or "")
    is_live = bool(raw.get("is_live")) or live_status == "is_live"
    is_upcoming = bool(raw.get("is_upcoming")) or live_status == "is_upcoming"
    if is_live:
        raise DownloadError(
            "This is a live stream that is still running. Download it after it ends.",
            code="live_stream",
        )
    if is_upcoming:
        raise DownloadError(
            "This video hasn't started yet.",
            code="not_started",
        )

    reqs = raw.get("requested_formats") or [raw]
    vfmt = next((f for f in reqs if _has_stream(f, "vcodec")), None)
    if vfmt is None:
        # Direct links via generic extractor often omit vcodec; accept unless explicitly "none".
        vfmt = next((f for f in reqs if f.get("vcodec") != "none"), None)
    if vfmt is None:
        raise DownloadError("No video stream was found for this link.")

    afmt = next((f for f in reqs if _has_stream(f, "acodec")), None)
    duration = float(raw.get("duration") or 0.0)

    size, exact = 0.0, True
    for f in reqs:
        s = f.get("filesize")
        if not s:
            exact = False
            s = f.get("filesize_approx") or float(f.get("tbr") or 0) * 125.0 * duration
        size += float(s or 0.0)

    max_w = max_h = 0
    best_copy: tuple[tuple[int, float, float], int, int, str] | None = None
    offered: dict[int, float] = {}
    for f in raw.get("formats") or []:
        if f.get("vcodec") == "none":
            continue
        h = int(f.get("height") or 0)
        if h > 0:
            offered[h] = max(offered.get(h, 0.0), float(f.get("fps") or 0.0))
        if h >= max_h:
            max_h, max_w = h, int(f.get("width") or 0)
        fam = video_family(str(f.get("vcodec") or ""))
        if fam in ("h264", "hevc") and 0 < h <= (cap or 10**6):
            key = (h, float(f.get("fps") or 0.0), float(f.get("tbr") or 0.0))
            if best_copy is None or key > best_copy[0]:
                best_copy = (key, int(f.get("width") or 0), h, fam)

    vcodec = str(vfmt.get("vcodec") or "")
    acodec = str((afmt or {}).get("acodec") or "")
    vfamily = video_family(vcodec) if vcodec else "unknown"
    afamily = audio_family(acodec) if acodec else ""
    has_audio = afmt is not None
    available = tuple(sorted(offered.items(), reverse=True))
    site = str(raw.get("extractor_key") or classify_url(url)["site"])

    return StreamInfo(
        url=url,
        video_id=str(raw.get("id") or ""),
        title=str(raw.get("title") or raw.get("id") or "video"),
        channel=str(raw.get("channel") or raw.get("uploader") or ""),
        site=site,
        live_status=live_status,
        is_live=is_live,
        is_upcoming=is_upcoming,
        duration=duration,
        width=int(vfmt.get("width") or 0),
        height=int(vfmt.get("height") or 0),
        fps=float(vfmt.get("fps") or 0.0),
        vcodec_raw=vcodec,
        vfamily=vfamily,
        acodec_raw=acodec,
        afamily=afamily,
        has_audio=has_audio,
        hdr=str(vfmt.get("dynamic_range") or "SDR").upper() != "SDR",
        size=size,
        size_exact=exact,
        max_width=max_w or int(vfmt.get("width") or 0),
        max_height=max_h or int(vfmt.get("height") or 0),
        n_streams=len(reqs),
        selector=selector,
        copy_width=best_copy[1] if best_copy else 0,
        copy_height=best_copy[2] if best_copy else 0,
        copy_family=best_copy[3] if best_copy else "",
        cap=cap,
        available=available,
        thumbnail_url=str(raw.get("thumbnail") or ""),
        formats_summary=format_available(available),
        raw=raw,
        fetched_at=time.time(),
    )


def fetch_stream_info(
    url: str,
    cap: int | None,
    emit: Emitter,
    cancel: CancelToken,
    cached: StreamInfo | None = None,
) -> StreamInfo:
    """Analyze the video page once (or reuse fresh cached info)."""
    norm_url = normalize_url(url)
    cancel.raise_if_cancelled()

    if cached is not None and cached.fresh(norm_url):
        emit.log("Reusing cached stream metadata (no new lookup).")
        return reselect(cached, cap, "auto")

    emit.progress("fetch", 0.01, "Fetching video info...")
    selector = build_selector(cap)
    opts: dict[str, Any] = apply_js_runtime({
        "format": selector,
        "format_sort": FORMAT_SORT,
        "noplaylist": True,
        "quiet": True,
        "no_color": True,
        "socket_timeout": 30,
        "extractor_retries": 3,
        "logger": YDLLogger(emit),
    })
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:  # type: ignore[arg-type]
            raw = ydl.extract_info(norm_url, download=False)
    except Cancelled:
        raise
    except (YdlDownloadError, YoutubeDLError, YdlRequestError) as exc:
        ue = friendly_error(exc)
        raise DownloadError(ue.message, code=ue.code, hint=ue.hint, action=ue.action) from exc

    cancel.raise_if_cancelled()
    info = parse_info(norm_url, cast(dict[str, Any] | None, raw), selector, cap)
    emit.progress("fetch", 0.05, "Stream info ready")
    return info


def reselect(info: StreamInfo, cap: int | None, mode: str) -> StreamInfo:
    """Pick formats again offline from an already fetched StreamInfo (instant)."""
    norm_mode = normalize_mode(mode)
    selector = build_selector(cap)
    if norm_mode == MODE_COPY and info.vfamily not in MOV_COPY_VIDEO:
        selector = build_copy_selector(cap)

    if not info.raw:
        return copy.copy(info)

    opts: dict[str, Any] = {
        "format": selector,
        "format_sort": FORMAT_SORT,
        "noplaylist": True,
        "quiet": True,
        "no_color": True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:  # type: ignore[arg-type]
            processed = ydl.process_ie_result(copy.deepcopy(cast(Any, info.raw)), download=False)
        updated = parse_info(info.url, cast(dict[str, Any] | None, processed), selector, cap)
    except YdlDownloadError:
        if norm_mode == MODE_COPY and info.vfamily not in MOV_COPY_VIDEO:
            # No copy-compatible stream exists; keep original info so plan/UI can report it.
            updated = copy.copy(info)
            updated.cap = cap
            return updated
        raise
    updated.raw = info.raw
    updated.fetched_at = info.fetched_at
    updated.thumbnail_path = info.thumbnail_path
    return updated


def summarize(info: StreamInfo) -> dict[str, Any]:
    """Return JSON-safe StreamInfoSummary (never includes raw yt-dlp dict)."""
    pred = predict_quality(info.available, info.cap)
    return {
        "url": info.url,
        "video_id": info.video_id,
        "title": info.title,
        "channel": info.channel,
        "site": info.site,
        "live_status": info.live_status,
        "is_live": info.is_live,
        "duration": info.duration,
        "width": info.width,
        "height": info.height,
        "fps": info.fps,
        "vcodec_raw": info.vcodec_raw,
        "vfamily": info.vfamily,
        "acodec_raw": info.acodec_raw,
        "afamily": info.afamily,
        "has_audio": info.has_audio,
        "hdr": info.hdr,
        "size": info.size,
        "size_exact": info.size_exact,
        "max_width": info.max_width,
        "max_height": info.max_height,
        "copy_width": info.copy_width,
        "copy_height": info.copy_height,
        "copy_family": info.copy_family,
        "cap": info.cap,
        "available": [list(pair) for pair in info.available],
        "prediction": (
            {"height": pred[0], "fps": pred[1], "offered": pred[2]} if pred else None
        ),
        "thumbnail_url": info.thumbnail_url or None,
        "thumbnail_path": str(info.thumbnail_path) if info.thumbnail_path else None,
    }
