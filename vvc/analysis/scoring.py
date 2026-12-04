from __future__ import annotations

import logging
from dataclasses import replace

from vvc.analysis.audio import window_audio_score
from vvc.analysis.text import OllamaClient, TextScore, TextScorer, llm_blend
from vvc.analysis.visual import window_visual_score
from vvc.config import (
    BOUNDARY_BONUS,
    MIN_CLIP_SCORE_THRESHOLD,
    WEIGHT_AUDIO,
    WEIGHT_TEXT,
    WEIGHT_VISUAL,
)
from vvc.core.events import CancelToken, LogFn, ProgressFn
from vvc.models import AnalysisResult, AnalysisSettings, Candidate, ScoredClip

logger = logging.getLogger("vvc.analysis.scoring")


def overlap_ratio(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    """Calculate intersection over shorter segment length."""
    intersection = max(0.0, min(a_end, b_end) - max(a_start, b_start))
    shorter = min(a_end - a_start, b_end - b_start)
    return (intersection / shorter) if shorter > 0.0 else 0.0


def score_candidates(
    candidates: list[Candidate],
    analysis: AnalysisResult,
    settings: AnalysisSettings,
    llm: OllamaClient | None,
    cancel: CancelToken,
    on_progress: ProgressFn | None = None,
    log: LogFn | None = None,
) -> list[ScoredClip]:
    """Score all candidates using text, audio, and visual metrics, optionally re-scoring top hooks with an LLM."""
    if not candidates:
        return []

    text_scorer = TextScorer(analysis.transcript)
    preliminary: list[tuple[Candidate, TextScore, float, float, int]] = []

    total_cands = len(candidates)
    for i, cand in enumerate(candidates):
        if (i % 50) == 0:
            cancel.raise_if_cancelled()

        t_res = text_scorer.score(cand.start, cand.end)
        a_score = window_audio_score(analysis.audio, cand.start, cand.end, t_res.wpm)
        v_score = window_visual_score(analysis.visual, cand.start, cand.end)

        weighted = (
            WEIGHT_TEXT * t_res.score
            + WEIGHT_AUDIO * a_score
            + WEIGHT_VISUAL * v_score
        )
        final = round(weighted * (1.0 - BOUNDARY_BONUS + BOUNDARY_BONUS * cand.boundary_quality))
        final = max(0, min(100, int(final)))

        preliminary.append((cand, t_res, a_score, v_score, final))

        if on_progress is not None and (i % 100) == 0:
            frac = (i / total_cands) * (0.7 if llm is not None else 1.0)
            on_progress(frac, f"Scored {i}/{total_cands} candidates ({cand.start:.0f}s-{cand.end:.0f}s)")

    # Sort candidates by heuristic final score descending
    preliminary.sort(key=lambda item: item[4], reverse=True)

    # ----------------------------------------------------------------------- #
    # Optional LLM Hook Refinement
    # ----------------------------------------------------------------------- #
    llm_adjusted: dict[int, tuple[TextScore, int]] = {}
    if llm is not None:
        top_k = min(len(preliminary), max(15, 3 * settings.top_n))
        if log is not None:
            log(f"Refining top {top_k} candidate hooks using local LLM ({llm.model})...")

        for idx in range(top_k):
            cancel.raise_if_cancelled()
            cand, t_res, a_score, v_score, _ = preliminary[idx]

            full_text = analysis.transcript.text_between(cand.start, cand.end)
            llm_rate = llm.rate(t_res.hook_text, full_text)

            if llm_rate is not None:
                blended_t = llm_blend(t_res, llm_rate)
                re_weighted = (
                    WEIGHT_TEXT * blended_t.score
                    + WEIGHT_AUDIO * a_score
                    + WEIGHT_VISUAL * v_score
                )
                re_final = max(0, min(100, int(round(re_weighted * (1.0 - BOUNDARY_BONUS + BOUNDARY_BONUS * cand.boundary_quality)))))
                llm_adjusted[idx] = (blended_t, re_final)

            if on_progress is not None:
                frac = 0.7 + 0.3 * ((idx + 1) / top_k)
                on_progress(frac, f"LLM hook rating {idx + 1}/{top_k} ({cand.start:.0f}s-{cand.end:.0f}s)")

    # Build final list of ScoredClips
    all_scored: list[ScoredClip] = []
    for idx, (cand, t_res, a_score, v_score, final_score) in enumerate(preliminary):
        if idx in llm_adjusted:
            final_t_res, updated_final = llm_adjusted[idx]
        else:
            final_t_res, updated_final = t_res, final_score

        clip_text = analysis.transcript.text_between(cand.start, cand.end)

        all_scored.append(
            ScoredClip(
                id=idx + 1,
                rank=idx + 1,
                start=cand.start,
                end=cand.end,
                final_score=updated_final,
                text_score=final_t_res.score,
                audio_score=a_score,
                visual_score=v_score,
                sentiment=final_t_res.sentiment,
                wpm=final_t_res.wpm,
                boundary_quality=cand.boundary_quality,
                hook_text=final_t_res.hook_text,
                text=clip_text,
                hook_mode=final_t_res.mode,
                approved=True,
            )
        )

    # Sort all scored clips by final_score descending
    all_scored.sort(key=lambda c: c.final_score, reverse=True)

    if on_progress is not None:
        on_progress(1.0, f"Scoring complete ({len(all_scored)} clips)")

    return all_scored


def select_top(
    clips: list[ScoredClip],
    top_n: int,
    min_score: int,
    max_overlap: float = 0.25,
) -> list[ScoredClip]:
    """Select top non-overlapping clips using greedy non-maximum suppression (NMS)."""
    if not clips:
        return []

    sorted_clips = sorted(clips, key=lambda c: c.final_score, reverse=True)
    selected: list[ScoredClip] = []

    for clip in sorted_clips:
        if min_score > 0 and clip.final_score < min_score:
            continue

        # Check overlap against all already selected clips
        is_overlapping = False
        for s in selected:
            if overlap_ratio(clip.start, clip.end, s.start, s.end) > max_overlap:
                is_overlapping = True
                break

        if not is_overlapping:
            selected.append(clip)
            if len(selected) >= top_n:
                break

    # Re-assign sequential rank 1..n and id 1..n
    result: list[ScoredClip] = []
    for rank_idx, c in enumerate(selected, start=1):
        result.append(replace(c, rank=rank_idx, id=rank_idx))

    return result


def select_adaptive_clips(
    clips: list[ScoredClip],
    video_duration: float,
    max_clips: int = 8,
    max_overlap: float = 0.25,
) -> list[ScoredClip]:
    """Automatically choose how many non-overlapping clips to return based on video length and score distribution.

    - Strong videos (high scores) yield more clips up to a length-based cap.
    - Weak videos (low scores) yield only their best 1-2 moments.
    - Always returns at least 1 clip when any candidate exists.
    """
    if not clips:
        return []

    length_cap = max(1, min(max_clips, int(max(0.0, video_duration) // 45.0) + 2))
    sorted_clips = sorted(clips, key=lambda c: c.final_score, reverse=True)

    non_overlapping: list[ScoredClip] = []
    for clip in sorted_clips:
        if any(overlap_ratio(clip.start, clip.end, s.start, s.end) > max_overlap for s in non_overlapping):
            continue
        non_overlapping.append(clip)
        if len(non_overlapping) >= length_cap:
            break

    if not non_overlapping:
        return []

    best_score = non_overlapping[0].final_score
    adaptive_floor = max(25, int(round(best_score * 0.65)))
    selected = [non_overlapping[0]]
    for clip in non_overlapping[1:]:
        if clip.final_score >= adaptive_floor:
            selected.append(clip)

    return [replace(c, rank=idx, id=idx) for idx, c in enumerate(selected, start=1)]


def select_qualified_clips(
    clips: list[ScoredClip],
    min_score: int = MIN_CLIP_SCORE_THRESHOLD,
    max_score: int = 100,
    max_overlap: float = 0.25,
) -> list[ScoredClip]:
    """Return every non-overlapping clip with final_score in [min_score, max_score], sorted descending."""
    if not clips:
        return []

    qualified = [
        c for c in clips
        if min_score <= c.final_score <= max_score
    ]
    qualified.sort(key=lambda c: c.final_score, reverse=True)

    selected: list[ScoredClip] = []
    for clip in qualified:
        if any(overlap_ratio(clip.start, clip.end, s.start, s.end) > max_overlap for s in selected):
            continue
        selected.append(clip)

    return [replace(c, rank=idx, id=idx) for idx, c in enumerate(selected, start=1)]
