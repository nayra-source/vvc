from __future__ import annotations

import bisect
import logging
import re

import numpy as np

from vvc.models import AudioFeatures, Candidate, Transcript, VisualFeatures, VVCError

logger = logging.getLogger("vvc.analysis.candidates")


def generate_candidates(
    transcript: Transcript,
    audio: AudioFeatures,
    visual: VisualFeatures,
    duration: float,
    min_len: float,
    max_len: float,
) -> list[Candidate]:
    """Generate high-quality clip boundary candidates aligned with sentences, speech, and scene cuts."""
    if duration < min_len:
        raise VVCError(
            f"Video duration ({duration:.1f}s) is shorter than minimum clip length ({min_len:.1f}s). "
            f"Please choose a shorter min_duration or a longer source video."
        )

    all_words = transcript.all_words()
    cuts = sorted(visual.cuts) if visual.cuts else []

    # ----------------------------------------------------------------------- #
    # 1. No-speech fallback path (empty transcript)
    # ----------------------------------------------------------------------- #
    if not all_words or transcript.is_empty:
        anchors: list[float] = [0.0]
        # Collect silence -> speech transitions from audio
        if audio.rms_db.size > 1 and audio.hop_s > 0:
            for i in range(1, audio.silent.size):
                if audio.silent[i - 1] and not audio.silent[i]:
                    anchors.append(i * audio.hop_s)

        # Collect scene cuts
        anchors.extend(cuts)
        anchors.append(duration)
        anchors = sorted(list({round(a, 2) for a in anchors if 0.0 <= a <= duration}))

        # If sparse (< 3 anchors), use a 5-second uniform grid
        if len(anchors) < 3:
            grid = np.arange(0.0, duration, 5.0).tolist()
            if not grid or grid[-1] < duration - 1.0:
                grid.append(duration)
            anchors = sorted(list({round(a, 2) for a in grid}))

        candidates: list[Candidate] = []
        for s in anchors:
            for target_len in [min_len, (min_len + max_len) * 0.5, max_len]:
                e = s + target_len
                if e <= duration and (min_len <= e - s <= max_len):
                    candidates.append(Candidate(start=s, end=e, boundary_quality=0.5))

        return _dedup_and_cap(candidates, max_count=2000)

    # ----------------------------------------------------------------------- #
    # 2. Speech-aware path: extract sentence boundaries
    # ----------------------------------------------------------------------- #
    sentence_starts: list[float] = []
    sentence_ends: list[float] = []

    current_start = all_words[0].start
    for i, w in enumerate(all_words):
        is_last = (i == len(all_words) - 1)
        next_w = all_words[i + 1] if not is_last else None

        has_term_punct = bool(re.search(r"[\.\!\?\u3002\uff01\uff1f]$", w.text))
        has_big_gap = (next_w is not None) and (next_w.start - w.end >= 0.6)

        if has_term_punct or has_big_gap or is_last:
            sentence_starts.append(current_start)
            sentence_ends.append(w.end)
            if next_w is not None:
                current_start = next_w.start

    if not sentence_starts:
        sentence_starts = [all_words[0].start]
        sentence_ends = [all_words[-1].end]

    word_starts = [w.start for w in all_words]
    word_ends = [w.end for w in all_words]

    raw_candidates: list[Candidate] = []
    targets = [
        min_len + 0.25 * (max_len - min_len),
        min_len + 0.50 * (max_len - min_len),
        min_len + 0.75 * (max_len - min_len),
        max_len,
    ]

    for s in sentence_starts:
        # Find all valid end anchors within length range
        valid_ends = [e for e in sentence_ends if min_len <= (e - s) <= max_len]
        if not valid_ends:
            continue

        # Choose up to 4 end anchors spread across target lengths with pause/cut bonus
        chosen_ends: list[float] = []
        for tgt in targets:
            ideal_end = s + tgt
            # Sort valid ends by distance to target, giving bonus for pauses and cuts
            def _end_score(e_val: float, target_end: float = ideal_end) -> float:
                dist = abs(e_val - target_end)
                bonus = 0.0
                # Pause after e_val
                next_idx = bisect.bisect_right(word_starts, e_val)
                if next_idx < len(word_starts):
                    gap = word_starts[next_idx] - e_val
                    if gap >= 0.35:
                        bonus += 1.0
                # Cut near e_val
                cut_idx = bisect.bisect_left(cuts, e_val - 0.4)
                if cut_idx < len(cuts) and abs(cuts[cut_idx] - e_val) <= 0.4:
                    bonus += 1.0
                return dist - (bonus * 2.0)

            best_e = min(valid_ends, key=_end_score)
            if best_e not in chosen_ends:
                chosen_ends.append(best_e)

        # ------------------------------------------------------------------- #
        # 3. Snapping, padding, and boundary quality calculation
        # ------------------------------------------------------------------- #
        for e in chosen_ends:
            # Snap start to a scene cut within 0.4s if it preserves window
            snapped_s = s
            cut_s_idx = bisect.bisect_left(cuts, s - 0.4)
            if cut_s_idx < len(cuts):
                cand_cut = cuts[cut_s_idx]
                if abs(cand_cut - s) <= 0.4 and min_len <= (e - cand_cut) <= max_len:
                    snapped_s = cand_cut

            # Snap end to a scene cut within 0.4s
            snapped_e = e
            cut_e_idx = bisect.bisect_left(cuts, e - 0.4)
            if cut_e_idx < len(cuts):
                cand_cut = cuts[cut_e_idx]
                if abs(cand_cut - e) <= 0.4 and min_len <= (cand_cut - snapped_s) <= max_len:
                    snapped_e = cand_cut

            # Pad start by -0.15s (without invading previous word)
            prev_w_idx = bisect.bisect_left(word_ends, snapped_s) - 1
            prev_bound = word_ends[prev_w_idx] if prev_w_idx >= 0 else 0.0
            pad_s = max(0.0, max(prev_bound, snapped_s - 0.15))

            # Pad end by +0.25s (without invading next word)
            next_w_idx = bisect.bisect_right(word_starts, snapped_e)
            next_bound = word_starts[next_w_idx] if next_w_idx < len(word_starts) else duration
            pad_e = min(duration, min(next_bound, snapped_e + 0.25))

            # Enforce strict length constraint: min_len <= length <= max_len
            cur_len = pad_e - pad_s
            if cur_len > max_len:
                excess = cur_len - max_len
                # Shrink start padding first, then end padding
                shrink_s = min(excess, snapped_s - pad_s)
                pad_s += shrink_s
                excess -= shrink_s
                if excess > 0:
                    pad_e -= excess

            if pad_e - pad_s < min_len:
                # If too short, expand within safe bounds
                deficit = min_len - (pad_e - pad_s)
                avail_e = min(duration, next_bound) - pad_e
                add_e = min(deficit, avail_e)
                pad_e += add_e
                deficit -= add_e
                if deficit > 0:
                    avail_s = pad_s - max(0.0, prev_bound)
                    pad_s -= min(deficit, avail_s)

            final_len = pad_e - pad_s
            if not (min_len - 1e-4 <= final_len <= max_len + 1e-4):
                continue

            # --------------------------------------------------------------- #
            # 4. Boundary Quality Evaluation (0..1)
            # --------------------------------------------------------------- #
            bq = 0.0
            # Starts at sentence start
            if abs(snapped_s - s) < 0.25:
                bq += 0.5
            else:
                bq += 0.2

            # Ends at sentence end
            if abs(snapped_e - e) < 0.35:
                bq += 0.3
            else:
                bq += 0.1

            # End followed by silence or cut
            has_end_cut = any(abs(c - pad_e) <= 0.3 for c in cuts)
            has_end_pause = (next_bound - pad_e) >= 0.3
            if has_end_cut or has_end_pause:
                bq += 0.2

            # Penalty if an abrupt scene cut occurs in the first or last 0.3s
            interior_cut = any(
                (pad_s < c < pad_s + 0.3) or (pad_e - 0.3 < c < pad_e)
                for c in cuts
            )
            if interior_cut:
                bq -= 0.15

            quality = max(0.0, min(1.0, bq))
            raw_candidates.append(Candidate(start=round(pad_s, 2), end=round(pad_e, 2), boundary_quality=round(quality, 2)))

    return _dedup_and_cap(raw_candidates, max_count=2000)


def _dedup_and_cap(candidates: list[Candidate], max_count: int = 2000) -> list[Candidate]:
    """De-duplicate near-identical candidates (|Δs| < 0.5 and |Δe| < 0.5) and cap at max_count."""
    if not candidates:
        return []

    # Sort primarily by start time, secondarily by boundary quality descending
    candidates.sort(key=lambda c: (c.start, -c.boundary_quality))

    deduped: list[Candidate] = []
    for cand in candidates:
        is_dup = False
        for prev in reversed(deduped[-10:]):  # Local check against recent candidates
            if abs(cand.start - prev.start) < 0.5 and abs(cand.end - prev.end) < 0.5:
                is_dup = True
                break
        if not is_dup:
            deduped.append(cand)

    if len(deduped) <= max_count:
        return deduped

    # Keep a uniform spread across start times if exceeding max_count
    indices = np.linspace(0, len(deduped) - 1, max_count, dtype=int)
    return [deduped[i] for i in indices]
