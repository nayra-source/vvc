from __future__ import annotations

import concurrent.futures
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from vvc.analysis.audio import analyze_audio, load_wav_mono, temp_wav
from vvc.analysis.candidates import generate_candidates
from vvc.analysis.script_guard import apply_language_postprocessing_and_guard
from vvc.analysis.scoring import score_candidates, select_qualified_clips
from vvc.analysis.text import OllamaClient, build_translations_with_status
from vvc.analysis.transcribe import Transcriber, create_transcriber
from vvc.analysis.translate import NllbTranslator, normalize_iso_lang
from vvc.analysis.visual import analyze_visual
from vvc.config import (
    DEFAULT_TRANSLATION_MODEL,
    MIN_CLIP_SCORE_THRESHOLD,
    PIPELINE_VERSION,
    VIDEO_EXTS,
)
from vvc.core.cache import AnalysisCache
from vvc.core.events import CancelToken, Emitter
from vvc.hardware import HardwareInfo
from vvc.languages import get_asr_code, resolve_caption_language
from vvc.media.export import export_clips
from vvc.media.probe import probe
from vvc.models import (
    AnalysisResult,
    AnalysisSettings,
    AudioFeatures,
    ExportResult,
    ExportSettings,
    ScoredClip,
    Transcript,
    VisualFeatures,
    VVCError,
)
from vvc.platform_utils import AppDirs, assets_dir


def _fmt_ts(sec: float) -> str:
    s = max(0, int(round(sec)))
    m, rem = divmod(s, 60)
    return f"{m:02d}:{rem:02d}"


def _parse_time_hint(msg: str) -> str | None:
    m = re.search(r"(\d+(?:\.\d+)?)s\s*/\s*\d+(?:\.\d+)?s", msg)
    if m:
        return _fmt_ts(float(m.group(1)))
    m_range = re.search(r"\((\d+(?:\.\d+)?)s-(\d+(?:\.\d+)?)s\)", msg)
    if m_range:
        return f"{_fmt_ts(float(m_range.group(1)))} - {_fmt_ts(float(m_range.group(2)))}"
    return None


class AnalysisPipeline:
    """End-to-end analysis and ranking pipeline orchestrating audio, visual, and text models."""

    def __init__(
        self,
        hw: HardwareInfo,
        settings: AnalysisSettings,
        dirs: AppDirs,
        cache: AnalysisCache | None,
        emit: Emitter,
        cancel: CancelToken,
        transcriber: Transcriber | None = None,
    ) -> None:
        self.hw = hw
        self.settings = settings
        self.dirs = dirs
        self.cache = cache
        self.emit = emit
        self.cancel = cancel
        self._transcriber = transcriber

    def analyze(self, video_path: Path, force: bool = False) -> AnalysisResult:
        """Run complete audio, transcript, and visual analysis on a video file with caching."""
        self.cancel.raise_if_cancelled()
        resolved_video = video_path.resolve()

        # 1. Validate file existence and format
        if not resolved_video.is_file():
            raise VVCError(f"Video file not found:\n{resolved_video}")
        if resolved_video.suffix.lower() not in VIDEO_EXTS:
            raise VVCError(f"Unsupported video format: '{resolved_video.suffix}'")

        # 1b. Probe container metadata
        self.emit.progress("probe", 0.01, f"Probing {resolved_video.name}...")
        info = probe(self.hw.ffprobe_path, resolved_video)
        if info.duration < 3.0:
            raise VVCError(
                f"Video duration ({info.duration:.1f}s) is too short (minimum 3.0s)."
            )
        self.emit.progress(
            "probe",
            0.02,
            f"Probed: {info.width}x{info.height}, {info.duration:.1f}s",
            telemetry={"subStage": "probe_done", "realPercent": 2, "durationSec": round(info.duration, 1)},
        )

        # 2. Check cache unless forced
        if not force and self.cache is not None:
            cached = self.cache.load(resolved_video, self.settings.whisper_model, self.settings.language)
            if cached is not None:
                self.emit.log("Loaded cached analysis")
                self.emit.progress(
                    "cache",
                    0.90,
                    "Loaded cached analysis",
                    telemetry={"subStage": "audio_extracted", "realPercent": 90, "durationSec": round(info.duration, 1)},
                )
                return cached
            if self.cache.has_stale_version(resolved_video):
                self.emit.log("Previous cache invalidated due to app update; re-analyzing.")
                self.emit.progress("probe", 0.02, "Re-analyzing (app updated)...")

        # 3. Audio extraction
        self.cancel.raise_if_cancelled()
        self.emit.progress(
            "audio_extract",
            0.03,
            "Extracting audio...",
            telemetry={"subStage": "audio_extracting", "realPercent": 3, "durationSec": round(info.duration, 1)},
        )

        # Check local Ollama availability and notify UI
        ollama_probe = OllamaClient(
            url=self.settings.ollama_url,
            model=self.settings.ollama_model,
            log=self.emit.log_fn(),
        )
        ollama_ok = bool(ollama_probe.available())
        self.emit.item(
            "ollama_status",
            {
                "connected": ollama_ok,
                "model": ollama_probe.model if ollama_ok else None,
            },
        )

        t_start = time.time()
        progress_lock = threading.Lock()
        last_reported_frac = [0.05]

        def _update_combined_progress(
            stage: str,
            frac: float,
            msg: str,
            telemetry: dict[str, Any] | None = None,
        ) -> None:
            with progress_lock:
                overall = max(last_reported_frac[0], frac)
                last_reported_frac[0] = overall
                eta_s: float | None = None
                elapsed = time.time() - t_start
                if overall > 0.05 and overall < 1.0:
                    eta_s = (elapsed / overall) * (1.0 - overall)
                payload = dict(telemetry) if telemetry else {}
                payload["realPercent"] = round(overall * 100, 1)
                self.emit.progress(stage, overall, msg, eta_s=eta_s, telemetry=payload)

        with temp_wav(self.hw.ffmpeg_path, resolved_video, self.cancel) as wav_path:
            self.emit.progress(
                "audio_extract",
                0.05,
                "Audio extraction complete",
                telemetry={
                    "subStage": "audio_extracted",
                    "realPercent": 5,
                    "durationSec": round(info.duration, 1),
                    "sampleRateHz": 16000,
                },
            )
            self.cancel.raise_if_cancelled()

            # 4. Pre-decode WAV once and share float32 mono array between transcription and audio analysis
            audio_samples: np.ndarray | None = None
            audio_sr = 16000
            if wav_path is not None and info.has_audio:
                audio_samples, audio_sr = load_wav_mono(wav_path)

            # 5. Concurrently run visual analysis (thread-capped) and transcription
            visual_features: VisualFeatures | None = None
            transcript: Transcript | None = None

            def _run_visual() -> VisualFeatures:
                import cv2

                prev_threads = cv2.getNumThreads()
                cv2.setNumThreads(2)
                try:
                    def _on_visual(frac: float, msg: str = "") -> None:
                        # maps visual 0..1 to overall 0.05..0.85
                        overall = 0.05 + max(0.0, min(1.0, frac)) * (0.85 - 0.05)
                        telem: dict[str, Any] = {
                            "subStage": "visual_scanning",
                            "durationSec": round(info.duration, 1),
                        }
                        ts_hint = _parse_time_hint(msg)
                        if ts_hint:
                            telem["timestampHint"] = ts_hint
                        _update_combined_progress("visual", overall, f"Visual: {msg}" if msg else "Visual analysis", telem)

                    return analyze_visual(
                        video=resolved_video,
                        info=info,
                        models_dir=self.dirs.models,
                        assets=assets_dir(),
                        cancel=self.cancel,
                        on_progress=_on_visual,
                        log=self.emit.log_fn(),
                    )
                finally:
                    cv2.setNumThreads(prev_threads)

            def _run_transcription() -> Transcript:
                if wav_path is None or not info.has_audio:
                    return Transcript(language="", segments=[])

                if self._transcriber is None:
                    self._transcriber = create_transcriber(
                        settings=self.settings,
                        hw=self.hw,
                        models_dir=self.dirs.models,
                        log=self.emit.log_fn(),
                    )

                def _on_transcribe(frac: float, msg: str = "") -> None:
                    # maps transcribe 0..1 to overall 0.05..0.80
                    overall = 0.05 + max(0.0, min(1.0, frac)) * (0.80 - 0.05)
                    telem: dict[str, Any] = {
                        "subStage": "transcription_chunk",
                        "durationSec": round(info.duration, 1),
                    }
                    ts_hint = _parse_time_hint(msg)
                    if ts_hint:
                        telem["timestampHint"] = ts_hint
                    m_seg = re.search(r"\((\d+)\s+segments\)", msg)
                    if m_seg:
                        telem["segmentCount"] = int(m_seg.group(1))
                    _update_combined_progress("transcribe", overall, f"Transcribing: {msg}" if msg else "Transcribing", telem)

                audio_in: Path | np.ndarray = audio_samples if audio_samples is not None else wav_path
                asr_language = get_asr_code(self.settings.language)
                return self._transcriber.transcribe(
                    audio_in,
                    language=asr_language,
                    cancel=self.cancel,
                    on_progress=_on_transcribe,
                )

            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
                future_visual = executor.submit(_run_visual)
                future_transcribe = executor.submit(_run_transcription)

                # Wait for both and propagate exceptions
                visual_features = future_visual.result()
                transcript = future_transcribe.result()

            # 6. Audio Features (reusing pre-decoded audio_samples)
            self.cancel.raise_if_cancelled()
            _update_combined_progress("audio_features", 0.85, "Analyzing audio dynamics...")

            if audio_samples is not None and info.has_audio:
                audio_features = analyze_audio(audio_samples, audio_sr, hop_s=0.1, cancel=self.cancel)
            else:
                audio_features = AudioFeatures(
                    hop_s=0.1,
                    duration=info.duration,
                    rms_db=np.zeros(0, dtype=np.float32),
                    silent=np.zeros(0, dtype=bool),
                    spikes=np.zeros(0, dtype=bool),
                    onset=np.zeros(0, dtype=np.float32),
                )

            peak_count = int(np.sum(audio_features.spikes)) if audio_features.spikes.size > 0 else 0
            peak_ts: str | None = None
            if peak_count > 0:
                spike_idxs = np.flatnonzero(audio_features.spikes)
                if audio_features.rms_db.size >= audio_features.spikes.size:
                    best_idx = int(spike_idxs[int(np.argmax(audio_features.rms_db[spike_idxs]))])
                else:
                    best_idx = int(spike_idxs[0])
                peak_ts = _fmt_ts(best_idx * audio_features.hop_s)
            audio_telem: dict[str, Any] = {
                "subStage": "audio_peaks_detected",
                "durationSec": round(info.duration, 1),
                "peakCount": peak_count,
            }
            if peak_ts:
                audio_telem["timestampHint"] = peak_ts
            _update_combined_progress("audio_features", 0.90, "Audio analysis complete", audio_telem)

        # 6. Post-ASR script guard, unified post-processing (e.g. Hinglish), and explicit translation
        translations: dict[str, Transcript] = {}
        if not transcript.is_empty:
            self.cancel.raise_if_cancelled()
            target_spec = resolve_caption_language(self.settings)
            detected_asr = get_asr_code(transcript.language)
            target_asr = target_spec.asr_code if target_spec is not None else None
            translations = {"auto": transcript}
            if detected_asr is not None:
                translations[detected_asr] = transcript

            if target_asr is not None and target_asr != detected_asr:
                self.emit.progress("captions_prep", 0.90, f"Translating captions ({target_asr})...")
                ollama_tr: OllamaClient | None = None
                cand_llm = OllamaClient(
                    url=self.settings.ollama_url,
                    model=self.settings.ollama_model,
                    log=self.emit.log_fn(),
                )
                if cand_llm.available():
                    ollama_tr = cand_llm
                nllb_tr = NllbTranslator(
                    model_dir=self.dirs.models / DEFAULT_TRANSLATION_MODEL,
                    device="cpu",
                    compute_type="int8",
                )

                def _on_tr_prog(frac: float, msg: str = "") -> None:
                    self.emit.progress("captions_prep", 0.90 + max(0.0, min(1.0, frac)) * 0.04, msg)

                outcome = build_translations_with_status(
                    transcript=transcript,
                    target_languages=(target_asr,),
                    llm=ollama_tr,
                    nllb=nllb_tr,
                    cancel=self.cancel,
                    on_progress=_on_tr_prog,
                    log=self.emit.log_fn(),
                )
                translations.update(outcome.translations)
                translated_tr = outcome.translations.get(target_asr)
                if translated_tr is not None and not translated_tr.is_empty:
                    transcript = translated_tr
                    if self.cache is not None:
                        try:
                            self.cache.save_translation(
                                resolved_video,
                                self.settings.whisper_model,
                                target_asr,
                                outcome.engine_used,
                                translated_tr,
                            )
                        except Exception:
                            pass
                self.emit.item(
                    "translation_status",
                    {
                        "engine": outcome.engine_used,
                        "target_lang": target_asr,
                        "reason": outcome.unavailable_reason,
                    },
                )

            def _retranscribe_forced(forced_asr: str) -> Transcript:
                import dataclasses as _dc
                assert self._transcriber is not None
                retry_settings = _dc.replace(self.settings, language=forced_asr)
                retry_tr = create_transcriber(
                    settings=retry_settings,
                    hw=self.hw,
                    models_dir=self.dirs.models,
                    log=self.emit.log_fn(),
                )
                with temp_wav(self.hw.ffmpeg_path, resolved_video, cancel=self.cancel) as retry_wav:
                    retry_samples, _ = load_wav_mono(retry_wav) if retry_wav is not None else (None, 16000)
                    retry_in: Path | np.ndarray = retry_samples if retry_samples is not None else retry_wav
                    return retry_tr.transcribe(retry_in, language=forced_asr, cancel=self.cancel)

            transcript, _guard_notice = apply_language_postprocessing_and_guard(
                transcript,
                target_spec,
                retranscribe_fn=_retranscribe_forced if self._transcriber is not None else None,
                emit=self.emit,
            )
            if target_spec is not None:
                translations[target_spec.code] = transcript
            else:
                translations["auto"] = transcript

        # 7. Assemble AnalysisResult and save to cache
        result = AnalysisResult(
            video=info,
            transcript=transcript,
            audio=audio_features,
            visual=visual_features,
            whisper_model=self.settings.whisper_model,
            language_hint=self.settings.language,
            pipeline_version=PIPELINE_VERSION,
            created_at=time.time(),
            translations=translations,
        )

        if self.cache is not None:
            try:
                self.cache.save(result, self.settings.language)
            except Exception as exc:
                self.emit.log(f"Warning: Failed to cache analysis result: {exc}", level="warning")

        return result

    def rank(self, result: AnalysisResult) -> list[ScoredClip]:
        """Rank and score clip candidates from an existing AnalysisResult."""
        self.cancel.raise_if_cancelled()
        self.emit.progress("rank", 0.90, "Generating candidate boundaries...")

        # 1. Auto-detect local Ollama LLM (optional, silent fallback)
        llm: OllamaClient | None = None
        ollama_client = OllamaClient(
            url=self.settings.ollama_url,
            model=self.settings.ollama_model,
            log=self.emit.log_fn(),
        )
        if ollama_client.available():
            llm = ollama_client
            self.emit.log(f"Ollama detected; using LLM scoring path ({llm.model}).")
        else:
            self.emit.log("Ollama not available; using non-LLM heuristic scoring path.")

        # 2. Candidate generation using user-configured [min_duration, max_duration]
        #    (scaled down only if the source video itself is shorter than min_duration)
        req_min = max(5.0, float(self.settings.min_duration))
        req_max = max(req_min + 1.0, float(self.settings.max_duration))
        if result.video.duration < req_min:
            eff_min = min(req_min, max(3.0, result.video.duration * 0.4))
        else:
            eff_min = req_min
        eff_max = min(req_max, max(eff_min + 1.0, result.video.duration))
        candidates = generate_candidates(
            transcript=result.transcript,
            audio=result.audio,
            visual=result.visual,
            duration=result.video.duration,
            min_len=eff_min,
            max_len=eff_max,
        )
        self.emit.progress(
            "rank",
            0.90,
            f"Evaluating {len(candidates)} candidate windows...",
            telemetry={
                "subStage": "candidates_generated",
                "realPercent": 90,
                "candidateCount": len(candidates),
                "durationSec": round(result.video.duration, 1),
            },
        )

        # 3. Score candidates
        self.cancel.raise_if_cancelled()

        def _on_rank_progress(local_frac: float, msg: str = "") -> None:
            overall = 0.90 + max(0.0, min(1.0, local_frac)) * 0.08
            telem: dict[str, Any] = {
                "subStage": "hook_scoring",
                "realPercent": round(overall * 100, 1),
                "candidateCount": len(candidates),
                "durationSec": round(result.video.duration, 1),
            }
            m_idx = re.search(r"(\d+)\s*/\s*(\d+)", msg)
            if m_idx:
                telem["clipIndex"] = int(m_idx.group(1))
                telem["totalClips"] = int(m_idx.group(2))
            ts_hint = _parse_time_hint(msg)
            if ts_hint:
                telem["timestampHint"] = ts_hint
            self.emit.progress("rank", overall, msg, telemetry=telem)

        scored = score_candidates(
            candidates=candidates,
            analysis=result,
            settings=self.settings,
            llm=llm,
            cancel=self.cancel,
            on_progress=_on_rank_progress,
            log=self.emit.log_fn(),
        )

        # 4. Return every non-overlapping clip scoring >= MIN_CLIP_SCORE_THRESHOLD (40..100)
        top_clips = select_qualified_clips(
            clips=scored,
            min_score=MIN_CLIP_SCORE_THRESHOLD,
        )

        if not top_clips:
            if result.video.duration < self.settings.min_duration:
                reason = f"video duration ({result.video.duration:.1f}s) is shorter than min window ({self.settings.min_duration:.1f}s)"
            elif not candidates:
                reason = "no valid clip boundaries found within min/max duration"
            elif result.transcript.is_empty:
                reason = "no speech found in video"
            elif scored and all(c.final_score < self.settings.min_score for c in scored):
                reason = f"all candidate clips scored below minimum threshold ({self.settings.min_score})"
            else:
                reason = "no clips met the selection criteria"
            self.emit.log(f"Zero clips selected: {reason}.", level="info")
            self.emit.progress(
                "rank",
                1.0,
                "Completed with 0 clips found",
                telemetry={"subStage": "ranking_done", "realPercent": 100, "candidateCount": len(candidates), "keptCount": 0},
            )
            return []

        self.emit.progress(
            "rank",
            1.0,
            f"Found {len(top_clips)} viral clip candidate(s)",
            telemetry={
                "subStage": "candidate_filtered",
                "realPercent": 100,
                "candidateCount": len(candidates),
                "keptCount": len(top_clips),
            },
        )
        return top_clips

    def run(self, video_path: Path, force: bool = False) -> tuple[AnalysisResult, list[ScoredClip]]:
        """Run full analysis followed by candidate ranking."""
        result = self.analyze(video_path, force=force)
        clips = self.rank(result)
        if self.cache is not None:
            try:
                self.cache.save_clips(result.video.path, result.whisper_model, result.language_hint, clips)
            except Exception as exc:
                self.emit.log(f"Warning: Failed to cache clips: {exc}", level="warning")
        return result, clips


def run_export_job(
    analysis: AnalysisResult,
    clips: list[ScoredClip],
    settings: ExportSettings,
    hw: HardwareInfo,
    emit: Emitter,
    cancel: CancelToken,
) -> list[ExportResult]:
    """Export approved clips using media export engine."""
    approved_clips = [c for c in clips if c.approved]
    if not approved_clips:
        emit.log("No approved clips to export.")
        return []

    return export_clips(
        video=analysis.video,
        clips=approved_clips,
        settings=settings,
        transcript=analysis.transcript,
        visual=analysis.visual,
        hw=hw,
        emit=emit,
        cancel=cancel,
    )


def make_analysis_task(
    video_path: Path,
    settings: AnalysisSettings,
    hw: HardwareInfo,
    dirs: AppDirs,
    cache: AnalysisCache | None,
    force: bool = False,
) -> Callable[[CancelToken, Emitter], tuple[AnalysisResult, list[ScoredClip]]]:
    """Factory creating an executable task for background analysis and ranking."""
    def task(cancel: CancelToken, emit: Emitter) -> tuple[AnalysisResult, list[ScoredClip]]:
        pipeline = AnalysisPipeline(
            hw=hw,
            settings=settings,
            dirs=dirs,
            cache=cache,
            emit=emit,
            cancel=cancel,
        )
        return pipeline.run(video_path, force=force)

    return task


def make_rank_task(
    result: AnalysisResult,
    settings: AnalysisSettings,
    hw: HardwareInfo,
    dirs: AppDirs,
) -> Callable[[CancelToken, Emitter], list[ScoredClip]]:
    """Factory creating an executable task for re-ranking an existing AnalysisResult."""
    def task(cancel: CancelToken, emit: Emitter) -> list[ScoredClip]:
        pipeline = AnalysisPipeline(
            hw=hw,
            settings=settings,
            dirs=dirs,
            cache=None,
            emit=emit,
            cancel=cancel,
        )
        return pipeline.rank(result)

    return task


def make_export_task(
    analysis: AnalysisResult,
    clips: list[ScoredClip],
    settings: ExportSettings,
    hw: HardwareInfo,
) -> Callable[[CancelToken, Emitter], list[ExportResult]]:
    """Factory creating an executable task for batch exporting approved clips."""
    def task(cancel: CancelToken, emit: Emitter) -> list[ExportResult]:
        return run_export_job(
            analysis=analysis,
            clips=clips,
            settings=settings,
            hw=hw,
            emit=emit,
            cancel=cancel,
        )

    return task
