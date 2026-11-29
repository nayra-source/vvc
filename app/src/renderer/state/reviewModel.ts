import { client } from '../api/client';
import type { ScoredClip, Segment, Word } from '../api/types';
import { store } from './store';

export type ClipFilterMode = 'all' | 'approved' | 'rejected' | 'removed';
export type ClipSortMode = 'score' | 'time' | 'duration';

export interface ReviewState {
  selectedId: number | null;
  selectedIds: number[];
  lastRemovedIds: number[];
  playhead: number;
  isPlaying: boolean;
  shuttleRate: number;
  loop: boolean;
  volume: number;
  muted: boolean;
  showCrop: boolean;
  showThirds: boolean;
  showSafeZones: boolean;
  previewAsOutput: boolean;
  filter: ClipFilterMode;
  sort: ClipSortMode;
  search: string;
  originalBounds: Record<number, { start: number; end: number }>;
}

const initialReview: ReviewState = {
  selectedId: null,
  selectedIds: [],
  lastRemovedIds: [],
  playhead: 0,
  isPlaying: false,
  shuttleRate: 1,
  loop: true,
  volume: 1,
  muted: false,
  showCrop: true,
  showThirds: true,
  showSafeZones: false,
  previewAsOutput: true,
  filter: 'all',
  sort: 'score',
  search: '',
  originalBounds: {},
};

type ReviewListener = (r: ReviewState, event: string) => void;

class ReviewModel {
  private state: ReviewState = initialReview;
  private listeners = new Set<ReviewListener>();

  public getState(): ReviewState {
    return this.state;
  }

  public subscribe(listener: ReviewListener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private emit(event: string): void {
    for (const l of this.listeners) {
      l(this.state, event);
    }
  }

  public syncFromStore(): void {
    const clips = store.getState().clips;
    const orig = { ...this.state.originalBounds };
    for (const c of clips) {
      if (!orig[c.id]) {
        orig[c.id] = { start: c.start, end: c.end };
      }
    }
    let selectedId = this.state.selectedId;
    let playhead = this.state.playhead;
    if (clips.length > 0 && (selectedId === null || !clips.some((c) => c.id === selectedId))) {
      selectedId = clips[0]!.id;
      playhead = clips[0]!.start;
    } else if (clips.length === 0) {
      selectedId = null;
      playhead = 0;
    }
    this.state = { ...this.state, originalBounds: orig, selectedId, playhead };
    this.emit('clips');
  }

  public selectedClip(): ScoredClip | null {
    const id = this.state.selectedId;
    if (id === null) return null;
    return store.getState().clips.find((c) => c.id === id) ?? null;
  }

  public selectClip(id: number, seekToStart = true, opts?: { shift?: boolean; multi?: boolean }): void {
    const clip = store.getState().clips.find((c) => c.id === id);
    if (!clip) return;
    let nextSelectedIds = [id];
    if (opts?.multi) {
      const cur = new Set(this.state.selectedIds);
      if (cur.has(id) && cur.size > 1) cur.delete(id);
      else cur.add(id);
      nextSelectedIds = Array.from(cur);
    } else if (opts?.shift && this.state.selectedId !== null) {
      const ordered = this.filteredSortedClips();
      const i0 = ordered.findIndex((c) => c.id === this.state.selectedId);
      const i1 = ordered.findIndex((c) => c.id === id);
      if (i0 >= 0 && i1 >= 0) {
        const lo = Math.min(i0, i1);
        const hi = Math.max(i0, i1);
        nextSelectedIds = ordered.slice(lo, hi + 1).map((c) => c.id);
      }
    }
    this.state = {
      ...this.state,
      selectedId: id,
      selectedIds: nextSelectedIds,
      playhead: seekToStart ? clip.start : this.state.playhead,
    };
    this.emit('select');
    if (seekToStart) {
      this.emit('playhead');
    }
  }

  public async removeClips(ids: number[]): Promise<void> {
    if (ids.length === 0) return;
    const res = await client.clipsRemove(ids);
    this.state = {
      ...this.state,
      lastRemovedIds: [...ids],
      selectedIds: this.state.selectedIds.filter((id) => !ids.includes(id)),
    };
    store.update({ clips: res.clips, removedClips: res.removed_clips });
    this.syncFromStore();
  }

  public async restoreClips(ids: number[]): Promise<void> {
    if (ids.length === 0) return;
    const res = await client.clipsRestore(ids);
    this.state = {
      ...this.state,
      lastRemovedIds: this.state.lastRemovedIds.filter((id) => !ids.includes(id)),
    };
    store.update({ clips: res.clips, removedClips: res.removed_clips });
    this.syncFromStore();
  }

  public async undoLastRemove(): Promise<boolean> {
    const ids = this.state.lastRemovedIds;
    if (ids.length === 0) return false;
    await this.restoreClips(ids);
    this.state = { ...this.state, lastRemovedIds: [] };
    return true;
  }

  public setPlayhead(t: number, source = 'ui'): void {
    const dur = store.getState().analysis?.signals.duration ?? store.getState().video?.duration ?? 0;
    const clamped = Math.max(0, Math.min(dur > 0 ? dur : t, t));
    this.state = { ...this.state, playhead: clamped };
    this.emit(source === 'player' ? 'playhead-tick' : 'playhead');
  }

  public updateState(partial: Partial<ReviewState>, event = 'ui'): void {
    this.state = { ...this.state, ...partial };
    this.emit(event);
  }

  public toggleApprove(id?: number): void {
    const targetId = id ?? this.state.selectedId;
    if (targetId === null) return;
    const clips = store.getState().clips.map((c) => (c.id === targetId ? { ...c, approved: !c.approved } : c));
    store.update({ clips });
    void client.clipsUpdate(clips);
    this.emit('edit');
  }

  public setAllApproved(approved: boolean): void {
    const clips = store.getState().clips.map((c) => ({ ...c, approved }));
    store.update({ clips });
    void client.clipsUpdate(clips);
    this.emit('clips');
  }

  public setTopNApproved(n: number): void {
    const sorted = [...store.getState().clips].sort((a, b) => a.rank - b.rank);
    const topIds = new Set(sorted.slice(0, n).map((c) => c.id));
    const clips = store.getState().clips.map((c) => ({ ...c, approved: topIds.has(c.id) }));
    store.update({ clips });
    void client.clipsUpdate(clips);
    this.emit('clips');
  }

  public updateClipTrim(id: number, start: number, end: number): void {
    const dur = store.getState().analysis?.signals.duration ?? store.getState().video?.duration ?? 99999;
    let s = Math.max(0, Math.min(dur, start));
    let e = Math.max(0, Math.min(dur, end));
    if (e - s < 1.0) {
      e = Math.min(dur, s + 1.0);
      if (e - s < 1.0) s = Math.max(0, e - 1.0);
    }
    const clips = store.getState().clips.map((c) =>
      c.id === id ? { ...c, start: Math.round(s * 1000) / 1000, end: Math.round(e * 1000) / 1000 } : c,
    );
    store.update({ clips });
    void client.clipsUpdate(clips);
    this.emit('edit');
  }

  public nudgeStart(delta: number): void {
    const c = this.selectedClip();
    if (c) this.updateClipTrim(c.id, c.start + delta, c.end);
  }

  public nudgeEnd(delta: number): void {
    const c = this.selectedClip();
    if (c) this.updateClipTrim(c.id, c.start, c.end + delta);
  }

  public revertClip(id: number): void {
    const orig = this.state.originalBounds[id];
    if (orig) {
      this.updateClipTrim(id, orig.start, orig.end);
    }
  }

  public snapToSentence(id: number, isEnd: boolean): void {
    const c = store.getState().clips.find((x) => x.id === id);
    const segs: Segment[] = store.getState().analysis?.transcript_segments ?? [];
    if (!c || segs.length === 0) return;
    const t = isEnd ? c.end : c.start;
    for (const seg of segs) {
      if ((seg.start <= t && t <= seg.end) || Math.abs(seg.start - t) < 1.5 || Math.abs(seg.end - t) < 1.5) {
        if (isEnd) this.updateClipTrim(id, c.start, seg.end);
        else this.updateClipTrim(id, seg.start, c.end);
        return;
      }
    }
  }

  public wordsForClip(clip: ScoredClip): Word[] {
    const segs = store.getState().analysis?.transcript_segments ?? [];
    const out: Word[] = [];
    for (const seg of segs) {
      if (seg.end < clip.start) continue;
      if (seg.start > clip.end) break;
      for (const w of seg.words) {
        const mid = (w.start + w.end) / 2;
        if (mid >= clip.start && mid <= clip.end) out.push(w);
      }
    }
    return out;
  }

  public filteredSortedClips(): ScoredClip[] {
    const { filter, sort, search } = this.state;
    const q = search.trim().toLowerCase();
    let list = filter === 'removed' ? [...store.getState().removedClips] : [...store.getState().clips];
    if (filter === 'approved') list = list.filter((c) => c.approved);
    else if (filter === 'rejected') list = list.filter((c) => !c.approved);
    if (q) {
      list = list.filter(
        (c) =>
          c.hook_text.toLowerCase().includes(q) ||
          c.text.toLowerCase().includes(q) ||
          `#${c.rank}`.includes(q) ||
          `clip ${c.rank}`.includes(q),
      );
    }
    if (sort === 'score') list.sort((a, b) => b.final_score - a.final_score || a.start - b.start);
    else if (sort === 'time') list.sort((a, b) => a.start - b.start);
    else list.sort((a, b) => b.end - b.start - (a.end - a.start));
    return list;
  }
}

export const reviewModel = new ReviewModel();
