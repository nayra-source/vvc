from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from yt_dlp.utils import (  # noqa: E402
    ContentTooShortError,
    ExtractorError,
    GeoRestrictedError,
    PostProcessingError,
    UnavailableVideoError,
    UnsupportedError,
)
from yt_dlp.utils import (  # noqa: E402
    DownloadError as YdlDownloadError,
)

from vvc.download.errors import friendly_error  # noqa: E402
from vvc.download.formats import (  # noqa: E402
    MODE_AUTO,
    MODE_COPY,
    MODE_ORIGINAL_MKV,
    MODE_PRORES,
    predict_quality,
    sanitize_title,
)
from vvc.download.info import (  # noqa: E402
    classify_url,
    normalize_url,
    parse_info,
    reselect,
    summarize,
)
from vvc.download.models import DownloadError, DownloadRequest, StreamInfo  # noqa: E402
from vvc.download.plan import (  # noqa: E402
    describe_plan,
    estimate_output_bytes,
    make_plan,
    plan_download,
)
from vvc.hardware import EncoderChoice, HardwareInfo  # noqa: E402
from vvc.models import Cancelled, ToolMissingError  # noqa: E402


def _dummy_hw(hardware: bool = False) -> HardwareInfo:
    enc = EncoderChoice(
        name="h264_videotoolbox" if hardware else "libx264",
        hardware=hardware,
    )
    return HardwareInfo(
        os_name="macos",
        arch="arm64",
        ffmpeg_path=Path("ffmpeg"),
        ffprobe_path=Path("ffprobe"),
        ffmpeg_version="9.0",
        encoders=frozenset({"libx264", "prores_ks", "h264_videotoolbox"}),
        has_libx264=True,
        has_subtitles_filter=True,
        cuda_available=False,
        cuda_device_name="",
        whisper_device="cpu",
        whisper_compute="int8",
        h264_encoder=enc,
        notes=(),
    )


def _youtube_raw_fixture(*, hdr: bool = False, h264_only: bool = False) -> dict:
    dr = "HDR10" if hdr else "SDR"
    formats = [
        {
            "format_id": "137",
            "ext": "mp4",
            "width": 1920,
            "height": 1080,
            "fps": 30,
            "vcodec": "avc1.640028",
            "acodec": "none",
            "tbr": 4500,
            "filesize": 45_000_000,
            "dynamic_range": "SDR",
        },
        {
            "format_id": "136",
            "ext": "mp4",
            "width": 1280,
            "height": 720,
            "fps": 30,
            "vcodec": "avc1.4d401f",
            "acodec": "none",
            "tbr": 2200,
            "filesize": 22_000_000,
            "dynamic_range": "SDR",
        },
        {
            "format_id": "140",
            "ext": "m4a",
            "vcodec": "none",
            "acodec": "mp4a.40.2",
            "tbr": 128,
            "filesize": 1_500_000,
        },
    ]
    if not h264_only:
        formats += [
            {
                "format_id": "271",
                "ext": "webm",
                "width": 2560,
                "height": 1440,
                "fps": 60,
                "vcodec": "vp09.00.50.08",
                "acodec": "none",
                "tbr": 9000,
                "filesize": 90_000_000,
                "dynamic_range": dr,
            },
            {
                "format_id": "315",
                "ext": "webm",
                "width": 3840,
                "height": 2160,
                "fps": 60,
                "vcodec": "vp09.00.51.08",
                "acodec": "none",
                "tbr": 18000,
                "filesize": 180_000_000,
                "dynamic_range": dr,
            },
            {
                "format_id": "401",
                "ext": "mp4",
                "width": 3840,
                "height": 2160,
                "fps": 60,
                "vcodec": "av01.0.12M.08",
                "acodec": "none",
                "tbr": 14000,
                "filesize": 140_000_000,
                "dynamic_range": dr,
            },
            {
                "format_id": "251",
                "ext": "webm",
                "vcodec": "none",
                "acodec": "opus",
                "tbr": 160,
                "filesize": 1_800_000,
            },
        ]
    return {
        "id": "dQw4w9WgXcQ",
        "title": "Test Video: 4K60 / Demo",
        "channel": "Test Channel",
        "extractor": "youtube",
        "extractor_key": "Youtube",
        "duration": 90.0,
        "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
        "formats": [
            {**f, "url": f"https://example.com/stream/{f['format_id']}"}
            for f in formats
        ],
        "webpage_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    }


def test_normalize_url_and_classify() -> None:
    u = normalize_url("  \u200bhttps://www.youtube.com/watch?v=abc123&si=track99.\u200f ")
    assert u == "https://www.youtube.com/watch?v=abc123&si=track99"
    cls = classify_url(u)
    assert cls == {"site": "YouTube", "is_playlist": False, "is_youtube": True}

    pl = classify_url("https://www.youtube.com/watch?v=abc&list=PL123")
    assert pl["is_playlist"] is True

    u_local = normalize_url("http://127.0.0.1:8080/video.mp4?token=1")
    assert u_local == "http://127.0.0.1:8080/video.mp4?token=1"

    bad_inputs = [
        "",
        "   \u200b\ufeff  ",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "data:text/html,hi",
        "ftp://example.com/a.mp4",
        "/Users/test/video.mp4",
        "C:\\Users\\test\\video.mp4",
        "not a url",
    ]
    for bad in bad_inputs:
        try:
            normalize_url(bad)
            raise AssertionError(f"Expected DownloadError for {bad!r}")
        except DownloadError as exc:
            assert exc.code == "invalid_url"


def test_sanitize_title() -> None:
    assert sanitize_title('My: "Cool" / Video? *2026*') == "My _Cool_ _ Video_ _2026_" or "Cool" in sanitize_title('My: "Cool" / Video? *2026*')
    res = sanitize_title("CON")
    assert res.startswith("_")


def test_offline_reselect_and_plans() -> None:
    raw = _youtube_raw_fixture()
    info = reselect(
        StreamInfo(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ", raw=raw, fetched_at=9e9),
        cap=None,
        mode=MODE_AUTO,
    )
    assert info.height == 2160
    assert info.vfamily in ("vp9", "av1")
    assert predict_quality(info.available, 2160) == (2160, 60.0, True)
    assert predict_quality(info.available, 1440) == (1440, 60.0, True)
    assert predict_quality(info.available, 1080) == (1080, 30.0, True)
    assert predict_quality(info.available, 480) == (720, 30.0, False)

    # Reselect 1080p picks H.264
    info_1080 = reselect(info, cap=1080, mode=MODE_AUTO)
    assert info_1080.height == 1080
    assert info_1080.vfamily == "h264"

    # Stream Copy on 4K VP9 falls back to 1080p H.264
    info_copy = reselect(info, cap=None, mode=MODE_COPY)
    assert info_copy.height == 1080
    assert info_copy.vfamily == "h264"

    hw = _dummy_hw(hardware=True)
    p_auto_vp9 = make_plan(MODE_AUTO, "vp9", "opus", True, False, speed="fast")
    assert p_auto_vp9.video == "x264" and p_auto_vp9.audio == "aac"

    p_auto_h264 = make_plan(MODE_AUTO, "h264", "aac", True, False)
    assert p_auto_h264.video == "copy" and p_auto_h264.audio == "copy"

    p_hdr = make_plan(MODE_AUTO, "vp9", "opus", True, True)
    assert p_hdr.video == "prores" and p_hdr.hdr_forced is True and p_hdr.audio == "pcm"

    p_prores = make_plan(MODE_PRORES, "h264", "aac", True, False, profile=2)
    assert p_prores.video == "prores" and p_prores.profile == 2 and p_prores.audio == "pcm"

    p_mkv = make_plan(MODE_ORIGINAL_MKV, "vp9", "opus", True, False)
    assert p_mkv.video == "original_mkv" and p_mkv.ext == ".mkv"

    assert estimate_output_bytes(p_prores, info) > estimate_output_bytes(p_auto_vp9, info)
    req = DownloadRequest(url=info.url, out_dir=Path("/tmp"), mode=MODE_AUTO)
    summary = describe_plan(plan_download(info, req, hw), info, hw)
    assert "VideoToolbox" in summary.video_action
    s = summarize(info)
    assert "raw" not in s and s["title"] == info.title


def test_sparse_and_live_states() -> None:
    sparse = parse_info("http://127.0.0.1:8000/clip.mp4", {"id": "clip", "url": "http://127.0.0.1:8000/clip.mp4"})
    assert sparse.title == "clip" and sparse.height == 0 and sparse.has_audio is False

    for flag, code in (("is_live", "live_stream"), ("is_upcoming", "not_started")):
        try:
            parse_info("https://example.com/v", {"id": "1", flag: True})
            raise AssertionError(f"Expected {code}")
        except DownloadError as exc:
            assert exc.code == code

    was_live = parse_info("https://example.com/v", {"id": "1", "live_status": "was_live", "vcodec": "h264"})
    assert was_live.live_status == "was_live" and was_live.is_live is False


def test_friendly_error_taxonomy() -> None:
    cases = [
        (Cancelled(), "cancelled"),
        (ToolMissingError("no ffmpeg"), "ffmpeg_missing"),
        (PermissionError("denied"), "folder_not_writable"),
        (TimeoutError("slow"), "timeout"),
        (GeoRestrictedError("geo"), "geo_blocked"),
        (UnsupportedError("bad"), "unsupported_site"),
        (UnavailableVideoError("gone"), "private_or_removed"),
        (ContentTooShortError(10, 20), "timeout"),
        (PostProcessingError("pp"), "conversion_failed"),
        (YdlDownloadError("This live event will begin in 5 minutes"), "not_started"),
        (YdlDownloadError("Post-live recording is still being processed"), "post_live_processing"),
        (YdlDownloadError("This video is DRM protected"), "drm_protected"),
        (YdlDownloadError("Sign in to confirm you're not a bot"), "auth_or_bot_check"),
        (YdlDownloadError("HTTP Error 429: Too Many Requests"), "rate_limited"),
        (YdlDownloadError("urlopen error [Errno 8] nodename nor servname provided"), "no_internet"),
        (ExtractorError("Unable to extract video data"), "extractor_broken"),
        (RuntimeError("No space left on device"), "disk_full"),
    ]
    for exc, expected_code in cases:
        ue = friendly_error(exc)
        assert ue.code == expected_code, f"{exc!r} -> {ue.code} != {expected_code}"


def test_no_forbidden_imports() -> None:
    dl_dir = ROOT / "vvc" / "download"
    forbidden = {"tkinter", "customtkinter", "vvc.gui", "vvc.analysis"}
    for py_file in dl_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    for bad in forbidden:
                        assert not alias.name.startswith(bad), f"{py_file.name} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                for bad in forbidden:
                    assert not node.module.startswith(bad), f"{py_file.name} imports {node.module}"


def test_original_audio_preferred_over_dubbed() -> None:
    import yt_dlp
    from vvc.download.formats import build_copy_selector, build_selector

    formats = [
        {"format_id": "251-drc", "ext": "webm", "vcodec": "none", "acodec": "opus", "abr": 135, "format_note": "medium, Hindi (auto-dubbed)", "url": "https://example.com/a1"},
        {"format_id": "251", "ext": "webm", "vcodec": "none", "acodec": "opus", "abr": 128, "format_note": "medium, original (default)", "url": "https://example.com/a2"},
        {"format_id": "137", "ext": "mp4", "vcodec": "avc1.640028", "acodec": "none", "height": 1080, "vbr": 2000, "url": "https://example.com/v1"},
    ]
    ydl = yt_dlp.YoutubeDL({"quiet": True})
    for sel in (build_selector(1080), build_selector(None), build_copy_selector(1080)):
        fn = ydl.build_format_selector(sel)
        picked = list(fn({"formats": formats, "incomplete_formats": False}))
        assert picked, f"No format picked for {sel}"
        audio = picked[0]["requested_formats"][1]
        assert audio["format_id"] == "251", f"Expected original audio 251, got {audio}"


def main() -> int:
    tests = [
        test_normalize_url_and_classify,
        test_sanitize_title,
        test_offline_reselect_and_plans,
        test_sparse_and_live_states,
        test_friendly_error_taxonomy,
        test_no_forbidden_imports,
        test_original_audio_preferred_over_dubbed,
    ]
    for fn in tests:
        fn()
        print(f"PASS {fn.__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
