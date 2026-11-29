import { reviewModel } from '../state/reviewModel';
import { store, type AppStoreState } from '../state/store';
import { createEmptyState, type ToastManager } from '../ui';
import { deleteClipsWithToast, mountClipList } from './review/clipList';
import { mountInspector } from './review/inspector';
import { mountMonitor } from './review/monitor';

function isTypingTarget(el: Element | null): boolean {
  if (!el) return false;
  const tag = el.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (el as HTMLElement).isContentEditable;
}

export function mountReviewScreen(
  container: HTMLElement,
  state: AppStoreState,
  toasts?: ToastManager,
): () => void {
  if (!state.analysis || (state.clips.length === 0 && state.removedClips.length === 0)) {
    const empty = createEmptyState({
      iconName: 'review',
      title: 'No clips to review yet',
      description: 'Run analysis on your video to discover and trim viral clips.',
      actionLabel: 'Go to Analyze',
      onAction: () => store.setWorkspace('analyze'),
    });
    container.replaceChildren(empty);
    return () => undefined;
  }

  reviewModel.syncFromStore();

  const studio = document.createElement('div');
  studio.className = 'rev-studio-3col';

  const leftCol = document.createElement('div');
  leftCol.className = 'rev-col-left';
  leftCol.id = 'review-cliplist-slot';

  const centerCol = document.createElement('div');
  centerCol.className = 'rev-col-center';
  centerCol.id = 'review-monitor-slot';

  const rightCol = document.createElement('div');
  rightCol.className = 'rev-col-right';
  rightCol.id = 'review-inspector-slot';

  studio.append(leftCol, centerCol, rightCol);
  container.replaceChildren(studio);

  const unsubList = mountClipList(leftCol, toasts);
  const unsubMon = mountMonitor(centerCol);
  const unsubInsp = mountInspector(rightCol);

  const onKeyDown = (e: KeyboardEvent): void => {
    if (isTypingTarget(document.activeElement)) return;
    if (e.metaKey || e.ctrlKey) {
      if (e.key.toLowerCase() === 'z') {
        e.preventDefault();
        void reviewModel.undoLastRemove().then((ok) => {
          if (ok) toasts?.show('Restored deleted clip', 'info');
        });
      }
      return;
    }

    const r = reviewModel.getState();
    const fps = store.getState().video?.fps || 30;
    if (e.key === ' ') {
      e.preventDefault();
      document.getElementById('rev-play-btn')?.click();
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      reviewModel.setPlayhead(r.playhead - (e.shiftKey ? 1.0 : 1 / fps), 'shortcut');
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      reviewModel.setPlayhead(r.playhead + (e.shiftKey ? 1.0 : 1 / fps), 'shortcut');
    } else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      e.preventDefault();
      const ordered = reviewModel.filteredSortedClips();
      if (ordered.length === 0) return;
      const idx = ordered.findIndex((c) => c.id === r.selectedId);
      const nextIdx =
        e.key === 'ArrowDown'
          ? Math.min(ordered.length - 1, Math.max(0, idx + 1))
          : Math.max(0, idx - 1);
      const nextClip = ordered[nextIdx];
      if (nextClip) reviewModel.selectClip(nextClip.id, true);
    } else if (e.key.toLowerCase() === 'a') {
      e.preventDefault();
      reviewModel.toggleApprove();
    } else if (e.key === 'Delete' || e.key === 'Backspace') {
      e.preventDefault();
      const ids = r.selectedIds.length > 0 ? r.selectedIds : r.selectedId !== null ? [r.selectedId] : [];
      deleteClipsWithToast(ids, toasts);
    } else if (e.key === '[') {
      e.preventDefault();
      reviewModel.nudgeStart(-0.25);
    } else if (e.key === ']') {
      e.preventDefault();
      reviewModel.nudgeStart(0.25);
    } else if (e.key === '{') {
      e.preventDefault();
      reviewModel.nudgeEnd(-0.25);
    } else if (e.key === '}') {
      e.preventDefault();
      reviewModel.nudgeEnd(0.25);
    }
  };
  window.addEventListener('keydown', onKeyDown);

  return () => {
    window.removeEventListener('keydown', onKeyDown);
    unsubList();
    unsubMon();
    unsubInsp();
  };
}
