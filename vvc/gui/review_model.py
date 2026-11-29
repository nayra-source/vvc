"""Observable Review Model managing clips, selection, playhead, and trim edits.

Strict contract: Pure data model with observer notifications. No GUI / widget imports.
"""
from __future__ import annotations

import bisect
import dataclasses
from typing import Any
from collections.abc import Callable

from vvc.models import ScoredClip, Transcript


class ReviewModel:
    """Central observable state container for the Review editing workspace."""

    def __init__(self) -> None:
        self.clips: list[ScoredClip] = []
        self.selected_id: int | None = None
        self.playhead: float = 0.0
        self.duration: float = 0.0
        self.min_clip_s: float = 15.0
        self.max_clip_s: float = 60.0
        self.transcript: Transcript | None = None
        self.cuts: list[float] = []

        self._word_boundaries: list[float] = []
        self._original_bounds: dict[int, tuple[float, float]] = {}
        self._listeners: list[Callable[[str, Any], None]] = []

    def subscribe(self, listener: Callable[[str, Any], None]) -> Callable[[], None]:
        """Register a callback (event_name, data) and return an unsubscription callable."""
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    def notify(self, event: str, data: Any = None) -> None:
        """Notify all registered listeners of a model change."""
        for listener in list(self._listeners):
            try:
                listener(event, data)
            except Exception:
                pass

    def set_data(
        self,
        clips: list[ScoredClip],
        duration: float,
        transcript: Transcript | None = None,
        cuts: list[float] | None = None,
        min_clip_s: float = 15.0,
        max_clip_s: float = 60.0,
    ) -> None:
        """Initialize or replace the clips dataset and timeline boundaries."""
        self.clips = list(clips)
        self.duration = max(0.1, duration)
        self.transcript = transcript
        self.cuts = sorted(cuts or [])
        self.min_clip_s = min_clip_s
        self.max_clip_s = max_clip_s

        if self.transcript and not self.transcript.is_empty:
            bounds: set[float] = set()
            for w in self.transcript.all_words():
                bounds.add(w.start)
                bounds.add(w.end)
            self._word_boundaries = sorted(bounds)
        else:
            self._word_boundaries = []

        for c in self.clips:
            if c.id not in self._original_bounds:
                self._original_bounds[c.id] = (c.start, c.end)

        if self.clips:
            if self.selected_id is None or self.get_clip(self.selected_id) is None:
                self.selected_id = self.clips[0].id
                self.playhead = self.clips[0].start
        else:
            self.selected_id = None
            self.playhead = 0.0

        self.notify("clips", self.clips)
        self.notify("select", self.selected_id)
        self.notify("playhead", {"t": self.playhead, "source": "model"})

    @property
    def selected_clip(self) -> ScoredClip | None:
        """Return the currently selected ScoredClip, or None."""
        if self.selected_id is None:
            return None
        return self.get_clip(self.selected_id)

    def get_clip(self, clip_id: int) -> ScoredClip | None:
        """Find a clip by its numeric ID."""
        for c in self.clips:
            if c.id == clip_id:
                return c
        return None

    def select_clip(self, clip_id: int | None, seek_to_start: bool = True, source: str | None = None) -> None:
        """Select a clip and optionally jump the playhead to its start time."""
        if clip_id == self.selected_id:
            return
        self.selected_id = clip_id
        self.notify("select", self.selected_id)
        if seek_to_start and clip_id is not None:
            clip = self.get_clip(clip_id)
            if clip:
                self.set_playhead(clip.start, source=source or "select")

    def set_playhead(self, t: float, source: str | None = None) -> None:
        """Update current playback / scrubber position, clamped to [0, duration]."""
        clamped = max(0.0, min(float(t), self.duration))
        self.playhead = clamped
        self.notify("playhead", {"t": clamped, "source": source})

    def update_clip_trim(
        self,
        clip_id: int,
        start: float,
        end: float,
        snap: bool = False,
    ) -> ScoredClip | None:
        """Update clip start and end boundaries with validation and optional word snapping."""
        clip = self.get_clip(clip_id)
        if not clip:
            return None

        dur = max(0.1, self.duration)
        s = max(0.0, min(float(start), dur))
        e = max(0.0, min(float(end), dur))

        if snap:
            s = self.snap_to_boundary(s, max_dist=0.35)
            e = self.snap_to_boundary(e, max_dist=0.35)

        # Enforce minimum 1.0 second length
        if e - s < 1.0:
            if start != clip.start:
                s = max(0.0, e - 1.0)
            else:
                e = min(dur, s + 1.0)

        # Update text if transcript available
        new_text = clip.text
        if self.transcript and not self.transcript.is_empty:
            extracted = self.transcript.text_between(s, e)
            if extracted:
                new_text = extracted

        updated = dataclasses.replace(clip, start=round(s, 3), end=round(e, 3), text=new_text)
        idx = next((i for i, c in enumerate(self.clips) if c.id == clip_id), None)
        if idx is not None:
            self.clips[idx] = updated
            self.notify("edit", updated)
            return updated
        return None

    def slide_clip(self, clip_id: int, delta: float) -> ScoredClip | None:
        """Shift start and end by delta without changing duration."""
        clip = self.get_clip(clip_id)
        if not clip:
            return None
        cur_len = clip.duration
        new_s = clip.start + delta
        if new_s < 0.0:
            new_s = 0.0
        if new_s + cur_len > self.duration:
            new_s = max(0.0, self.duration - cur_len)
        return self.update_clip_trim(clip_id, new_s, new_s + cur_len, snap=False)

    def nudge_start(self, delta: float) -> None:
        """Nudge selected clip start time by delta seconds."""
        if self.selected_clip:
            self.update_clip_trim(self.selected_clip.id, self.selected_clip.start + delta, self.selected_clip.end)

    def nudge_end(self, delta: float) -> None:
        """Nudge selected clip end time by delta seconds."""
        if self.selected_clip:
            self.update_clip_trim(self.selected_clip.id, self.selected_clip.start, self.selected_clip.end + delta)

    def revert_clip(self, clip_id: int) -> ScoredClip | None:
        """Revert clip boundaries to initial detected values."""
        if clip_id in self._original_bounds:
            orig_s, orig_e = self._original_bounds[clip_id]
            return self.update_clip_trim(clip_id, orig_s, orig_e, snap=False)
        return None

    def toggle_approved(self, clip_id: int) -> None:
        """Toggle approval status of a clip."""
        clip = self.get_clip(clip_id)
        if not clip:
            return
        updated = dataclasses.replace(clip, approved=not clip.approved)
        idx = next(i for i, c in enumerate(self.clips) if c.id == clip_id)
        self.clips[idx] = updated
        self.notify("edit", updated)

    def set_approved(self, clip_id: int, approved: bool) -> None:
        """Set approval status of a clip."""
        clip = self.get_clip(clip_id)
        if not clip or clip.approved == approved:
            return
        updated = dataclasses.replace(clip, approved=approved)
        idx = next(i for i, c in enumerate(self.clips) if c.id == clip_id)
        self.clips[idx] = updated
        self.notify("edit", updated)

    def set_all_approved(self, approved: bool) -> None:
        """Approve or reject all clips."""
        changed = False
        new_clips: list[ScoredClip] = []
        for c in self.clips:
            if c.approved != approved:
                new_clips.append(dataclasses.replace(c, approved=approved))
                changed = True
            else:
                new_clips.append(c)
        if changed:
            self.clips = new_clips
            self.notify("clips", self.clips)

    def set_top_n_approved(self, n: int) -> None:
        """Approve top N ranked clips, reject the rest."""
        sorted_by_rank = sorted(self.clips, key=lambda c: c.rank)
        top_ids = {c.id for c in sorted_by_rank[:n]}
        new_clips: list[ScoredClip] = []
        changed = False
        for c in self.clips:
            should_app = c.id in top_ids
            if c.approved != should_app:
                new_clips.append(dataclasses.replace(c, approved=should_app))
                changed = True
            else:
                new_clips.append(c)
        if changed:
            self.clips = new_clips
            self.notify("clips", self.clips)

    def check_duration_warning(self, clip: ScoredClip) -> tuple[bool, str]:
        """Check if clip duration violates min/max constraints (warning only)."""
        dur = clip.duration
        if dur < self.min_clip_s:
            return True, f"Length {dur:.1f}s is under {self.min_clip_s:.0f}s target"
        if dur > self.max_clip_s:
            return True, f"Length {dur:.1f}s is over {self.max_clip_s:.0f}s target"
        return False, ""

    def find_overlapping_approved(self, clip: ScoredClip) -> list[int]:
        """Find IDs of other approved clips that overlap in time with this clip."""
        if not clip.approved:
            return []
        overlaps: list[int] = []
        for other in self.clips:
            if other.id != clip.id and other.approved:
                # Check interval overlap
                if not (clip.end <= other.start or clip.start >= other.end):
                    overlaps.append(other.id)
        return overlaps

    def snap_to_boundary(self, t: float, max_dist: float = 0.35) -> float:
        """Snap timestamp t to nearest word start/end or scene cut within max_dist seconds."""
        best_t = t
        best_d = max_dist

        # Check scene cuts
        for cut in self.cuts:
            d = abs(cut - t)
            if d < best_d:
                best_d = d
                best_t = cut

        # Check transcript word boundaries via binary search
        if self._word_boundaries:
            idx = bisect.bisect_left(self._word_boundaries, t)
            for i in (idx - 1, idx, idx + 1):
                if 0 <= i < len(self._word_boundaries):
                    b = self._word_boundaries[i]
                    d = abs(b - t)
                    if d < best_d:
                        best_d = d
                        best_t = b

        return best_t

    def snap_to_sentence(self, t: float, is_end: bool = False) -> float:
        """Snap t to the start or end of the sentence or speech segment containing t."""
        if not self.transcript or not self.transcript.segments:
            return t

        for seg in self.transcript.segments:
            if seg.start <= t <= seg.end or abs(seg.start - t) < 1.0 or abs(seg.end - t) < 1.0:
                if is_end:
                    return seg.end
                return seg.start

        return t
