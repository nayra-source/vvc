from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from vvc.os_mapping import default_export_ext


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #
class VVCError(Exception):
    """User-presentable error."""


class ToolMissingError(VVCError):
    """ffmpeg/ffprobe missing."""


class Cancelled(Exception):
    """Cooperative cancel; NOT a VVCError."""


# --------------------------------------------------------------------------- #
# Dataclasses
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class VideoInfo:
    path: Path
    duration: float
    width: int
    height: int
    fps: float
    video_codec: str
    audio_codec: str | None
    has_audio: bool
    size_bytes: int
    bit_rate: int = 0
    rotation: int = 0


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float
    prob: float = 1.0


@dataclass
class Segment:
    text: str
    start: float
    end: float
    words: list[Word]


@dataclass
class Transcript:
    language: str
    segments: list[Segment]

    @property
    def is_empty(self) -> bool:
        return not any(seg.words for seg in self.segments)

    def all_words(self) -> list[Word]:
        words: list[Word] = []
        for seg in self.segments:
            words.extend(seg.words)
        return words

    def words_between(self, t0: float, t1: float) -> list[Word]:
        # word fully inside [t0, t1] by midpoint
        out: list[Word] = []
        for seg in self.segments:
            if seg.end < t0:
                continue
            if seg.start > t1:
                break
            for w in seg.words:
                if t0 <= (w.start + w.end) / 2.0 <= t1:
                    out.append(w)
        return out

    def text_between(self, t0: float, t1: float) -> str:
        words = self.words_between(t0, t1)
        return " ".join(w.text for w in words).strip()

    def wpm_between(self, t0: float, t1: float) -> float:
        # 0.0 if <1 s of speech
        words = self.words_between(t0, t1)
        if not words:
            return 0.0
        speech_duration = words[-1].end - words[0].start
        if speech_duration < 1.0:
            return 0.0
        return float(len(words) / (speech_duration / 60.0))


@dataclass
class AudioFeatures:
    hop_s: float
    duration: float
    rms_db: np.ndarray  # dB relative to global peak (<=0)
    silent: np.ndarray  # bool, rms_db < -40
    spikes: np.ndarray  # bool, rising-edge loudness spikes
    onset: np.ndarray  # float 0..1 spectral-flux onset strength


@dataclass
class VisualFeatures:
    step_s: float
    duration: float
    frame_w: int
    frame_h: int
    motion: np.ndarray  # 0..1 per sample
    cuts: list[float]  # scene-cut timestamps (seconds)
    face_cx: np.ndarray  # normalized 0..1 of the LARGEST face, NaN when none
    face_cy: np.ndarray
    face_w: np.ndarray
    face_h: np.ndarray
    face_backend: str  # "yunet" | "haar" | "none"


@dataclass
class AnalysisResult:
    video: VideoInfo
    transcript: Transcript
    audio: AudioFeatures
    visual: VisualFeatures
    whisper_model: str
    language_hint: str | None
    pipeline_version: int
    created_at: float
    translations: dict[str, Transcript] = field(default_factory=dict)


@dataclass
class Candidate:
    start: float
    end: float
    boundary_quality: float  # 0..1


@dataclass
class ScoredClip:
    id: int
    rank: int
    start: float
    end: float
    final_score: int
    text_score: float
    audio_score: float
    visual_score: float
    sentiment: float
    wpm: float
    boundary_quality: float
    hook_text: str
    text: str
    hook_mode: str  # "llm" | "heuristic"
    approved: bool = True

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class CaptionStyle:
    font: str = ""  # "" => platform default chosen at export time
    size_ratio: float = 0.055  # of output height
    primary_color: str = "#FFFFFF"
    highlight_color: str = "#FFD400"
    outline_color: str = "#000000"
    outline: float = 3.0
    position: str = "bottom"  # "bottom"|"middle"|"top"
    margin_v_ratio: float = 0.08
    words_per_line: int = 4
    uppercase: bool = True
    highlight_active_word: bool = True


@dataclass
class AnalysisSettings:
    min_duration: float = 15.0
    max_duration: float = 60.0
    top_n: int = 5
    min_score: int = 0
    whisper_model: str = "base"
    device: str = "auto"  # "auto"|"cpu"|"cuda"
    language: str | None = None  # None = auto-detect spoken language
    hindi_caption_style: str = "hinglish"  # "hinglish"|"devanagari"
    chinese_script: str = "simplified"  # "simplified"|"traditional"
    auto_model_for_language: bool = True  # Step up from 'base' to 'small' for weak/non-English languages
    use_llm: bool = False
    ollama_model: str = "qwen2.5:3b"
    ollama_url: str = "http://localhost:11434"


@dataclass
class ExportSettings:
    output_dir: Path | None = None
    ext: str = field(default_factory=default_export_ext)
    quality: int = 1  # 0 Balanced,1 High,2 Maximum
    fast_copy: bool = False
    aspect: str = "9:16 Vertical"
    fit: str = "Crop to fill"
    face_aware: bool = True
    speaker_focus: bool = True
    captions: bool = True
    caption_style: CaptionStyle = field(default_factory=CaptionStyle)
    use_hw_encoder: bool = True
    name_template: str = "score_{score}_{stem}_{rank:02d}"
    output_height: int = 0


@dataclass
class ExportResult:
    clip_id: int
    ok: bool
    path: Path | None
    mode: str  # "copy"|"encode"|""
    encoder: str
    seconds: float
    error: str | None
    notes: list[str]
