# CONTRACTS.md
# Architecture Contracts and Module Signatures for Viral Video Clipper (`vvc`)

## Global Architectural Rules

1. **Python 3.10–3.12**: Every module starts with `from __future__ import annotations`. Full type hints throughout.
2. **Paths**: `pathlib.Path` only. Never `os.path`, never string-concatenated paths, never hard-coded `/` or `\\`.
3. **Cross-platform**: Windows, macOS (Apple Silicon + Intel), Linux. Never `shell=True`; subprocess arguments are lists of strings or Paths; on Windows always pass `**popen_kwargs()` (hides console windows).
4. **100% Local / Free**: Network is allowed ONLY for:
   - (a) faster-whisper's Hugging Face model download
   - (b) one-time YuNet ONNX face detection model download
   - (c) localhost Ollama API
5. **Complete Code Only**: No `...`, no stub `pass`, no `TODO`, no "rest unchanged". Modules exceeding ~500 lines are split into helper modules in the same package and documented here.
6. **Import Direction** (strictly acyclic):
   ```
   models <- config <- platform_utils <- hardware <- core.events <- {analysis/*, media/*} <- {core.cache, core.workers, core.pipeline} <- gui <- main
   ```
   All `__init__.py` files are empty except `vvc/__init__.py` (`__version__ = "1.3.1"`). No wildcard imports (`import *`).
7. **Stable Signatures**: Names of classes, functions, dataclass fields, and parameters are strictly preserved across tasks.

---

## Module Signatures (Task 1)

### `vvc.models`
Imports: stdlib + `numpy` only. No imports from `vvc`.

```python
class VVCError(Exception): ...
class ToolMissingError(VVCError): ...
class Cancelled(Exception): ...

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
    def is_empty(self) -> bool: ...
    def all_words(self) -> list[Word]: ...
    def words_between(self, t0: float, t1: float) -> list[Word]: ...
    def text_between(self, t0: float, t1: float) -> str: ...
    def wpm_between(self, t0: float, t1: float) -> float: ...

@dataclass
class AudioFeatures:
    hop_s: float
    duration: float
    rms_db: np.ndarray
    silent: np.ndarray
    spikes: np.ndarray
    onset: np.ndarray

@dataclass
class VisualFeatures:
    step_s: float
    duration: float
    frame_w: int
    frame_h: int
    motion: np.ndarray
    cuts: list[float]
    face_cx: np.ndarray
    face_cy: np.ndarray
    face_w: np.ndarray
    face_h: np.ndarray
    face_backend: str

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

@dataclass
class Candidate:
    start: float
    end: float
    boundary_quality: float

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
    hook_mode: str
    approved: bool = True

    @property
    def duration(self) -> float: ...

@dataclass
class CaptionStyle:
    font: str = ""
    size_ratio: float = 0.055
    primary_color: str = "#FFFFFF"
    highlight_color: str = "#FFD400"
    outline_color: str = "#000000"
    outline: float = 3.0
    position: str = "bottom"
    margin_v_ratio: float = 0.08
    words_per_line: int = 4
    uppercase: bool = True
    highlight_active_word: bool = True

@dataclass
class AnalysisSettings:
    min_duration: float = 30.0
    max_duration: float = 50.0
    top_n: int = 5
    min_score: int = 0
    whisper_model: str = "base"
    device: str = "auto"
    language: str | None = None
    use_llm: bool = False
    ollama_model: str = "qwen2.5:3b"
    ollama_url: str = "http://localhost:11434"

@dataclass
class ExportSettings:
    output_dir: Path | None = None
    ext: str = ".mp4"
    quality: int = 1
    fast_copy: bool = False
    aspect: str = "Original"
    fit: str = "Crop to fill"
    face_aware: bool = True
    captions: bool = False
    caption_style: CaptionStyle = field(default_factory=CaptionStyle)
    use_hw_encoder: bool = True
    name_template: str = "score_{score}_{stem}_{rank:02d}"

@dataclass
class ExportResult:
    clip_id: int
    ok: bool
    path: Path | None
    mode: str
    encoder: str
    seconds: float
    error: str | None
    notes: list[str]
```

### `vvc.config`
Imports: `vvc.models` only.

```python
APP_NAME: str = "Viral Video Clipper"
PIPELINE_VERSION: int = 4
VIDEO_EXTS: set[str]
WHISPER_MODELS: tuple[str, ...]
WEIGHT_TEXT: float = 0.40
WEIGHT_AUDIO: float = 0.35
WEIGHT_VISUAL: float = 0.25
HOOK_WINDOW_SEC: float = 5.0
BOUNDARY_BONUS: float = 0.08

FORMATS: dict[str, dict[str, Any]]
KNOWN_EXTS: set[str]
QUALITY_LEVELS: list[str]
DEFAULT_QUALITY: int = 1
X264_CRF: tuple[int, int, int] = (21, 18, 14)
VP9_CRF: tuple[int, int, int] = (33, 29, 23)
MPEG4_Q: tuple[int, int, int] = (5, 3, 2)
AUDIO_ARGS: dict[str, list[str]]
MODE_PRECISE: str = "Precise"
MODE_COPY: str = "Fast copy"
MODE_HINTS: dict[str, str]
ASPECT_ORIGINAL: str = "Original"
ASPECTS: dict[str, tuple[int, int] | None]
FIT_CROP: str = "Crop to fill"
FIT_BARS: str = "Fit with bars"
FIT_BLUR: str = "Blur background"
FIT_HINTS: dict[str, str]
FIT_MAX_SIDE: int = 1080
HW_BPP: tuple[float, float, float] = (0.07, 0.10, 0.15)
HW_H264_FORMATS: set[str] = {".mp4", ".mov", ".mkv"}

@dataclass
class AppSettings:
    analysis: AnalysisSettings = field(default_factory=AnalysisSettings)
    export: ExportSettings = field(default_factory=ExportSettings)
    ffmpeg_override: str = ""
    ffprobe_override: str = ""
    appearance: str = "light"
    last_input_dir: str = ""
    force_cpu: bool = False

def load_settings(path: Path) -> AppSettings: ...
def save_settings(settings: AppSettings, path: Path) -> None: ...
def _migrate_aspect(aspect: str) -> str: ...
def _migrate_fit(fit: str) -> str: ...
```

### `vvc.logging_setup`
Imports: stdlib only.

```python
def setup_logging(logs_dir: Path, level: int = logging.INFO, console: bool = True) -> logging.Logger: ...
def get_logger(name: str) -> logging.Logger: ...
def install_excepthooks() -> None: ...
def get_package_version(pkg_name: str) -> str: ...
def log_environment(logger: logging.Logger) -> None: ...
```

### `vvc.platform_utils`
Imports: `vvc.models`, `vvc.config`, `vvc.logging_setup`.

```python
@dataclass(frozen=True)
class AppDirs:
    config: Path
    cache: Path
    logs: Path
    models: Path
    temp: Path

def get_app_dirs() -> AppDirs: ...
def assets_dir() -> Path: ...
def os_name() -> str: ...  # "windows" | "macos" | "linux"
def popen_kwargs() -> dict: ...
def extra_search_dirs() -> list[Path]: ...
def resolve_tool(name: str, override: str = "") -> Path | None: ...
def require_tools(ffmpeg_override: str = "", ffprobe_override: str = "") -> tuple[Path, Path]: ...
def open_path(path: Path) -> None: ...
def reveal_in_folder(path: Path) -> None: ...
def free_disk_bytes(path: Path) -> int: ...
def safe_filename(name: str, max_len: int = 80) -> str: ...
def unique_path(path: Path) -> Path: ...
def force_ext(path: Path, ext: str) -> Path: ...
def fmt_time(t: float) -> str: ...
def fmt_hms(t: float) -> str: ...
def fmt_eta(seconds: float) -> str: ...
def parse_time(text: str) -> float: ...
def register_process(proc: subprocess.Popen[Any]) -> None: ...
def unregister_process(proc: subprocess.Popen[Any]) -> None: ...
def kill_active_processes() -> None: ...
def purge_stale_temp(temp_dir: Path, max_age_hours: float = 24.0) -> None: ...
```

### `vvc.hardware`
Imports: `vvc.models`, `vvc.config`, `vvc.platform_utils`, `vvc.logging_setup`.

```python
@dataclass(frozen=True)
class EncoderChoice:
    name: str
    input_args: tuple[str, ...] = ()
    filter_suffix: str = ""
    hardware: bool = False

@dataclass(frozen=True)
class HardwareInfo:
    os_name: str
    arch: str
    ffmpeg_path: Path
    ffprobe_path: Path
    ffmpeg_version: str
    encoders: frozenset[str]
    has_libx264: bool
    has_subtitles_filter: bool
    cuda_available: bool
    cuda_device_name: str
    whisper_device: str
    whisper_compute: str
    h264_encoder: EncoderChoice
    notes: tuple[str, ...]

    def summary(self) -> str: ...

@dataclass(frozen=True)
class SelfTestItem:
    name: str
    ok: bool
    detail: str
    fatal: bool

def test_encoder(ffmpeg: Path, choice: EncoderChoice, timeout: float = 20.0) -> tuple[bool, str]: ...
def detect_hardware(settings: AppSettings | None = None, force_cpu: bool = False) -> HardwareInfo: ...
def run_self_test(hw: HardwareInfo | None = None) -> list[SelfTestItem]: ...
def self_test_ok(items: list[SelfTestItem]) -> bool: ...
def format_self_test(items: list[SelfTestItem]) -> str: ...
```

---

## Module Signatures (Task 2)

### `vvc.core.events`
Imports: `vvc.models` only.

```python
LogFn = Callable[[str], None]
ProgressFn = Callable[[float, str], None]

class CancelToken:
    def cancel(self) -> None: ...
    def is_set(self) -> bool: ...
    def raise_if_cancelled(self) -> None: ...
    def wait(self, timeout: float | None = None) -> bool: ...
    def register_process(self, proc: subprocess.Popen[Any]) -> None: ...
    def unregister_process(self, proc: subprocess.Popen[Any]) -> None: ...

@dataclass(frozen=True)
class LogEvent:
    kind: str
    level: str
    text: str

@dataclass(frozen=True)
class ProgressEvent:
    kind: str
    stage: str
    fraction: float
    message: str
    eta_s: float | None = None

@dataclass(frozen=True)
class ItemEvent:
    kind: str
    name: str
    payload: Any

@dataclass(frozen=True)
class DoneEvent:
    kind: str
    payload: Any
    cancelled: bool = False

@dataclass(frozen=True)
class ErrorEvent:
    kind: str
    message: str
    traceback: str = ""

Event = LogEvent | ProgressEvent | ItemEvent | DoneEvent | ErrorEvent

class Emitter:
    def __init__(self, kind: str, sink: Callable[[Event], None]) -> None: ...
    def log(self, text: str, level: str = "info") -> None: ...
    def progress(self, stage: str, fraction: float, message: str = "", eta_s: float | None = None) -> None: ...
    def item(self, name: str, payload: Any) -> None: ...
    def done(self, payload: Any = None, cancelled: bool = False) -> None: ...
    def error(self, message: str, traceback: str = "") -> None: ...
    def log_fn(self) -> LogFn: ...
    def stage_progress(self, stage: str, start: float, end: float) -> ProgressFn: ...
```

### `vvc.core.cache`
Imports: `vvc.models`, `vvc.config`.

```python
def result_to_dict(result: AnalysisResult) -> dict[str, Any]: ...
def result_from_dict(meta: dict[str, Any], arrays: dict[str, np.ndarray]) -> AnalysisResult: ...

class AnalysisCache:
    def __init__(self, cache_dir: Path) -> None: ...
    def key(self, video: Path, whisper_model: str, language: str | None) -> str: ...
    def load(self, video: Path, whisper_model: str, language: str | None) -> AnalysisResult | None: ...
    def save(self, result: AnalysisResult, language: str | None) -> None: ...
    def clear(self) -> int: ...
    def size_bytes(self) -> int: ...
```

### `vvc.core.workers`
Imports: `vvc.models`, `vvc.core.events`.

```python
class UiBridge:
    def put(self, event: Event) -> None: ...
    def drain(self, max_items: int = 200) -> list[Event]: ...
    def clear(self) -> None: ...

class BackgroundTask:
    def __init__(self, kind: str, target: Callable[[CancelToken, Emitter], Any], bridge: UiBridge) -> None: ...
    @property
    def kind(self) -> str: ...
    @property
    def cancel_token(self) -> CancelToken: ...
    @property
    def running(self) -> bool: ...
    def start(self) -> None: ...
    def cancel(self) -> None: ...
    def join(self, timeout: float | None = None) -> None: ...
```

### `vvc.core.pipeline`
Imports: `vvc.models`, `vvc.config`, `vvc.platform_utils`, `vvc.hardware`, `vvc.core.events`, `vvc.core.cache`, and forward analysis/media protocols.

```python
class AnalysisPipeline:
    def __init__(
        self,
        hw: HardwareInfo,
        settings: AnalysisSettings,
        dirs: AppDirs,
        cache: AnalysisCache | None,
        emit: Emitter,
        cancel: CancelToken,
        transcriber: Transcriber | None = None,
    ) -> None: ...
    def analyze(self, video_path: Path, force: bool = False) -> AnalysisResult: ...
    def rank(self, result: AnalysisResult) -> list[ScoredClip]: ...
    def run(self, video_path: Path, force: bool = False) -> tuple[AnalysisResult, list[ScoredClip]]: ...

def run_export_job(
    analysis: AnalysisResult,
    clips: list[ScoredClip],
    settings: ExportSettings,
    hw: HardwareInfo,
    emit: Emitter,
    cancel: CancelToken,
) -> list[ExportResult]: ...

def make_analysis_task(
    video_path: Path,
    settings: AnalysisSettings,
    hw: HardwareInfo,
    dirs: AppDirs,
    cache: AnalysisCache | None,
    force: bool = False,
) -> Callable[[CancelToken, Emitter], tuple[AnalysisResult, list[ScoredClip]]]: ...

def make_rank_task(
    result: AnalysisResult,
    settings: AnalysisSettings,
    hw: HardwareInfo,
    dirs: AppDirs,
) -> Callable[[CancelToken, Emitter], list[ScoredClip]]: ...

def make_export_task(
    analysis: AnalysisResult,
    clips: list[ScoredClip],
    settings: ExportSettings,
    hw: HardwareInfo,
) -> Callable[[CancelToken, Emitter], list[ExportResult]]: ...
```

---

## Module Signatures (Task 3)

### `vvc.analysis.transcribe`
Imports: `vvc.models`, `vvc.hardware`, `vvc.core.events`.

```python
class Transcriber(Protocol):
    name: str = ""
    def transcribe(
        self,
        wav_path: Path,
        language: str | None,
        cancel: CancelToken,
        on_progress: ProgressFn | None = None,
    ) -> Transcript: ...

class FasterWhisperTranscriber:
    name: str = "faster-whisper"
    def __init__(
        self,
        model_name: str,
        hw: HardwareInfo,
        device_pref: str,
        models_dir: Path,
        log: LogFn,
    ) -> None: ...
    def transcribe(
        self,
        wav_path: Path,
        language: str | None,
        cancel: CancelToken,
        on_progress: ProgressFn | None = None,
    ) -> Transcript: ...

def create_transcriber(
    settings: AnalysisSettings,
    hw: HardwareInfo,
    models_dir: Path,
    log: LogFn,
) -> Transcriber: ...
```

### `vvc.analysis.audio`
Imports: `vvc.models`, `vvc.platform_utils`, `vvc.core.events`.

```python
def clamp01(x: float) -> float: ...
def norm(x: float, lo: float, hi: float) -> float: ...
def pace_score(wpm: float) -> float: ...
def temp_wav(ffmpeg: Path, video: Path, cancel: CancelToken) -> Iterator[Path | None]: ...
def load_wav_mono(path: Path) -> tuple[np.ndarray, int]: ...
def analyze_audio(
    samples: np.ndarray,
    sr: int,
    hop_s: float = 0.1,
    cancel: CancelToken | None = None,
) -> AudioFeatures: ...
def window_audio_score(feats: AudioFeatures, t0: float, t1: float, wpm: float) -> float: ...
```

### `vvc.analysis.visual`
Imports: `vvc.models`, `vvc.core.events`.

```python
YUNET_URL: str
YUNET_NAME: str

def ensure_yunet(models_dir: Path, assets: Path, log: LogFn | None = None) -> Path | None: ...
def analyze_visual(
    video: Path,
    info: VideoInfo,
    models_dir: Path,
    assets: Path,
    cancel: CancelToken,
    on_progress: ProgressFn | None = None,
    log: LogFn | None = None,
) -> VisualFeatures: ...
def window_visual_score(feats: VisualFeatures, t0: float, t1: float) -> float: ...
```

### `vvc.analysis.text`
Imports: `vvc.models`, `vvc.config`, `vvc.core.events`, `vvc.analysis.audio`.

```python
POWER_WORDS: set[str]
QUESTION_STARTERS: set[str]

@dataclass(frozen=True)
class TextScore:
    score: float
    hook: float
    sentiment: float
    pacing: float
    wpm: float
    hook_text: str
    mode: str

class OllamaClient:
    def __init__(self, url: str, model: str, log: LogFn) -> None: ...
    def available(self) -> bool: ...
    def rate(self, hook_text: str, full_text: str) -> float | None: ...

class TextScorer:
    def __init__(self, transcript: Transcript) -> None: ...
    def score(self, t0: float, t1: float) -> TextScore: ...

def llm_blend(heuristic: TextScore, llm_score: float | None) -> TextScore: ...
```

### `vvc.analysis.candidates`
Imports: `vvc.models`.

```python
def generate_candidates(
    transcript: Transcript,
    audio: AudioFeatures,
    visual: VisualFeatures,
    duration: float,
    min_len: float,
    max_len: float,
) -> list[Candidate]: ...
```

### `vvc.analysis.scoring`
Imports: `vvc.models`, `vvc.config`, `vvc.core.events`, `vvc.analysis.audio`, `vvc.analysis.visual`, `vvc.analysis.text`.

```python
def overlap_ratio(a_start: float, a_end: float, b_start: float, b_end: float) -> float: ...
def score_candidates(
    candidates: list[Candidate],
    analysis: AnalysisResult,
    settings: AnalysisSettings,
    llm: OllamaClient | None,
    cancel: CancelToken,
    on_progress: ProgressFn | None = None,
    log: LogFn | None = None,
) -> list[ScoredClip]: ...
def select_top(
    clips: list[ScoredClip],
    top_n: int,
    min_score: int,
    max_overlap: float = 0.25,
) -> list[ScoredClip]: ...
```


---

## Module Signatures (Task 4)

### `vvc.media.probe`
Imports: `vvc.models`, `vvc.platform_utils`.

```python
def probe(ffprobe: Path, path: Path) -> VideoInfo: ...
```

### `vvc.media.encoders`
Imports: `vvc.hardware`, `vvc.models`, `vvc.platform_utils`.

```python
def available_encoders(ffmpeg: Path) -> frozenset[str]: ...
def pick_audio_encoder(ext: str, encoders: frozenset[str]) -> str: ...
def select_video_encoder(
    target_codec: str,
    hw: HardwareInfo,
    pref: str,
    available: frozenset[str],
) -> tuple[str, bool]: ...
def video_args(encoder: str, crf: int, preset: str) -> list[str]: ...
def audio_args(encoder: str, bitrate: str = "192k") -> list[str]: ...
def copy_compatible(src: VideoInfo, target_ext: str, reframe_mode: str, has_captions: bool) -> bool: ...
```

### `vvc.media.reframe`
Imports: `vvc.models`.

```python
def static_reframe(
    src_w: int,
    src_h: int,
    target_ar: float,
    mode: str,
    pad_color: str = "black",
) -> tuple[int, int, str]: ...
def piecewise_linear_expr(
    times: list[float],
    values: list[float],
    min_val: float,
    max_val: float,
) -> str: ...
def compute_crop_path(
    visual: VisualFeatures | None,
    t0: float,
    t1: float,
    crop_w: int,
    crop_h: int,
    src_w: int,
    src_h: int,
    damping: float = 0.85,
) -> str: ...
def build_reframe(
    src_w: int,
    src_h: int,
    target_aspect: str,
    mode: str,
    pad_color: str,
    visual: VisualFeatures | None,
    t0: float,
    t1: float,
) -> tuple[int, int, str | None]: ...
```

### `vvc.media.captions`
Imports: `vvc.models`, `vvc.config`.

```python
def default_caption_font() -> str: ...
def subtitles_filter(ass_path: Path, ffmpeg: Path) -> str: ...
def build_ass(
    words: list[Word],
    out_path: Path,
    style: CaptionStyle,
    video_w: int,
    video_h: int,
    clip_start: float,
) -> Path: ...
```

### `vvc.media.preview`
Imports: `vvc.models`, `vvc.platform_utils`, `vvc.media.captions`, `vvc.media.reframe`.

```python
def grab_frame(ffmpeg: Path, video_path: Path, timestamp_s: float, width: int = 320) -> bytes: ...
def grab_pil(ffmpeg: Path, video_path: Path, timestamp_s: float, width: int = 320) -> Any: ...
def render_preview_clip(
    ffmpeg: Path,
    video_path: Path,
    start: float,
    duration: float,
    out_path: Path,
    filters: list[str] | None = None,
) -> Path: ...
def find_ffplay() -> Path | None: ...
def play_segment(
    ffplay: Path,
    video_path: Path,
    start: float,
    duration: float,
    filters: list[str] | None = None,
) -> subprocess.Popen: ...
```

### `vvc.media.export`
Imports: `vvc.models`, `vvc.config`, `vvc.platform_utils`, `vvc.hardware`, `vvc.core.events`, `vvc.media.probe`, `vvc.media.encoders`, `vvc.media.reframe`, `vvc.media.captions`.

```python
def container_signature_ok(path: Path, ext: str) -> bool: ...
def build_output_path(
    out_dir: Path,
    src_name: str,
    clip: ScoredClip,
    pattern: str,
    ext: str,
) -> Path: ...
def build_command(
    ffmpeg: Path,
    src: Path,
    start: float,
    duration: float,
    out_path: Path,
    mode: str,
    v_enc: str,
    v_args: list[str],
    a_enc: str,
    a_args: list[str],
    vf_chain: list[str],
    container_fmt: str,
) -> list[str]: ...
def run_ffmpeg(
    cmd: list[str],
    duration: float,
    cancel: CancelToken,
    on_progress: ProgressFn | None = None,
    cwd: Path | None = None,
) -> None: ...
def verify_output(ffprobe: Path, path: Path, expected_duration: float, tolerance: float = 1.5) -> None: ...
def write_report(
    results: list[ExportResult],
    clips: list[ScoredClip],
    video: VideoInfo,
    out_dir: Path,
) -> tuple[Path, Path]: ...
def export_clips(
    video: VideoInfo,
    clips: list[ScoredClip],
    settings: ExportSettings,
    transcript: Transcript | None,
    visual: VisualFeatures | None,
    hw: HardwareInfo,
    emit: Emitter,
    cancel: CancelToken,
) -> list[ExportResult]: ...
```


---

## Module Signatures (Task 5)

### `vvc.gui.theme`
Imports: `customtkinter`, `tkinter.ttk`.

```python
WHITE: str
BG: str
PANEL: str
BORDER: str
BORDER_DARK: str
TEXT: str
MUTED: str
FAINT: str
NAVY: str
BLUE: str
BLUE_HOVER: str
BLUE_SOFT: str
LAV_1: str
LAV_2: str
LAV_3: str
LAV_4: str
LAV_5: str
OK: str
WARN: str
ERR: str

def F(size: int = 13, weight: str = "normal") -> ctk.CTkFont: ...
def apply_appearance(mode: str = "Light") -> None: ...
def style_treeview(style: ttk.Style) -> None: ...
```

### `vvc.gui.widgets`
Imports: `tkinter`, `customtkinter`, `vvc.gui.theme`, `vvc.core.events`, `vvc.platform_utils`.

```python
class PanelHost(Protocol):
    def start_task(self, kind: str, target: Callable[..., Any]) -> None: ...
    def cancel_task(self) -> None: ...
    def show_tab(self, name: str) -> None: ...
    def show_error(self, title: str, message: str) -> None: ...
    def set_status(self, text: str) -> None: ...
    def save_settings(self) -> None: ...
    def request_probe(self, path: Path) -> None: ...

def primary_button(parent: Any, text: str, command: Callable[[], None] | None = None, width: int = 120, height: int = 38, **kw: Any) -> ctk.CTkButton: ...
def secondary_button(parent: Any, text: str, command: Callable[[], None] | None = None, width: int = 100, height: int = 36, **kw: Any) -> ctk.CTkButton: ...
def text_entry(parent: Any, var: tk.StringVar | None = None, placeholder: str = "", width: int = 140, height: int = 36, **kw: Any) -> ctk.CTkEntry: ...

class Segmented(ctk.CTkFrame):
    def __init__(self, parent: Any, values: list[str], command: Callable[[str], None] | None = None, height: int = 36, **kw: Any) -> None: ...
    def set(self, value: str, notify: bool = False) -> None: ...
    def get(self) -> str: ...
    def set_enabled(self, enabled: bool) -> None: ...

class Dialog(ctk.CTkToplevel):
    def __init__(self, parent: Any, title: str, message: str, kind: str = "info", confirm: bool = False, yes_text: str = "OK", no_text: str = "Cancel") -> None: ...
    @classmethod
    def show_info(cls, parent: Any, title: str, message: str) -> None: ...
    @classmethod
    def show_error(cls, parent: Any, title: str, message: str) -> None: ...
    @classmethod
    def ask_yes_no(cls, parent: Any, title: str, message: str) -> bool: ...

class LabeledSlider(ctk.CTkFrame):
    def __init__(self, parent: Any, label: str, from_: float, to: float, default: float, steps: int | None = None, unit: str = "", on_change: Callable[[float], None] | None = None, **kw: Any) -> None: ...
    def get(self) -> float: ...
    def set(self, val: float) -> None: ...

class ScoreBar(ctk.CTkFrame):
    def __init__(self, parent: Any, label: str, **kw: Any) -> None: ...
    def set(self, value: float) -> None: ...

class ProgressBlock(ctk.CTkFrame):
    def __init__(self, parent: Any, **kw: Any) -> None: ...
    def update_progress(self, event: ProgressEvent) -> None: ...
    def reset(self, ready_text: str = "Ready") -> None: ...

class LogBox(ctk.CTkFrame):
    def __init__(self, parent: Any, max_lines: int = 2000, height: int = 150, **kw: Any) -> None: ...
    def append(self, text: str, level: str = "info") -> None: ...
    def clear(self) -> None: ...

class FolderPicker(ctk.CTkFrame):
    def __init__(self, parent: Any, label: str, initial_path: Path | None = None, on_change: Callable[[Path], None] | None = None, placeholder: str = "", **kw: Any) -> None: ...
    def get(self) -> Path | None: ...
    def set(self, path: Path | None) -> None: ...
```

### `vvc.gui.state`
Imports: `vvc.config`, `vvc.core.cache`, `vvc.core.workers`, `vvc.hardware`, `vvc.models`, `vvc.platform_utils`. NO widget imports.

```python
@dataclass
class AppState:
    settings: AppSettings
    hw: HardwareInfo | None
    dirs: AppDirs
    cache: AnalysisCache
    bridge: UiBridge
    video: VideoInfo | None = None
    analysis: AnalysisResult | None = None
    clips: list[ScoredClip] = field(default_factory=list)
    task: BackgroundTask | None = None
    results: list[ExportResult] = field(default_factory=list)

    def busy(self) -> bool: ...
    def output_dir(self) -> Path | None: ...
    def approved_clips(self) -> list[ScoredClip]: ...
```

### `vvc.gui.panels.source_panel`
Imports: `customtkinter`, `vvc.config`, `vvc.core.events`, `vvc.gui.state`, `vvc.gui.theme`, `vvc.gui.widgets`, `vvc.hardware`, `vvc.media.preview`, `vvc.models`, `vvc.platform_utils`.

```python
class SourcePanel(ctk.CTkFrame):
    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None: ...
    def on_event(self, event: Event) -> None: ...
    def refresh(self) -> None: ...
```

### `vvc.gui.panels.analysis_panel`
Imports: `customtkinter`, `vvc.analysis.text`, `vvc.config`, `vvc.core.events`, `vvc.core.pipeline`, `vvc.gui.state`, `vvc.gui.theme`, `vvc.gui.widgets`, `vvc.models`.

```python
class AnalysisPanel(ctk.CTkFrame):
    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None: ...
    def on_event(self, event: Event) -> None: ...
    def refresh(self) -> None: ...
```

### `vvc.gui.panels.review_panel`
Imports: `customtkinter`, `tkinter.ttk`, `vvc.core.events`, `vvc.gui.state`, `vvc.gui.theme`, `vvc.gui.widgets`, `vvc.media.preview`, `vvc.media.reframe`, `vvc.models`, `vvc.platform_utils`.

```python
class ReviewPanel(ctk.CTkFrame):
    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None: ...
    def on_event(self, event: Event) -> None: ...
    def refresh(self) -> None: ...
```

### `vvc.gui.panels.export_panel`
Imports: `customtkinter`, `vvc.config`, `vvc.core.events`, `vvc.core.pipeline`, `vvc.gui.state`, `vvc.gui.theme`, `vvc.gui.widgets`, `vvc.media.export`, `vvc.models`, `vvc.platform_utils`.

```python
class ExportPanel(ctk.CTkFrame):
    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None: ...
    def on_event(self, event: Event) -> None: ...
    def refresh(self) -> None: ...
```

### `vvc.gui.app`
Imports: `customtkinter`, `tkinter.ttk`, `vvc.config`, `vvc.core.cache`, `vvc.core.events`, `vvc.core.workers`, `vvc.gui.state`, `vvc.gui.theme`, `vvc.gui.widgets`, `vvc.gui.panels.*`, `vvc.hardware`, `vvc.media.probe`, `vvc.models`, `vvc.platform_utils`.

```python
class App(ctk.CTk):
    def __init__(self) -> None: ...
    def start_task(self, kind: str, target: Callable[..., Any]) -> None: ...
    def cancel_task(self) -> None: ...
    def show_tab(self, name: str) -> None: ...
    def show_error(self, title: str, message: str) -> None: ...
    def set_status(self, text: str) -> None: ...
    def save_settings(self) -> None: ...
    def request_probe(self, path: Path) -> None: ...

def run_app() -> int: ...
```

### `main.py`
```python
def main(argv: list[str] | None = None) -> int: ...
```

---

## Phase 1 Updates & Hardened Signatures

### `vvc.gui.widgets`
```python
class PanelHost(Protocol):
    def start_task(self, kind: str, target: Callable[..., Any]) -> None: ...
    def cancel_task(self) -> None: ...
    def show_tab(self, name: str) -> None: ...
    def show_error(self, title: str, message: str) -> None: ...
    def set_status(self, text: str) -> None: ...
    def save_settings(self) -> None: ...
    def request_probe(self, path: Path) -> None: ...
    def report_ui_error(self, context: str, exc: BaseException) -> None: ...

def safe_callback(fn: Callable[..., Any]) -> Callable[..., Any]: ...
def set_global_ui_error_handler(handler: Callable[[str, BaseException], None]) -> None: ...

class ProgressBlock(ctk.CTkFrame):
    def reset(self, ready_text: str = "Ready") -> None: ...
```

### `vvc.media.preview`
```python
def grab_frame(
    ffmpeg: Path,
    video: Path,
    t: float,
    max_width: int = 640,
    vf_prefix: str = "",
    width: int | None = None,
) -> bytes | None: ...

def render_preview_clip(
    ffmpeg: Path,
    video: Path,
    start: float,
    end: float,
    out_path: Path,
    cancel: CancelToken | None = None,
    max_height: int = 480,
) -> Path: ...

def find_ffplay(ffmpeg: Path | None = None) -> Path | None: ...
```

### `vvc.hardware`
```python
def test_encoder(ffmpeg: Path, choice: EncoderChoice | str, timeout: float = 20.0) -> tuple[bool, str]: ...
```

### `vvc.gui.app`
```python
class App(ctk.CTk):
    def report_ui_error(self, context: str, exc: BaseException, log: bool = True) -> None: ...
```

---

## Phase 2 Contracts: Aspect Ratio Presets, Reframing & Controllers

### `vvc.config`
```python
@dataclass(frozen=True)
class AspectPreset:
    key: str
    label: str
    ratio: tuple[int, int] | None
    hint: str

ASPECT_PRESETS: tuple[AspectPreset, ...]
ASPECTS: dict[str, tuple[int, int] | None]
FIT_CROP: str = "Crop to fill"
FIT_BARS: str = "Fit with bars"
FIT_BLUR: str = "Blur background"
FIT_MODES: tuple[str, ...]
RESOLUTION_PRESETS: tuple[tuple[str, int], ...]

def _migrate_aspect(aspect: str) -> str: ...
def _migrate_fit(fit: str) -> str: ...
```

### `vvc.models`
```python
@dataclass
class ExportSettings:
    output_dir: Path | None = None
    ext: str = ".mp4"
    quality: int = 1
    fast_copy: bool = False
    aspect: str = "Original"
    fit: str = "Crop to fill"
    face_aware: bool = True
    captions: bool = False
    caption_style: CaptionStyle = field(default_factory=CaptionStyle)
    use_hw_encoder: bool = True
    name_template: str = "score_{score}_{stem}_{rank:02d}"
    output_height: int = 0
```

### `vvc.media.reframe`
```python
@dataclass(frozen=True)
class ReframePlan:
    vf: list[str]
    out_w: int
    out_h: int
    dynamic: bool
    notes: list[str]
    filter_complex: str = ""

def static_reframe(
    aspect: str,
    fit: str,
    width: int,
    height: int,
    pad_color: str = "black",
) -> tuple[list[str], int, int]: ...

def blur_reframe_filter(
    aspect: str,
    width: int,
    height: int,
) -> tuple[str, int, int]: ...

def build_reframe(
    aspect: str,
    fit: str,
    info: VideoInfo,
    visual: VisualFeatures | None,
    t0: float,
    t1: float,
    face_aware: bool,
) -> ReframePlan: ...

def preview_filter(
    aspect: str,
    fit: str,
    info: VideoInfo,
    visual: VisualFeatures | None,
    t0: float,
    t1: float,
    face_aware: bool,
    t_preview: float | None = None,
) -> tuple[str, int, int]: ...

def final_size(
    aspect: str,
    fit: str,
    src_w: int,
    src_h: int,
    output_height: int = 0,
) -> tuple[int, int]: ...
```

### `vvc.gui.controllers`
```python
class ExportController:
    def __init__(self, state: AppState, on_change: Callable[[], None] | None = None) -> None: ...
    @property
    def settings(self) -> ExportSettings: ...
    @staticmethod
    def aspect_presets() -> tuple[AspectPreset, ...]: ...
    @staticmethod
    def fit_modes() -> tuple[str, ...]: ...
    @staticmethod
    def resolution_presets() -> tuple[tuple[str, int], ...]: ...
    def aspect_labels(self) -> list[str]: ...
    def current_aspect_label(self) -> str: ...
    def set_aspect_by_label(self, label: str) -> None: ...
    def set_fit(self, fit: str) -> None: ...
    def set_face_aware(self, enabled: bool) -> None: ...
    def can_enable_face_aware(self) -> bool: ...
    def set_output_height(self, height: int) -> None: ...
    def set_format(self, ext: str) -> None: ...
    def set_fast_copy(self, fast_copy: bool) -> None: ...
    def set_captions(self, enabled: bool) -> None: ...
    def set_highlight_color(self, hex_color: str) -> None: ...
    def set_hw_encoder(self, enabled: bool) -> None: ...
    def set_name_template(self, tmpl: str) -> None: ...
    def set_output_dir(self, path: Path | None) -> None: ...
    def snapshot_settings(self) -> ExportSettings: ...
```

---

## Phase 3 — Studio Design System & Shell Architecture

### `vvc.gui.theme`
```python
class T:
    BG: str = "#0E1014"
    SURFACE: str = "#14181F"
    RAISED: str = "#1B2029"
    OVERLAY: str = "#232A36"
    BORDER: str = "#2A3140"
    BORDER_STRONG: str = "#3A4357"
    TEXT: str = "#E8ECF3"
    TEXT_DIM: str = "#9AA4B5"
    TEXT_FAINT: str = "#6B7586"
    ACCENT: str = "#4C8DFF"
    ACCENT_HOVER: str = "#6AA0FF"
    ACCENT_PRESS: str = "#3A74DB"
    ACCENT_SOFT: str = "#1C2D4D"
    OK: str = "#2FC68A"
    WARN: str = "#F5B544"
    DANGER: str = "#F2575D"
    INFO: str = "#58B7F5"
    SCORE_HI: str = "#2FC68A"
    SCORE_MID: str = "#F5B544"
    SCORE_LO: str = "#6B7586"
    R_SM: int = 6
    R_MD: int = 10
    R_LG: int = 14
    SP: tuple[int, ...] = (0, 4, 8, 12, 16, 24, 32)

UI_FONT: str
MONO_FONT: str

def font(size: int = 13, weight: str = "normal", mono: bool = False) -> ctk.CTkFont: ...
def score_color(score: float | int) -> str: ...
def style_ttk(root: tk.Misc | None = None) -> None: ...
```

### `vvc.gui.icons`
```python
ALL_ICONS: set[str]

def draw_icon_image(name: str, size: int = 16, color: str = T.TEXT) -> Image.Image: ...
def icon(name: str, size: int = 16, color: str = T.TEXT) -> ctk.CTkImage: ...
```

### `vvc.gui.widgets`
```python
class Button(ctk.CTkButton):
    def __init__(
        self,
        master: tk.Misc,
        text: str = "",
        variant: Literal["primary", "secondary", "ghost", "danger"] = "secondary",
        icon_name: str | None = None,
        shortcut: str | None = None,
        tooltip: str | None = None,
        command: Callable[[], None] | None = None,
        **kwargs: Any,
    ) -> None: ...
    def set_loading(self, loading: bool) -> None: ...

class IconButton(ctk.CTkButton):
    def __init__(
        self,
        master: tk.Misc,
        icon_name: str,
        tooltip: str | None = None,
        command: Callable[[], None] | None = None,
        size: int = 28,
        icon_size: int = 14,
        **kwargs: Any,
    ) -> None: ...

class Card(ctk.CTkFrame):
    def __init__(self, master: tk.Misc, padding: int = 16, border: bool = True, **kwargs: Any) -> None: ...

class Section(ctk.CTkFrame):
    def __init__(
        self,
        master: tk.Misc,
        title: str = "",
        subtitle: str | None = None,
        action_btn: ctk.CTkBaseClass | None = None,
        **kwargs: Any,
    ) -> None: ...

class Chip(ctk.CTkFrame):
    def __init__(
        self,
        master: tk.Misc,
        text: str,
        kind: Literal["neutral", "ok", "warn", "danger", "accent"] = "neutral",
        icon_name: str | None = None,
        tooltip: str | None = None,
        **kwargs: Any,
    ) -> None: ...
    def set_content(self, text: str, kind: Literal["neutral", "ok", "warn", "danger", "accent"] = "neutral") -> None: ...

class SegmentedControl(ctk.CTkSegmentedButton): ...
class Toggle(ctk.CTkSwitch): ...
class LabeledField(ctk.CTkFrame):
    def set_error(self, message: str | None) -> None: ...

class Stepper(ctk.CTkFrame):
    def get(self) -> int: ...
    def set(self, val: int) -> None: ...

class Slider(ctk.CTkFrame):
    def get(self) -> float: ...
    def set(self, val: float) -> None: ...

class Tooltip:
    def __init__(self, widget: tk.Misc, text: str, delay_ms: int = 400) -> None: ...
    def update_text(self, text: str) -> None: ...

class ScoreBadge(ctk.CTkFrame):
    def set_score(self, score: int | float) -> None: ...

class ScoreRing(ctk.CTkCanvas):
    def set_score(self, score: int | float) -> None: ...

class ProgressDock(ctk.CTkFrame):
    def set_progress(self, task_name: str, stage_name: str, pct: float, eta_s: float | None = None) -> None: ...
    def hide(self) -> None: ...

class Toast(ctk.CTkFrame): ...
class ToastManager:
    def show(self, message: str, kind: Literal["info", "ok", "warn", "error"] = "info", duration_ms: int = 4000) -> None: ...

class EmptyState(ctk.CTkFrame): ...
class Dialog(ctk.CTkToplevel): ...
class LogDrawer(ctk.CTkFrame):
    def append(self, text: str, level: str = "info") -> None: ...
    def clear(self) -> None: ...
```

### `vvc.gui.workspaces`
```python
class SourceWorkspace(ctk.CTkFrame):
    def __init__(self, master: tk.Misc, state: AppState, bridge: UiBridge, on_next: Callable[[], None] | None = None) -> None: ...

class AnalyzeWorkspace(ctk.CTkFrame):
    def __init__(self, master: tk.Misc, state: AppState, bridge: UiBridge, on_next: Callable[[], None] | None = None, on_back: Callable[[], None] | None = None) -> None: ...

class ReviewWorkspace(ctk.CTkFrame):
    def __init__(self, master: tk.Misc, state: AppState, bridge: UiBridge, on_next: Callable[[], None] | None = None, on_back: Callable[[], None] | None = None) -> None: ...
    def refresh(self) -> None: ...

class ExportWorkspace(ctk.CTkFrame):
    def __init__(self, master: tk.Misc, state: AppState, bridge: UiBridge, on_back: Callable[[], None] | None = None) -> None: ...
    def refresh(self) -> None: ...
```

### `vvc.gui.app`
```python
class App(ctk.CTk):
    def __init__(self) -> None: ...
    def show_tab(self, key: str) -> None: ...
```

---

## Module Signatures (Phase 5 Redesign)

### `vvc.config`
- `AppSettings.recent_videos: list[str]` (max 8 recent opened video files)
- `AppSettings.window_geometry: str` (persisted window size & position)

### `vvc.gui.panels.source_panel`
```python
class SourcePanel(ctk.CTkFrame):
    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None: ...
    def refresh(self) -> None: ...
    def on_event(self, event: Event) -> None: ...
```

### `vvc.gui.panels.analysis_panel`
```python
class AnalysisPanel(ctk.CTkFrame):
    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None: ...
    def refresh(self) -> None: ...
    def on_event(self, event: Event) -> None: ...
```

### `vvc.gui.panels.export_panel`
```python
class ExportPanel(ctk.CTkFrame):
    def __init__(self, master: Any, state: AppState, host: PanelHost) -> None: ...
    def refresh(self) -> None: ...
    def on_event(self, event: Event) -> None: ...
```






---

## Module Signatures (Downloader — `vvc.download`)

Imports: `vvc.models`, `vvc.platform_utils`, `vvc.hardware`, `vvc.core.events`, `vvc.media.probe`. No `tkinter`/`customtkinter`, no `vvc.gui`, no `vvc.analysis`.

```python
def fetch_stream_info(url: str, cap: int | None, emit: Emitter, cancel: CancelToken, cached: StreamInfo | None = None) -> StreamInfo: ...
def reselect(info: StreamInfo, cap: int | None, mode: str) -> StreamInfo: ...
def plan_download(info: StreamInfo, request: DownloadRequest, hw: HardwareInfo) -> Plan: ...
def describe_plan(plan: Plan, info: StreamInfo, hw: HardwareInfo) -> PlanSummary: ...
def estimate_output_bytes(plan: Plan, info: StreamInfo) -> float: ...
def download_video(request: DownloadRequest, hw: HardwareInfo, emit: Emitter, cancel: CancelToken, tmp_root: Path) -> DownloadResult: ...
def summarize(info: StreamInfo) -> dict[str, Any]: ...
def friendly_error(exc: BaseException) -> UserError: ...
```
