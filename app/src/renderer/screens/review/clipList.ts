import { client, toMediaUrl } from '../../api/client';
import type { ScoredClip } from '../../api/types';
import { icon } from '../../icons/sprite';
import { reviewModel, type ClipFilterMode, type ClipSortMode } from '../../state/reviewModel';
import { store } from '../../state/store';
import {
  createBadge,
  createButton,
  createScoreRing,
  createSegmentedControl,
  createSelect,
  createVirtualList,
  openContextMenu,
  type ToastManager,
} from '../../ui';
import { plural } from '../../utils/format';

const thumbCache = new Map<number, string>();
const thumbPending = new Set<number>();

function fmtTime(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function fmtDur(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

function requestThumb(clip: ScoredClip, imgEl: HTMLImageElement): void {
  const cached = thumbCache.get(clip.id);
  if (cached) {
    imgEl.src = toMediaUrl(cached);
    return;
  }
  const vidPath = store.getState().video?.path;
  if (!vidPath || thumbPending.has(clip.id)) return;
  thumbPending.add(clip.id);
  void client
    .thumbsGetRanges(vidPath, [[clip.start, clip.end]], 120)
    .then((res) => {
      thumbPending.delete(clip.id);
      if (res[0]?.path) {
        thumbCache.set(clip.id, res[0].path);
        if (imgEl.isConnected) {
          imgEl.src = toMediaUrl(res[0].path);
        }
      }
    })
    .catch(() => thumbPending.delete(clip.id));
}

function findOverlapDetail(clip: ScoredClip, allClips: ScoredClip[]): string | null {
  if (!clip.approved) return null;
  for (const other of allClips) {
    if (other.id === clip.id || !other.approved) continue;
    const ovStart = Math.max(clip.start, other.start);
    const ovEnd = Math.min(clip.end, other.end);
    if (ovEnd > ovStart) {
      return `Overlaps Clip ${other.rank} by ${(ovEnd - ovStart).toFixed(1)} s`;
    }
  }
  return null;
}

export function deleteClipsWithToast(ids: number[], toasts?: ToastManager): void {
  if (ids.length === 0) return;
  void reviewModel.removeClips(ids).then(() => {
    const label = ids.length === 1 ? 'Clip deleted' : `${plural(ids.length, 'clip')} deleted`;
    toasts?.show(label, 'info', 8000, {
      label: 'Undo',
      onClick: () => void reviewModel.undoLastRemove(),
    });
  });
}

export function mountClipList(host: HTMLElement, toasts?: ToastManager): () => void {
  host.className = 'rev-pane rev-cliplist';

  const header = document.createElement('div');
  header.className = 'rev-cliplist-hdr';

  const sumRow = document.createElement('div');
  sumRow.className = 'rev-sum-row';
  const sumText = document.createElement('span');
  sumText.className = 'rev-sum-text';
  sumText.id = 'rev-clip-summary';

  const bulkRow = document.createElement('div');
  bulkRow.className = 'rev-bulk-row';
  const topN = store.getState().settings?.analysis.top_n ?? 5;
  bulkRow.append(
    createButton({ label: 'All', variant: 'ghost', size: 'sm', onClick: () => reviewModel.setAllApproved(true) }).el,
    createButton({ label: 'None', variant: 'ghost', size: 'sm', onClick: () => reviewModel.setAllApproved(false) }).el,
    createButton({ label: `Top ${topN}`, variant: 'ghost', size: 'sm', onClick: () => reviewModel.setTopNApproved(topN) }).el,
  );
  sumRow.append(sumText, bulkRow);

  const searchInput = document.createElement('input');
  searchInput.type = 'search';
  searchInput.id = 'rev-search-input';
  searchInput.className = 'vvc-input rev-search';
  searchInput.placeholder = 'Search hooks or Clip N…';
  searchInput.setAttribute('aria-label', 'Search clips');
  searchInput.value = reviewModel.getState().search;
  searchInput.addEventListener('input', () => {
    reviewModel.updateState({ search: searchInput.value }, 'filter');
  });

  const filterSlot = document.createElement('div');
  const buildFilterSeg = (removedCount: number): void => {
    const seg = createSegmentedControl({
      label: 'Filter clips',
      options: [
        { value: 'all', label: 'All' },
        { value: 'approved', label: 'Approved' },
        { value: 'rejected', label: 'Rejected' },
        { value: 'removed', label: `Removed (${removedCount})` },
      ],
      value: reviewModel.getState().filter,
      onChange: (val) => reviewModel.updateState({ filter: val as ClipFilterMode }, 'filter'),
    });
    filterSlot.replaceChildren(seg.el);
  };
  buildFilterSeg(store.getState().removedClips.length);

  const sortSelect = createSelect({
    label: 'Sort by',
    options: [
      { value: 'score', label: 'Score' },
      { value: 'time', label: 'Time' },
      { value: 'duration', label: 'Duration' },
    ],
    value: reviewModel.getState().sort,
    onChange: (val) => reviewModel.updateState({ sort: val as ClipSortMode }, 'filter'),
  });
  sortSelect.el.id = 'rev-sort-select';

  header.append(sumRow, searchInput, filterSlot, sortSelect.el);

  const vList = createVirtualList<ScoredClip>({
    items: [],
    estimateRowHeight: 100,
    ariaLabel: 'Candidate clips',
    renderRow: (clip) => {
      const rState = reviewModel.getState();
      const isRemovedView = rState.filter === 'removed';
      const isSel = !isRemovedView && (clip.id === rState.selectedId || rState.selectedIds.includes(clip.id));
      const allClips = store.getState().clips;
      const minD = store.getState().settings?.analysis.min_duration ?? 15;
      const maxD = store.getState().settings?.analysis.max_duration ?? 60;
      const dur = clip.end - clip.start;

      const row = document.createElement('div');
      row.className = `rev-clip-card ${isSel ? 'is-selected' : ''} ${clip.approved ? '' : 'is-rejected'}`;
      row.dataset.clipId = String(clip.id);
      row.dataset.clipRank = String(clip.rank);
      row.tabIndex = 0;

      const top = document.createElement('div');
      top.className = 'rev-clip-top';

      const thumb = document.createElement('img');
      thumb.className = 'rev-clip-thumb';
      thumb.alt = `Clip ${clip.rank}`;
      requestThumb(clip, thumb);

      const ring = createScoreRing(clip.final_score, 32);

      const meta = document.createElement('div');
      meta.className = 'rev-clip-meta';
      const titleLine = document.createElement('div');
      titleLine.className = 'rev-clip-rank';
      titleLine.textContent = `Clip ${clip.rank} · ${fmtDur(dur)}`;
      const rangeLine = document.createElement('div');
      rangeLine.className = 'rev-clip-range mono';
      rangeLine.textContent = `${fmtTime(clip.start)}–${fmtTime(clip.end)}`;
      meta.append(titleLine, rangeLine);

      if (isRemovedView) {
        const restoreBtn = createButton({
          label: 'Restore',
          variant: 'secondary',
          size: 'sm',
          onClick: () => {
            void reviewModel.restoreClips([clip.id]);
          },
        });
        restoreBtn.el.addEventListener('click', (e) => e.stopPropagation());
        top.append(thumb, ring.el, meta, restoreBtn.el);
      } else {
        const appBtn = document.createElement('button');
        appBtn.type = 'button';
        appBtn.className = `rev-approve-btn ${clip.approved ? 'is-approved' : ''}`;
        appBtn.setAttribute('aria-label', clip.approved ? `Reject Clip ${clip.rank}` : `Approve Clip ${clip.rank}`);
        appBtn.title = 'Toggle approve (A)';
        appBtn.appendChild(icon(clip.approved ? 'check' : 'x', 14));
        appBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          reviewModel.toggleApprove(clip.id);
        });
        top.append(thumb, ring.el, meta, appBtn);
      }

      const bot = document.createElement('div');
      bot.className = 'rev-clip-bot';
      const hook = document.createElement('span');
      hook.className = 'rev-clip-hook';
      const hookTxt = (clip.hook_text || clip.text || 'No speech').trim();
      hook.textContent = hookTxt;
      hook.title = hookTxt;
      bot.appendChild(hook);

      if (!isRemovedView) {
        const overlapMsg = findOverlapDetail(clip, allClips);
        if (overlapMsg) {
          const ovBadge = createBadge('Overlap', 'warn');
          ovBadge.title = overlapMsg;
          bot.appendChild(ovBadge);
        } else if (dur < minD) {
          bot.appendChild(createBadge('< min', 'warn'));
        } else if (dur > maxD) {
          bot.appendChild(createBadge('> max', 'warn'));
        }
      }

      row.append(top, bot);

      if (!isRemovedView) {
        row.addEventListener('click', (e) => {
          reviewModel.selectClip(clip.id, true, {
            shift: e.shiftKey,
            multi: e.metaKey || e.ctrlKey,
          });
        });

        row.addEventListener('contextmenu', (e) => {
          e.preventDefault();
          const curSel = reviewModel.getState().selectedIds;
          const targetIds = curSel.includes(clip.id) && curSel.length > 1 ? curSel : [clip.id];
          const delLabel = targetIds.length > 1 ? `Delete ${plural(targetIds.length, 'clip')}` : 'Delete clip';
          openContextMenu(e.clientX, e.clientY, 'Clip actions', [
            {
              id: 'toggle-approve',
              label: clip.approved ? 'Reject' : 'Approve',
              onSelect: () => reviewModel.toggleApprove(clip.id),
            },
            {
              id: 'delete-clip',
              label: delLabel,
              onSelect: () => deleteClipsWithToast(targetIds, toasts),
            },
          ]);
        });
      }

      return row;
    },
  });
  vList.el.id = 'rev-clip-vlist';
  vList.el.classList.add('rev-vlist');

  host.replaceChildren(header, vList.el);

  const refresh = (): void => {
    const all = store.getState().clips;
    const removed = store.getState().removedClips;
    const approved = all.filter((c) => c.approved);
    const totalDur = approved.reduce((acc, c) => acc + Math.max(0, c.end - c.start), 0);
    sumText.textContent = `${approved.length} approved of ${all.length} · ${fmtDur(totalDur)}`;
    buildFilterSeg(removed.length);
    vList.setItems(reviewModel.filteredSortedClips());
  };

  refresh();
  const unsubModel = reviewModel.subscribe((_r, ev) => {
    if (ev === 'clips' || ev === 'edit' || ev === 'select' || ev === 'filter') {
      refresh();
    }
  });
  return () => unsubModel();
}
