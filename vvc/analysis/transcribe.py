from __future__ import annotations

import logging
import os
import platform
import sys
import threading
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from vvc.core.events import CancelToken, LogFn, ProgressFn
from vvc.hardware import HardwareInfo
from vvc.languages import get_asr_code, recommended_model_for_language, tokenize_caption_text
from vvc.models import AnalysisSettings, Cancelled, Segment, Transcript, VVCError, Word
from vvc.platform_utils import resolve_bundled_whisper_model

logger = logging.getLogger("vvc.analysis.transcribe")

_MODEL_CACHE_LOCK = threading.Lock()
_MODEL_CACHE: dict[tuple[str, str, str, int], Any] = {}


def clear_model_cache() -> None:
    """Clear cached WhisperModel instances (primarily for tests)."""
    with _MODEL_CACHE_LOCK:
        _MODEL_CACHE.clear()


def _recommended_cpu_threads() -> int:
    """Leave 2 cores of headroom for parallel visual analysis and UI responsiveness."""
    cores = os.cpu_count() or 4
    return max(2, cores - 2)


def _apply_pyav_patch() -> None:
    """Compatibility patch for PyAV >= 13 where 'metadata_errors' was removed,

    which faster-whisper's decode_audio still passes.
    """
    try:
        import av
        import av.container
        import av.container.core

        orig_av_open = av.open
        if not getattr(av.open, "_vvc_patched", False):
            def _compat_av_open(*args: Any, **kwargs: Any) -> Any:
                kwargs.pop("metadata_errors", None)
                return orig_av_open(*args, **kwargs)

            _compat_av_open._vvc_patched = True  # type: ignore[attr-defined]
            av.open = _compat_av_open
            av.container.open = _compat_av_open
            av.container.core.open = _compat_av_open
    except Exception:
        pass


_apply_pyav_patch()


class Transcriber(Protocol):
    """Protocol for audio transcription engines."""

    name: str = ""

    def transcribe(
        self,
        audio_input: Path | np.ndarray,
        language: str | None,
        cancel: CancelToken,
        on_progress: ProgressFn | None = None,
    ) -> Transcript: ...


def _build_transcript_from_segments(
    segments_gen: Any,
    detected_lang: str,
    total_duration: float,
    cancel: CancelToken,
    on_progress: ProgressFn | None,
) -> Transcript:
    segments: list[Segment] = []
    for seg in segments_gen:
        cancel.raise_if_cancelled()

        seg_words: list[Word] = []
        raw_words = seg.get("words") if isinstance(seg, dict) else getattr(seg, "words", None)
        if raw_words:
            for w in raw_words:
                if isinstance(w, dict):
                    w_start = float(w.get("start", 0.0))
                    w_end = float(w.get("end", 0.0))
                    w_text = str(w.get("word", w.get("text", ""))).strip()
                    prob = float(w.get("probability", w.get("prob", 1.0)))
                else:
                    w_start = float(w.start)
                    w_end = float(w.end)
                    w_text = str(w.word).strip()
                    prob = float(getattr(w, "probability", 1.0))

                if total_duration > 0:
                    w_end = min(w_end, total_duration)
                    w_start = min(w_start, w_end)
                if w_end > w_start and w_text:
                    seg_words.append(Word(text=w_text, start=w_start, end=w_end, prob=prob))

        if isinstance(seg, dict):
            seg_start = float(seg.get("start", 0.0))
            seg_end = float(seg.get("end", 0.0))
            seg_text = str(seg.get("text", "")).strip()
        else:
            seg_start = float(seg.start)
            seg_end = float(seg.end)
            seg_text = str(seg.text).strip()

        if total_duration > 0:
            seg_end = min(seg_end, total_duration)
            seg_start = min(seg_start, seg_end)

        if not seg_words and seg_text and seg_end > seg_start:
            tokens = tokenize_caption_text(seg_text, detected_lang)
            if tokens:
                span = max(0.05, seg_end - seg_start)
                weights = [max(1, len(tok)) for tok in tokens]
                total_w = float(sum(weights))
                cur = seg_start
                for tok, wt in zip(tokens, weights, strict=True):
                    dur = span * (wt / total_w)
                    nxt = min(seg_end, cur + dur)
                    seg_words.append(Word(text=tok, start=round(cur, 3), end=round(max(cur + 0.01, nxt), 3), prob=1.0))
                    cur = nxt

        segments.append(
            Segment(
                text=seg_text,
                start=seg_start,
                end=seg_end,
                words=seg_words,
            )
        )

        if on_progress is not None and total_duration > 0:
            fraction = min(1.0, max(0.0, seg_end / total_duration))
            on_progress(fraction, f"{seg_end:.1f}s / {total_duration:.1f}s ({len(segments)} segments)")

    if on_progress is not None:
        on_progress(1.0, "Transcription complete")

    return Transcript(language=detected_lang, segments=segments)


_URDU_DISTINCTIVE_MARKERS = frozenset({
    "شکریہ", "خدا", "السلام", "جناب", "محترم", "حضور",
    "پاکستان", "لاہور", "کراچی", "اردو", "انشاءاللہ", "ماشاءاللہ",
})


def _looks_distinctively_urdu(text: str) -> bool:
    return any(marker in text for marker in _URDU_DISTINCTIVE_MARKERS)


class FasterWhisperTranscriber:
    """Transcription engine backed by faster-whisper (CTranslate2) with batching & model cache."""

    name = "faster-whisper"

    def __init__(
        self,
        model_name: str,
        hw: HardwareInfo,
        device_pref: str,
        models_dir: Path,
        log: LogFn,
        initial_prompt: str | None = None,
    ) -> None:
        self.model_name = model_name
        self.hw = hw
        self.device_pref = device_pref
        self.models_dir = models_dir
        self.log = log
        self.initial_prompt = initial_prompt
        self._model: Any | None = None
        self._active_device: str = "cpu"
        self._active_compute: str = "int8"

    def _resolve_device_config(self) -> tuple[str, str]:
        pref = self.device_pref.lower()
        if pref == "cpu":
            return "cpu", "int8"
        if pref == "cuda":
            if self.hw.cuda_available:
                return "cuda", "float16"
            self.log("CUDA requested but not available. Falling back to CPU int8.")
            return "cpu", "int8"
        return self.hw.whisper_device, self.hw.whisper_compute

    def _load_model(self, force_cpu: bool = False) -> None:
        if force_cpu:
            dev, comp = "cpu", "int8"
        else:
            dev, comp = self._resolve_device_config()

        cpu_threads = _recommended_cpu_threads() if dev == "cpu" else 0
        cache_key = (self.model_name, dev, comp, cpu_threads)

        with _MODEL_CACHE_LOCK:
            cached = _MODEL_CACHE.get(cache_key)
        if cached is not None:
            self._model = cached
            self._active_device = dev
            self._active_compute = comp
            self.log(f"Reusing cached faster-whisper '{self.model_name}' on {dev} ({comp}).")
            return

        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.log(f"Loading faster-whisper '{self.model_name}' on {dev} ({comp}, threads={cpu_threads})...")

        _apply_pyav_patch()

        try:
            from faster_whisper import WhisperModel

            bundled_path = resolve_bundled_whisper_model(self.model_name) or resolve_bundled_whisper_model(
                self.model_name, models_root=self.models_dir
            )
            if bundled_path is not None:
                self.log(f"Loading bundled offline Whisper model from '{bundled_path}'...")
                model = WhisperModel(
                    str(bundled_path),
                    device=dev,
                    compute_type=comp,
                    cpu_threads=cpu_threads,
                    local_files_only=True,
                )
            else:
                model = WhisperModel(
                    self.model_name,
                    device=dev,
                    compute_type=comp,
                    cpu_threads=cpu_threads,
                    download_root=str(self.models_dir),
                )
            with _MODEL_CACHE_LOCK:
                _MODEL_CACHE[cache_key] = model
            self._model = model
            self._active_device = dev
            self._active_compute = comp
        except Exception as exc:
            err_msg = str(exc)
            if not force_cpu and dev == "cuda":
                self.log(f"CUDA initialization failed ({err_msg}). Retrying on CPU int8...")
                self._load_model(force_cpu=True)
                return

            if "download" in err_msg.lower() or "connection" in err_msg.lower() or "http" in err_msg.lower():
                raise VVCError(
                    f"Failed to download Whisper model '{self.model_name}'. The first run requires an "
                    f"active internet connection to download models into '{self.models_dir}'.\nOriginal error: {exc}"
                ) from exc
            raise VVCError(f"Failed to load Whisper model '{self.model_name}': {exc}") from exc

    def transcribe(
        self,
        audio_input: Path | np.ndarray,
        language: str | None,
        cancel: CancelToken,
        on_progress: ProgressFn | None = None,
    ) -> Transcript:
        """Transcribe a mono 16kHz WAV file or float32 numpy array with word timestamps."""
        cancel.raise_if_cancelled()

        if self._model is None:
            self._load_model()

        return self._do_transcribe(
            audio_input=audio_input,
            language=language,
            cancel=cancel,
            on_progress=on_progress,
            can_retry_cpu=(self._active_device == "cuda"),
        )

    def _detect_language_multi_segment(self, audio_input: Path | np.ndarray) -> str | None:
        """Probe up to 3 non-silent windows across the audio to avoid 30s-intro misdetection."""
        if self._model is None or not hasattr(self._model, "detect_language"):
            return None
        if not isinstance(audio_input, np.ndarray) or audio_input.size < 16000 * 2:
            return None
        sr = 16000
        win_len = 15 * sr
        n = audio_input.shape[0]
        if n <= win_len:
            candidates = [audio_input]
        else:
            starts = [0, max(0, (n - win_len) // 2), max(0, int(n * 0.75) - win_len // 2)]
            candidates = [audio_input[s : s + win_len] for s in starts]

        scores: dict[str, float] = {}
        for chunk in candidates:
            rms = float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size > 0 else 0.0
            if rms < 1e-4:
                continue
            try:
                lang, prob, _ = self._model.detect_language(chunk)
                if lang:
                    scores[str(lang)] = scores.get(str(lang), 0.0) + float(prob or 0.0)
            except Exception:
                continue
        if not scores:
            return None
        best = max(scores.items(), key=lambda kv: kv[1])[0]
        if best == "ur" and scores.get("hi", 0.0) >= 0.15 * scores["ur"]:
            best = "hi"
        self.log(f"Multi-segment language auto-detect selected '{best}' (scores={scores}).")
        return best

    def _do_transcribe(
        self,
        audio_input: Path | np.ndarray,
        language: str | None,
        cancel: CancelToken,
        on_progress: ProgressFn | None,
        can_retry_cpu: bool,
    ) -> Transcript:
        try:
            cancel.raise_if_cancelled()
            assert self._model is not None

            asr_lang = get_asr_code(language)
            if asr_lang is None:
                asr_lang = self._detect_language_multi_segment(audio_input)

            target: str | np.ndarray = str(audio_input) if isinstance(audio_input, Path) else audio_input
            batch_size = 8 if self._active_device == "cuda" else 4
            extra_kw: dict[str, Any] = {}
            if self.initial_prompt:
                extra_kw["initial_prompt"] = self.initial_prompt

            try:
                from faster_whisper import BatchedInferencePipeline

                batched = BatchedInferencePipeline(model=self._model)
                segments_gen, info = batched.transcribe(
                    target,
                    batch_size=batch_size,
                    beam_size=1,
                    word_timestamps=True,
                    vad_filter=True,
                    vad_parameters={"min_silence_duration_ms": 500},
                    condition_on_previous_text=False,
                    language=asr_lang,
                    **extra_kw,
                )
            except Exception as batch_exc:
                self.log(f"BatchedInferencePipeline unavailable ({batch_exc}); using standard transcribe.")
                segments_gen, info = self._model.transcribe(
                    target,
                    beam_size=1,
                    word_timestamps=True,
                    vad_filter=True,
                    vad_parameters={"min_silence_duration_ms": 500},
                    condition_on_previous_text=False,
                    language=asr_lang,
                    **extra_kw,
                )

            detected_lang = asr_lang or getattr(info, "language", "") or "en"
            total_duration = float(getattr(info, "duration", 0.0) or 0.0)
            if total_duration <= 0.0 and isinstance(audio_input, np.ndarray):
                total_duration = len(audio_input) / 16000.0

            return _build_transcript_from_segments(
                segments_gen=segments_gen,
                detected_lang=detected_lang,
                total_duration=total_duration,
                cancel=cancel,
                on_progress=on_progress,
            )

        except Cancelled:
            raise
        except Exception as exc:
            cancel.raise_if_cancelled()
            if can_retry_cpu:
                self.log(f"Transcription failed on CUDA ({exc}). Rebuilding model on CPU int8 and retrying...")
                self._load_model(force_cpu=True)
                return self._do_transcribe(
                    audio_input=audio_input,
                    language=language,
                    cancel=cancel,
                    on_progress=on_progress,
                    can_retry_cpu=False,
                )
            raise VVCError(f"Transcription failed: {exc}") from exc


class MlxWhisperTranscriber:
    """Apple Silicon Metal GPU/ANE transcriber using mlx-whisper with faster-whisper fallback."""

    name = "mlx-whisper"

    def __init__(
        self,
        model_name: str,
        fallback: FasterWhisperTranscriber,
        log: LogFn,
        initial_prompt: str | None = None,
    ) -> None:
        self.model_name = model_name
        self.fallback = fallback
        self.log = log
        self.initial_prompt = initial_prompt

    @staticmethod
    def _mlx_repo(model_name: str) -> str:
        mapping = {
            "tiny": "mlx-community/whisper-tiny-mlx",
            "base": "mlx-community/whisper-base-mlx",
            "small": "mlx-community/whisper-small-mlx",
            "medium": "mlx-community/whisper-medium-mlx",
            "large-v3": "mlx-community/whisper-large-v3-mlx",
        }
        return mapping.get(model_name, model_name)

    def transcribe(
        self,
        audio_input: Path | np.ndarray,
        language: str | None,
        cancel: CancelToken,
        on_progress: ProgressFn | None = None,
    ) -> Transcript:
        cancel.raise_if_cancelled()
        try:
            import mlx_whisper

            target: str | np.ndarray = str(audio_input) if isinstance(audio_input, Path) else audio_input
            repo = self._mlx_repo(self.model_name)
            self.log(f"Transcribing with mlx-whisper ({repo}) on Apple Silicon...")
            if on_progress is not None:
                on_progress(0.1, "Transcribing on Apple Silicon GPU...")

            asr_lang = get_asr_code(language)
            mlx_kw: dict[str, Any] = {}
            if self.initial_prompt:
                mlx_kw["initial_prompt"] = self.initial_prompt
            res = mlx_whisper.transcribe(
                target,
                path_or_hf_repo=repo,
                word_timestamps=True,
                condition_on_previous_text=False,
                language=asr_lang,
                **mlx_kw,
            )
            cancel.raise_if_cancelled()

            raw_segs = res.get("segments", []) if isinstance(res, dict) else []
            detected_lang = asr_lang or (res.get("language", "en") if isinstance(res, dict) else "en") or "en"
            if asr_lang is None and detected_lang == "ur":
                joined_ur = " ".join(str(s.get("text", "")) for s in raw_segs)
                if not _looks_distinctively_urdu(joined_ur):
                    self.log("Auto-detect returned 'ur' without Urdu-specific markers; confirming with 'hi'.")
                    hi_repo = self._mlx_repo("small" if self.model_name in ("tiny", "base") else self.model_name)
                    res_hi = mlx_whisper.transcribe(
                        target,
                        path_or_hf_repo=hi_repo,
                        word_timestamps=True,
                        condition_on_previous_text=False,
                        language="hi",
                        **mlx_kw,
                    )
                    cancel.raise_if_cancelled()
                    raw_segs = res_hi.get("segments", []) if isinstance(res_hi, dict) else raw_segs
                    detected_lang = "hi"
            total_dur = len(audio_input) / 16000.0 if isinstance(audio_input, np.ndarray) else 0.0
            if total_dur <= 0.0 and raw_segs:
                total_dur = float(raw_segs[-1].get("end", 0.0))

            return _build_transcript_from_segments(
                segments_gen=raw_segs,
                detected_lang=detected_lang,
                total_duration=total_dur,
                cancel=cancel,
                on_progress=on_progress,
            )
        except Cancelled:
            raise
        except Exception as exc:
            self.log(f"mlx-whisper unavailable or failed ({exc}); falling back to faster-whisper.")
            return self.fallback.transcribe(audio_input, language, cancel, on_progress)


def is_apple_silicon(platform_name: str | None = None, machine: str | None = None) -> bool:
    """Return True when running on macOS Apple Silicon (darwin + arm64)."""
    plat = (platform_name if platform_name is not None else sys.platform).lower()
    arch = (machine if machine is not None else platform.machine()).lower()
    return plat == "darwin" and arch in ("arm64", "aarch64")


def _initial_prompt_for_settings(settings: AnalysisSettings) -> str | None:
    lang = get_asr_code(settings.language)
    if lang == "zh":
        if settings.chinese_script == "traditional" or (settings.language or "").lower() == "zh-tw":
            return "以下是繁體中文的內容。"
        return "以下是简体中文的内容。"
    return None


def create_transcriber(
    settings: AnalysisSettings,
    hw: HardwareInfo,
    models_dir: Path,
    log: LogFn,
    platform_name: str | None = None,
    machine: str | None = None,
) -> Transcriber:
    """Factory creating the fastest available transcriber for the current OS/hardware."""
    effective_model = recommended_model_for_language(
        settings.language,
        settings.whisper_model,
        auto_upgrade=settings.auto_model_for_language,
    )
    if effective_model != settings.whisper_model:
        log(f"Stepping up Whisper model '{settings.whisper_model}' -> '{effective_model}' for language '{settings.language}'.")
    prompt = _initial_prompt_for_settings(settings)

    fw = FasterWhisperTranscriber(
        model_name=effective_model,
        hw=hw,
        device_pref=settings.device,
        models_dir=models_dir,
        log=log,
        initial_prompt=prompt,
    )
    if is_apple_silicon(platform_name, machine) and settings.device.lower() != "cpu":
        try:
            import importlib.util

            if importlib.util.find_spec("mlx_whisper") is not None:
                return MlxWhisperTranscriber(
                    model_name=effective_model,
                    fallback=fw,
                    log=log,
                    initial_prompt=prompt,
                )
        except Exception:
            pass
    return fw
