"""Post-ASR script validation guard and unified language post-processing."""
from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable
from typing import Any

from vvc.analysis.hinglish import contains_devanagari, transliterate_transcript_to_hinglish
from vvc.languages import (
    LanguageSpec,
    resolve_caption_language,
    validate_script,
)
from vvc.models import Segment, Transcript, Word

logger = logging.getLogger("vvc.analysis.script_guard")


def _transcript_text(tr: Transcript) -> str:
    return " ".join(seg.text for seg in tr.segments if seg.text).strip()


def apply_language_postprocessing_and_guard(
    transcript: Transcript,
    target_spec: LanguageSpec | None,
    *,
    retranscribe_fn: Callable[[str], Transcript] | None = None,
    emit: Any | None = None,
) -> tuple[Transcript, str | None]:
    """Enforce expected output script and apply language post-processing (e.g. Hinglish).

    Returns `(processed_transcript, notice_message)`.
    - If `target_spec` is None (Auto-detect), resolves from `transcript.language`.
    - Validates script before/after post-processing. If ASR returned the wrong script
      (e.g. Urdu/Arabic when Hindi was selected), logs a warning, emits a non-blocking
      notice, and re-runs ASR once with the forced `asr_code` when `retranscribe_fn`
      is provided.
    """
    if transcript.is_empty:
        if target_spec is not None:
            return dataclasses.replace(transcript, language=target_spec.code), None
        return transcript, None

    effective_spec = target_spec
    if effective_spec is None:
        effective_spec = resolve_caption_language(transcript.language)
        if effective_spec is None:
            return transcript, None

    notice: str | None = None
    cur_tr = transcript
    raw_text = _transcript_text(cur_tr)

    # Check if raw ASR output is in a conflicting script before post-processing
    if effective_spec.asr_code == "hi":
        # For Hindi (both hi-latn and hi-deva), raw ASR output should be Devanagari (or Latin for hi-latn).
        # Arabic/Urdu script is NEVER acceptable.
        has_arabic = any(0x0600 <= ord(c) <= 0x06FF or 0xFB50 <= ord(c) <= 0xFEFF for c in raw_text)
        if has_arabic:
            msg = (
                f"ASR returned Arabic/Urdu script while '{effective_spec.name}' was selected; "
                "re-running with forced Hindi ASR."
            )
            logger.warning(msg)
            notice = f"Detected script mismatch for {effective_spec.name}; corrected automatically."
            if emit is not None:
                emit.log(msg, level="warning")
                emit.item("script_guard_notice", {"language": effective_spec.code, "message": notice})
            if retranscribe_fn is not None:
                try:
                    retry_tr = retranscribe_fn(effective_spec.asr_code)
                    if not retry_tr.is_empty:
                        cur_tr = retry_tr
                        raw_text = _transcript_text(cur_tr)
                except Exception as exc:
                    logger.warning("Forced re-transcription failed: %s", exc)
    else:
        ok_pre, _, reason_pre = validate_script(raw_text, effective_spec.code, min_ratio=0.55)
        if not ok_pre and reason_pre != "no_letters" and effective_spec.asr_code is not None:
            msg = f"ASR script mismatch for '{effective_spec.name}' ({reason_pre}); re-running with forced '{effective_spec.asr_code}'."
            logger.warning(msg)
            notice = f"Detected script mismatch for {effective_spec.name}; re-ran with forced language."
            if emit is not None:
                emit.log(msg, level="warning")
                emit.item("script_guard_notice", {"language": effective_spec.code, "message": notice})
            if retranscribe_fn is not None:
                try:
                    retry_tr = retranscribe_fn(effective_spec.asr_code)
                    if not retry_tr.is_empty:
                        cur_tr = retry_tr
                except Exception as exc:
                    logger.warning("Forced re-transcription failed: %s", exc)

    # Apply post-processing (e.g., Devanagari -> Roman Hinglish)
    if effective_spec.post_process == "hinglish":
        cur_tr = transliterate_transcript_to_hinglish(cur_tr)

    # Final script check
    final_text = _transcript_text(cur_tr)
    ok_final, _, reason_final = validate_script(final_text, effective_spec.code, min_ratio=0.55)
    if not ok_final and reason_final != "no_letters":
        warn_msg = f"Script validation warning for '{effective_spec.code}': {reason_final}"
        logger.warning(warn_msg)
        if emit is not None:
            emit.log(warn_msg, level="warning")
        if notice is None:
            notice = f"Some characters in {effective_spec.name} captions did not match the expected script."
            if emit is not None:
                emit.item("script_guard_notice", {"language": effective_spec.code, "message": notice})
        # If hi-latn still had any Devanagari, ensure it is stripped/transliterated
        if effective_spec.post_process == "hinglish" and contains_devanagari(final_text):
            cur_tr = transliterate_transcript_to_hinglish(cur_tr)

    # Lock transcript.language to the canonical UI language id (e.g., 'hi-latn', 'hi-deva', 'ur', 'ar', etc.)
    new_segs: list[Segment] = [
        dataclasses.replace(seg, words=[Word(text=w.text, start=w.start, end=w.end, prob=w.prob) for w in seg.words])
        for seg in cur_tr.segments
    ]
    final_tr = dataclasses.replace(cur_tr, language=effective_spec.code, segments=new_segs)
    return final_tr, notice
