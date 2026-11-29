from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Protocol

from vvc.core.events import CancelToken, LogFn, ProgressFn
from vvc.hardware import HardwareInfo
from vvc.models import AnalysisSettings, Cancelled, Segment, Transcript, VVCError, Word

logger = logging.getLogger("vvc.analysis.transcribe")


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
    """Protocol for audio transcription engines.

    To add an alternative backend (such as mlx-whisper on Apple Silicon):
      1. Implement this Protocol (defining name and transcribe).
      2. Register or instantiate it inside create_transcriber() based on platform/settings.
    """

    name: str = ""

    def transcribe(
        self,
        wav_path: Path,
        language: str | None,
        cancel: CancelToken,
        on_progress: ProgressFn | None = None,
    ) -> Transcript: ...


class FasterWhisperTranscriber:
    """Transcription engine backed by faster-whisper (CTranslate2)."""

    name = "faster-whisper"

    def __init__(
        self,
        model_name: str,
        hw: HardwareInfo,
        device_pref: str,
        models_dir: Path,
        log: LogFn,
    ) -> None:
        self.model_name = model_name
        self.hw = hw
        self.device_pref = device_pref
        self.models_dir = models_dir
        self.log = log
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
        # "auto"
        return self.hw.whisper_device, self.hw.whisper_compute

    def _load_model(self, force_cpu: bool = False) -> None:
        if force_cpu:
            dev, comp = "cpu", "int8"
        else:
            dev, comp = self._resolve_device_config()

        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.log(f"Loading faster-whisper '{self.model_name}' on {dev} ({comp})...")

        _apply_pyav_patch()

        try:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self.model_name,
                device=dev,
                compute_type=comp,
                download_root=str(self.models_dir),
            )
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
        wav_path: Path,
        language: str | None,
        cancel: CancelToken,
        on_progress: ProgressFn | None = None,
    ) -> Transcript:
        """Transcribe a mono WAV file into a Transcript with word-level timestamps."""
        cancel.raise_if_cancelled()

        if self._model is None:
            self._load_model()

        return self._do_transcribe(
            wav_path=wav_path,
            language=language,
            cancel=cancel,
            on_progress=on_progress,
            can_retry_cpu=(self._active_device == "cuda"),
        )

    def _do_transcribe(
        self,
        wav_path: Path,
        language: str | None,
        cancel: CancelToken,
        on_progress: ProgressFn | None,
        can_retry_cpu: bool,
    ) -> Transcript:
        try:
            cancel.raise_if_cancelled()
            assert self._model is not None

            # beam_size=1, word_timestamps=True, vad_filter=True
            segments_gen, info = self._model.transcribe(
                str(wav_path),
                beam_size=1,
                word_timestamps=True,
                vad_filter=True,
                language=language,
            )

            detected_lang = language or getattr(info, "language", "") or "en"
            total_duration = float(getattr(info, "duration", 0.0) or 0.0)

            segments: list[Segment] = []
            for seg in segments_gen:
                cancel.raise_if_cancelled()

                seg_words: list[Word] = []
                if hasattr(seg, "words") and seg.words:
                    for w in seg.words:
                        w_start = float(w.start)
                        w_end = float(w.end)
                        if total_duration > 0:
                            w_end = min(w_end, total_duration)
                            w_start = min(w_start, w_end)
                        if w_end > w_start:
                            prob = float(getattr(w, "probability", 1.0))
                            seg_words.append(Word(text=w.word.strip(), start=w_start, end=w_end, prob=prob))

                seg_start = float(seg.start)
                seg_end = float(seg.end)
                if total_duration > 0:
                    seg_end = min(seg_end, total_duration)
                    seg_start = min(seg_start, seg_end)

                segments.append(
                    Segment(
                        text=seg.text.strip(),
                        start=seg_start,
                        end=seg_end,
                        words=seg_words,
                    )
                )

                if on_progress is not None and total_duration > 0:
                    fraction = min(1.0, max(0.0, seg_end / total_duration))
                    on_progress(fraction, f"{seg_end:.1f}s / {total_duration:.1f}s")

            if on_progress is not None:
                on_progress(1.0, "Transcription complete")

            return Transcript(language=detected_lang, segments=segments)

        except Cancelled:
            raise
        except Exception as exc:
            cancel.raise_if_cancelled()
            if can_retry_cpu:
                self.log(f"Transcription failed on CUDA ({exc}). Rebuilding model on CPU int8 and retrying...")
                self._load_model(force_cpu=True)
                return self._do_transcribe(
                    wav_path=wav_path,
                    language=language,
                    cancel=cancel,
                    on_progress=on_progress,
                    can_retry_cpu=False,
                )
            raise VVCError(f"Transcription failed: {exc}") from exc


def create_transcriber(
    settings: AnalysisSettings,
    hw: HardwareInfo,
    models_dir: Path,
    log: LogFn,
) -> Transcriber:
    """Factory creating the default faster-whisper transcriber."""
    return FasterWhisperTranscriber(
        model_name=settings.whisper_model,
        hw=hw,
        device_pref=settings.device,
        models_dir=models_dir,
        log=log,
    )
