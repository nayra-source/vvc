import { client, toMediaUrl } from '../api/client';
import { store, type AppStoreState } from '../state/store';
import { createButton, createCard, createProgressBar, createProgressRing, type ProgressBarHandle, type ProgressRingHandle } from '../ui';

let activeRing: ProgressRingHandle | null = null;
let activeBar: ProgressBarHandle | null = null;
let activePill: HTMLDivElement | null = null;
let activeSubtitle: HTMLParagraphElement | null = null;

function fmtDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, '0')}`;
}

function getProgressPercent(state: AppStoreState): number {
  if (state.activeTask) {
    return Math.max(0, Math.min(100, Math.round(state.activeTask.fraction * 100)));
  }
  if (state.analysis !== null) {
    return 100;
  }
  return 0;
}

type StepStatus = 'done' | 'active' | 'pending';

function getChecklistStates(state: AppStoreState, pct: number): [StepStatus, StepStatus, StepStatus] {
  if (state.analysis !== null && !state.activeTask) {
    return ['done', 'done', 'done'];
  }
  const stage = state.activeTask?.stage ?? '';
  if (stage === 'rank' || stage === 'audio_features' || pct >= 70) {
    return ['done', 'done', 'active'];
  }
  if (stage === 'transcribe' || stage === 'visual' || pct >= 25) {
    return ['done', 'active', 'pending'];
  }
  if (stage === 'audio_extract' || stage === 'probe') {
    return ['active', 'pending', 'pending'];
  }
  return state.video ? ['done', 'active', 'pending'] : ['pending', 'pending', 'pending'];
}

function renderCheckIcon(status: StepStatus): HTMLElement {
  const wrap = document.createElement('span');
  wrap.className = 'checklist-pill__icon';
  if (status === 'done') {
    wrap.innerHTML = `
      <svg width="20" height="20" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
        <circle cx="14" cy="14" r="12.5" stroke="var(--ok)" stroke-width="2.2"/>
        <path d="M8.5 14.5L12.2 18L19.5 10.5" stroke="var(--ok)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
    `;
  } else {
    const dot = document.createElement('span');
    dot.className = status === 'active' ? 'checklist-pill__dot' : 'checklist-pill__dot checklist-pill__dot--pending';
    wrap.appendChild(dot);
  }
  return wrap;
}

function renderChecklistItems(pill: HTMLElement, statuses: [StepStatus, StepStatus, StepStatus]): void {
  const labels = ['Video ready', 'Captions written', 'Picking top clips'];
  pill.replaceChildren();
  labels.forEach((label, idx) => {
    const item = document.createElement('div');
    item.className = 'checklist-pill__item';
    const status = statuses[idx] ?? 'pending';
    item.appendChild(renderCheckIcon(status));
    const text = document.createElement('span');
    text.textContent = label;
    item.appendChild(text);
    pill.appendChild(item);
  });
}

export function updateAnalyzeProgress(_container: HTMLElement, state: AppStoreState): void {
  const pct = getProgressPercent(state);
  activeRing?.setProgress(pct);
  activeBar?.setProgress(pct);
  if (activeSubtitle) {
    activeSubtitle.textContent = state.activeTask?.message || (pct >= 100 ? 'Clips ready!' : 'Listening for great hooks and highlights');
  }
  if (activePill) {
    renderChecklistItems(activePill, getChecklistStates(state, pct));
  }
}

export function renderAnalyzeScreen(container: HTMLElement, state: AppStoreState): void {
  const screen = document.createElement('div');
  screen.className = 'screen-creating';

  const card = createCard({ className: 'creating-card' });

  // Left column — video thumbnail
  const thumbWrap = document.createElement('div');
  thumbWrap.className = 'creating-thumb';

  if (state.videoThumbPath) {
    const img = document.createElement('img');
    img.className = 'creating-thumb__img';
    img.src = toMediaUrl(state.videoThumbPath);
    img.alt = state.video?.path.split(/[/\\]/).pop() ?? 'Video thumbnail';
    thumbWrap.appendChild(img);
  }

  const thumbOverlay = document.createElement('div');
  thumbOverlay.className = 'creating-thumb__overlay';
  const caption = document.createElement('div');
  caption.className = 'creating-thumb__caption';
  if (state.video) {
    const name = (state.video.path.split(/[/\\]/).pop() ?? state.video.path).replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ');
    caption.textContent = `${name} - ${fmtDuration(state.video.duration)}`;
  } else {
    caption.textContent = 'Selected video';
  }
  thumbOverlay.appendChild(caption);
  thumbWrap.appendChild(thumbOverlay);

  // Right column — progress
  const rightCol = document.createElement('div');
  rightCol.className = 'creating-progress-col';

  const pct = getProgressPercent(state);
  activeRing = createProgressRing(pct);

  const title = document.createElement('h1');
  title.className = 't-section-title creating-progress-col__title';
  title.textContent = 'Finding your best moments...';

  const subtitle = document.createElement('p');
  subtitle.className = 'creating-progress-col__subtitle';
  subtitle.textContent = state.activeTask?.message || 'Listening for great hooks and highlights';
  activeSubtitle = subtitle;

  activeBar = createProgressBar(pct);

  activePill = document.createElement('div');
  activePill.className = 'checklist-pill';
  renderChecklistItems(activePill, getChecklistStates(state, pct));

  rightCol.append(activeRing.el, title, subtitle, activeBar.el, activePill);
  card.append(thumbWrap, rightCol);

  const footnote = document.createElement('p');
  footnote.className = 'creating-footnote';
  footnote.textContent = 'This usually takes about a minute. You can leave this screen open.';

  const cancelWrap = document.createElement('div');
  cancelWrap.className = 'creating-cancel-wrap';
  const cancelBtn = createButton({
    label: 'Cancel',
    variant: 'link',
    id: 'btn-cancel-creating',
    onClick: () => {
      void client.analysisCancel().catch(() => undefined);
      store.update({ activeTask: null, statusMessage: 'Cancelled' });
      store.setWorkspace('source');
    },
  });
  cancelWrap.appendChild(cancelBtn.el);

  screen.append(card, footnote, cancelWrap);
  container.replaceChildren(screen);
}
