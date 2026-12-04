from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vvc.languages import UI_LANGUAGE_ORDER, migrate_legacy_language
from vvc.models import AnalysisSettings, CaptionStyle, ExportSettings

# --------------------------------------------------------------------------- #
# General Application Constants
# --------------------------------------------------------------------------- #
APP_NAME = "Viral Video Clipper"
PIPELINE_VERSION = 4
MIN_CLIP_SCORE_THRESHOLD: int = 40
DEFAULT_MIN_DURATION: float = 15.0
DEFAULT_MAX_DURATION: float = 60.0
MIN_DURATION_LIMIT: float = 5.0
MAX_DURATION_LIMIT: float = 600.0

SUPPORTED_CAPTION_LANGUAGES: tuple[str, ...] = UI_LANGUAGE_ORDER

TRANSLATION_MODELS: dict[str, dict[str, Any]] = {
    "nllb-200-distilled-600M": {
        "repo_id": "JustFrederik/nllb-200-distilled-600M-ct2-int8",
        # TODO: Replace "main" with the exact 40-char commit SHA from
        # https://huggingface.co/JustFrederik/nllb-200-distilled-600M-ct2-int8/commits/main
        # (could not query huggingface.co in this offline sandbox).
        "revision": "main",
        "approx_mb": 650,
        "license": "CC-BY-NC-4.0",
        "commercial_use": False,
        "required_files": (
            "config.json",
            "model.bin",
            "shared_vocabulary.txt",
            "tokenizer.json",
        ),
        # TODO: Populate SHA-256 checksums for every file in required_files from the Hugging Face
        # file pages (LFS SHA-256). verify_nllb_checksums() fails loudly while any entry is missing.
        "file_sha256": {},
        "languages": "flores-200",
    },
}
DEFAULT_TRANSLATION_MODEL = "nllb-200-distilled-600M"

VIDEO_EXTS: set[str] = {
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
    ".webm",
    ".m4v",
    ".flv",
    ".wmv",
    ".ts",
    ".mpg",
    ".mpeg",
    ".3gp",
}

WHISPER_MODELS: tuple[str, ...] = ("tiny", "base", "small", "medium", "large-v3")

# --------------------------------------------------------------------------- #
# Scoring Constants (ported from viral clip detector)
# --------------------------------------------------------------------------- #
WEIGHT_TEXT: float = 0.40
WEIGHT_AUDIO: float = 0.35
WEIGHT_VISUAL: float = 0.25
HOOK_WINDOW_SEC: float = 5.0
BOUNDARY_BONUS: float = 0.08

# --------------------------------------------------------------------------- #
# Clipper & FFmpeg Constants (ported verbatim from clip/video_clipper.py)
# --------------------------------------------------------------------------- #
FORMATS: dict[str, dict[str, Any]] = {
    ".mp4": dict(
        label="MP4",
        muxer="mp4",
        token="mp4",
        faststart=True,
        vencs=["libx264"],
        aencs=["aac"],
        vnames={"h264"},
        copy_v={"h264", "hevc", "mpeg4", "av1"},
        copy_a={"aac", "mp3", "ac3", "eac3", "alac"},
        desc="H.264 video + AAC audio. Plays everywhere; best for sharing and the web.",
    ),
    ".mov": dict(
        label="MOV",
        muxer="mov",
        token="mov",
        faststart=True,
        vencs=["libx264"],
        aencs=["aac"],
        vnames={"h264"},
        copy_v={"h264", "hevc", "mpeg4", "prores", "mjpeg"},
        copy_a={"aac", "mp3", "ac3", "eac3", "alac", "pcm_s16le", "pcm_s24le"},
        desc="H.264 video + AAC audio in a QuickTime container. Great for Apple apps and editors.",
    ),
    ".mkv": dict(
        label="MKV",
        muxer="matroska",
        token="matroska",
        faststart=False,
        vencs=["libx264"],
        aencs=["aac"],
        vnames={"h264"},
        copy_v={"h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "mpeg2video"},
        copy_a={"aac", "mp3", "opus", "vorbis", "flac", "ac3", "eac3", "alac", "pcm_s16le", "dts"},
        desc="H.264 video + AAC audio in Matroska. Flexible and robust, ideal for archiving.",
    ),
    ".avi": dict(
        label="AVI",
        muxer="avi",
        token="avi",
        faststart=False,
        vencs=["mpeg4"],
        aencs=["libmp3lame", "ac3", "pcm_s16le"],
        vnames={"mpeg4"},
        copy_v={"mpeg4", "mjpeg"},
        copy_a={"mp3", "ac3", "pcm_s16le"},
        desc="MPEG-4 video + MP3 audio. Legacy format for older players and software.",
    ),
    ".webm": dict(
        label="WEBM",
        muxer="webm",
        token="webm",
        faststart=False,
        vencs=["libvpx-vp9"],
        aencs=["libopus", "libvorbis"],
        vnames={"vp9"},
        copy_v={"vp8", "vp9", "av1"},
        copy_a={"opus", "vorbis"},
        desc="VP9 video + Opus audio. Open web format; encoding is slower than the others.",
    ),
}

KNOWN_EXTS: set[str] = set(FORMATS) | {".m4v", ".flv", ".wmv", ".ts", ".mpg", ".mpeg", ".3gp"}

QUALITY_LEVELS: list[str] = ["Balanced - smaller file", "High - recommended", "Maximum - largest file"]
DEFAULT_QUALITY: int = 1
X264_CRF: tuple[int, int, int] = (21, 18, 14)
VP9_CRF: tuple[int, int, int] = (33, 29, 23)
MPEG4_Q: tuple[int, int, int] = (5, 3, 2)

AUDIO_ARGS: dict[str, list[str]] = {
    "aac": ["-c:a", "aac", "-b:a", "192k"],
    "libmp3lame": ["-c:a", "libmp3lame", "-q:a", "2", "-ac", "2"],
    "ac3": ["-c:a", "ac3", "-b:a", "192k"],
    "libopus": ["-c:a", "libopus", "-b:a", "160k", "-ac", "2"],
    "libvorbis": ["-c:a", "libvorbis", "-q:a", "5"],
    "pcm_s16le": ["-c:a", "pcm_s16le"],
}

MODE_PRECISE, MODE_COPY = "Precise", "Fast copy"
MODE_HINTS: dict[str, str] = {
    MODE_PRECISE: (
        "Frame-accurate. Re-encodes the clip so it starts and ends exactly where you "
        "chose, with audio and video in sync."
    ),
    MODE_COPY: (
        "No re-encode: fastest and lossless. The start snaps to the nearest earlier "
        "keyframe, so it may begin slightly before your chosen time."
    ),
}

@dataclass(frozen=True)
class AspectPreset:
    key: str
    label: str
    ratio: tuple[int, int] | None
    hint: str


ASPECT_ORIGINAL: str = "Original"

ASPECT_PRESETS: tuple[AspectPreset, ...] = (
    AspectPreset(
        key="Original",
        label="Original",
        ratio=None,
        hint="Preserve source aspect ratio",
    ),
    AspectPreset(
        key="9:16 Vertical",
        label="9:16 Vertical (TikTok/Reels/Shorts)",
        ratio=(9, 16),
        hint="Full screen portrait video for short-form platforms",
    ),
    AspectPreset(
        key="4:5 Vertical",
        label="4:5 Vertical (Instagram feed)",
        ratio=(4, 5),
        hint="Standard vertical format for Instagram in-feed posts",
    ),
    AspectPreset(
        key="1:1 Square",
        label="1:1 Square",
        ratio=(1, 1),
        hint="Square format for Instagram and LinkedIn",
    ),
    AspectPreset(
        key="16:9 Landscape",
        label="16:9 Landscape",
        ratio=(16, 9),
        hint="Standard widescreen horizontal format",
    ),
)

ASPECTS: dict[str, tuple[int, int] | None] = {p.key: p.ratio for p in ASPECT_PRESETS}

FIT_CROP: str = "Crop to fill"
FIT_BARS: str = "Fit with bars"
FIT_BLUR: str = "Blur background"

FIT_MODES: tuple[str, ...] = (FIT_CROP, FIT_BARS, FIT_BLUR)

FIT_HINTS: dict[str, str] = {
    FIT_CROP: "Fills the whole frame by trimming the sides (or top and bottom), centered.",
    FIT_BARS: "Keeps the whole picture and adds black bars above/below or left/right.",
    FIT_BLUR: "Fills the canvas with a blurred version of the video behind the sharp original.",
}
FIT_MAX_SIDE: int = 1080  # "Fit with bars" canvases are limited to 1080 px on their short side

RESOLUTION_PRESETS: tuple[tuple[str, int], ...] = (
    ("Native", 0),
    ("1080×1920 (HD vertical)", 1920),
    ("720×1280", 1280),
    ("1080p (Full HD)", 1080),
    ("720p (HD)", 720),
)

HW_BPP: tuple[float, float, float] = (0.07, 0.10, 0.15)  # bits-per-pixel for hardware encoders by quality
HW_H264_FORMATS: set[str] = {".mp4", ".mov", ".mkv"}


# --------------------------------------------------------------------------- #
# Application Settings
# --------------------------------------------------------------------------- #
@dataclass
class AppSettings:
    analysis: AnalysisSettings = field(default_factory=AnalysisSettings)
    export: ExportSettings = field(default_factory=ExportSettings)
    ffmpeg_override: str = ""
    ffprobe_override: str = ""
    appearance: str = "light"
    last_input_dir: str = ""
    force_cpu: bool = False
    recent_videos: list[str] = field(default_factory=list)
    window_geometry: str = ""


def _parse_analysis_settings(data: dict[str, Any]) -> AnalysisSettings:
    defaults = AnalysisSettings()
    if not isinstance(data, dict):
        return defaults

    raw_min = data.get("min_duration", defaults.min_duration)
    try:
        min_duration = max(MIN_DURATION_LIMIT, min(MAX_DURATION_LIMIT - 1.0, float(raw_min)))
    except (TypeError, ValueError):
        min_duration = defaults.min_duration

    raw_max = data.get("max_duration", defaults.max_duration)
    try:
        max_duration = max(min_duration + 1.0, min(MAX_DURATION_LIMIT, float(raw_max)))
    except (TypeError, ValueError):
        max_duration = max(min_duration + 1.0, min(MAX_DURATION_LIMIT, defaults.max_duration))

    raw_top = data.get("top_n", defaults.top_n)
    try:
        top_n = max(1, min(100, int(raw_top)))
    except (TypeError, ValueError):
        top_n = defaults.top_n

    raw_min_score = data.get("min_score", defaults.min_score)
    try:
        min_score = max(0, min(100, int(raw_min_score)))
    except (TypeError, ValueError):
        min_score = defaults.min_score

    whisper_model = str(data.get("whisper_model", defaults.whisper_model))
    device = str(data.get("device", defaults.device))
    language = data.get("language", defaults.language)
    if language is not None:
        language = str(language).strip()
        if language.lower() in ("", "auto"):
            language = None
    raw_hi_style = str(data.get("hindi_caption_style", defaults.hindi_caption_style)).strip().lower()
    hindi_caption_style = raw_hi_style if raw_hi_style in ("hinglish", "devanagari") else defaults.hindi_caption_style
    language = migrate_legacy_language(language, hindi_caption_style)
    if language == "hi-deva":
        hindi_caption_style = "devanagari"
    elif language == "hi-latn":
        hindi_caption_style = "hinglish"
    raw_zh_script = str(data.get("chinese_script", defaults.chinese_script)).strip().lower()
    chinese_script = raw_zh_script if raw_zh_script in ("simplified", "traditional") else defaults.chinese_script
    auto_model_for_language = bool(data.get("auto_model_for_language", defaults.auto_model_for_language))
    use_llm = bool(data.get("use_llm", defaults.use_llm))
    ollama_model = str(data.get("ollama_model", defaults.ollama_model))
    ollama_url = str(data.get("ollama_url", defaults.ollama_url))

    return AnalysisSettings(
        min_duration=min_duration,
        max_duration=max_duration,
        top_n=top_n,
        min_score=min_score,
        whisper_model=whisper_model,
        device=device,
        language=language,
        hindi_caption_style=hindi_caption_style,
        chinese_script=chinese_script,
        auto_model_for_language=auto_model_for_language,
        use_llm=use_llm,
        ollama_model=ollama_model,
        ollama_url=ollama_url,
    )


def _parse_caption_style(data: dict[str, Any]) -> CaptionStyle:
    defaults = CaptionStyle()
    if not isinstance(data, dict):
        return defaults

    font = str(data.get("font", defaults.font))
    try:
        size_ratio = float(data.get("size_ratio", defaults.size_ratio))
    except (TypeError, ValueError):
        size_ratio = defaults.size_ratio

    primary_color = str(data.get("primary_color", defaults.primary_color))
    highlight_color = str(data.get("highlight_color", defaults.highlight_color))
    outline_color = str(data.get("outline_color", defaults.outline_color))

    try:
        outline = float(data.get("outline", defaults.outline))
    except (TypeError, ValueError):
        outline = defaults.outline

    position = str(data.get("position", defaults.position))
    if position not in {"bottom", "middle", "top"}:
        position = defaults.position

    try:
        margin_v_ratio = float(data.get("margin_v_ratio", defaults.margin_v_ratio))
    except (TypeError, ValueError):
        margin_v_ratio = defaults.margin_v_ratio

    try:
        words_per_line = max(1, int(data.get("words_per_line", defaults.words_per_line)))
    except (TypeError, ValueError):
        words_per_line = defaults.words_per_line

    uppercase = bool(data.get("uppercase", defaults.uppercase))
    highlight_active_word = bool(data.get("highlight_active_word", defaults.highlight_active_word))

    return CaptionStyle(
        font=font,
        size_ratio=size_ratio,
        primary_color=primary_color,
        highlight_color=highlight_color,
        outline_color=outline_color,
        outline=outline,
        position=position,
        margin_v_ratio=margin_v_ratio,
        words_per_line=words_per_line,
        uppercase=uppercase,
        highlight_active_word=highlight_active_word,
    )


def _migrate_aspect(aspect: str) -> str:
    """Migrate legacy or shorthand aspect strings to canonical preset keys."""
    if not aspect:
        return ASPECT_ORIGINAL
    low = aspect.strip().lower()
    if low in ("original", "source", "none", "auto"):
        return ASPECT_ORIGINAL
    if low.startswith("9:16") or low.startswith("9/16") or "tiktok" in low or "reels" in low or "shorts" in low or low in ("portrait", "vertical"):
        return "9:16 Vertical"
    if low.startswith("1:1") or low.startswith("1/1") or "square" in low:
        return "1:1 Square"
    if low.startswith("4:5") or low.startswith("4/5"):
        return "4:5 Vertical"
    if low.startswith("16:9") or low.startswith("16/9") or "landscape" in low or "widescreen" in low:
        return "16:9 Landscape"
    for preset in ASPECT_PRESETS:
        if preset.key.lower() == low or preset.label.lower().startswith(low) or low.startswith(preset.key.lower()):
            return preset.key
    return ASPECT_ORIGINAL if aspect not in ASPECTS else aspect


def _migrate_fit(fit: str) -> str:
    """Migrate legacy or slug fit strings to canonical labels."""
    if not fit:
        return FIT_CROP
    low = fit.strip().lower()
    if "blur" in low:
        return FIT_BLUR
    if "bar" in low or "pad" in low or "fit" in low and "crop" not in low:
        return FIT_BARS
    if "crop" in low or "fill" in low:
        return FIT_CROP
    return fit if fit in FIT_MODES else FIT_CROP


def _parse_export_settings(data: dict[str, Any]) -> ExportSettings:
    defaults = ExportSettings()
    if not isinstance(data, dict):
        return defaults

    raw_out = data.get("output_dir")
    output_dir: Path | None = None
    if raw_out is not None and str(raw_out).strip() != "":
        output_dir = Path(raw_out)

    ext = str(data.get("ext", defaults.ext))
    raw_q = data.get("quality", defaults.quality)
    try:
        quality = max(0, min(2, int(raw_q)))
    except (TypeError, ValueError):
        quality = defaults.quality

    fast_copy = bool(data.get("fast_copy", defaults.fast_copy))
    raw_aspect = str(data.get("aspect", defaults.aspect))
    aspect = _migrate_aspect(raw_aspect)

    raw_fit = str(data.get("fit", defaults.fit))
    fit = _migrate_fit(raw_fit)

    face_aware = bool(data.get("face_aware", defaults.face_aware))
    speaker_focus = bool(data.get("speaker_focus", defaults.speaker_focus))
    captions = bool(data.get("captions", defaults.captions))

    caption_style_data = data.get("caption_style")
    if isinstance(caption_style_data, dict):
        caption_style = _parse_caption_style(caption_style_data)
    else:
        caption_style = CaptionStyle()

    use_hw_encoder = bool(data.get("use_hw_encoder", defaults.use_hw_encoder))
    name_template = str(data.get("name_template", defaults.name_template))
    raw_h = data.get("output_height", defaults.output_height)
    try:
        output_height = max(0, int(raw_h))
    except (TypeError, ValueError):
        output_height = defaults.output_height

    return ExportSettings(
        output_dir=output_dir,
        ext=ext,
        quality=quality,
        fast_copy=fast_copy,
        aspect=aspect,
        fit=fit,
        face_aware=face_aware,
        speaker_focus=speaker_focus,
        captions=captions,
        caption_style=caption_style,
        use_hw_encoder=use_hw_encoder,
        name_template=name_template,
        output_height=output_height,
    )


def default_settings() -> AppSettings:
    """Return an AppSettings instance initialized with factory default values."""
    return AppSettings()


def load_settings(path: Path) -> AppSettings:
    """Load settings from a JSON file, falling back to defaults for any missing/invalid values."""
    defaults = AppSettings()
    try:
        # If path is a directory, append settings.json
        cfg_file = path / "settings.json" if path.is_dir() else path
        if not cfg_file.is_file():
            return defaults
        content = cfg_file.read_text(encoding="utf-8")
        raw = json.loads(content)
        if not isinstance(raw, dict):
            return defaults

        analysis = _parse_analysis_settings(raw.get("analysis", {}))
        export = _parse_export_settings(raw.get("export", {}))
        ffmpeg_override = str(raw.get("ffmpeg_override", defaults.ffmpeg_override))
        ffprobe_override = str(raw.get("ffprobe_override", defaults.ffprobe_override))
        appearance = str(raw.get("appearance", defaults.appearance))
        last_input_dir = str(raw.get("last_input_dir", defaults.last_input_dir))
        force_cpu = bool(raw.get("force_cpu", defaults.force_cpu))
        raw_recents = raw.get("recent_videos", [])
        recent_videos = [str(x) for x in raw_recents if isinstance(x, str)][:8] if isinstance(raw_recents, list) else []
        window_geometry = str(raw.get("window_geometry", defaults.window_geometry))

        return AppSettings(
            analysis=analysis,
            export=export,
            ffmpeg_override=ffmpeg_override,
            ffprobe_override=ffprobe_override,
            appearance=appearance,
            last_input_dir=last_input_dir,
            force_cpu=force_cpu,
            recent_videos=recent_videos,
            window_geometry=window_geometry,
        )
    except Exception:
        return defaults


def save_settings(settings: AppSettings, path: Path) -> None:
    """Save settings atomically to a JSON file (temp file + Path.replace)."""
    data: dict[str, Any] = {
        "analysis": {
            "min_duration": settings.analysis.min_duration,
            "max_duration": settings.analysis.max_duration,
            "top_n": settings.analysis.top_n,
            "min_score": settings.analysis.min_score,
            "whisper_model": settings.analysis.whisper_model,
            "device": settings.analysis.device,
            "language": settings.analysis.language,
            "hindi_caption_style": settings.analysis.hindi_caption_style,
            "chinese_script": settings.analysis.chinese_script,
            "auto_model_for_language": settings.analysis.auto_model_for_language,
            "use_llm": settings.analysis.use_llm,
            "ollama_model": settings.analysis.ollama_model,
            "ollama_url": settings.analysis.ollama_url,
        },
        "export": {
            "output_dir": str(settings.export.output_dir) if settings.export.output_dir is not None else None,
            "ext": settings.export.ext,
            "quality": settings.export.quality,
            "fast_copy": settings.export.fast_copy,
            "aspect": settings.export.aspect,
            "fit": settings.export.fit,
            "face_aware": settings.export.face_aware,
            "speaker_focus": settings.export.speaker_focus,
            "captions": settings.export.captions,
            "caption_style": {
                "font": settings.export.caption_style.font,
                "size_ratio": settings.export.caption_style.size_ratio,
                "primary_color": settings.export.caption_style.primary_color,
                "highlight_color": settings.export.caption_style.highlight_color,
                "outline_color": settings.export.caption_style.outline_color,
                "outline": settings.export.caption_style.outline,
                "position": settings.export.caption_style.position,
                "margin_v_ratio": settings.export.caption_style.margin_v_ratio,
                "words_per_line": settings.export.caption_style.words_per_line,
                "uppercase": settings.export.caption_style.uppercase,
                "highlight_active_word": settings.export.caption_style.highlight_active_word,
            },
            "use_hw_encoder": settings.export.use_hw_encoder,
            "name_template": settings.export.name_template,
            "output_height": settings.export.output_height,
        },
        "ffmpeg_override": settings.ffmpeg_override,
        "ffprobe_override": settings.ffprobe_override,
        "appearance": settings.appearance,
        "last_input_dir": settings.last_input_dir,
        "force_cpu": settings.force_cpu,
        "recent_videos": settings.recent_videos[:8],
        "window_geometry": settings.window_geometry,
    }

    target_file = path / "settings.json" if (path.is_dir() or path.suffix != ".json") else path
    target_file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=target_file.parent, delete=False, encoding="utf-8") as tf:
        tmp_path = Path(tf.name)
        json.dump(data, tf, indent=2)

    tmp_path.replace(target_file)
