import { client, toMediaUrl } from '../api/client';
import { store, type AppStoreState } from '../state/store';
import { createButton, createCard, createProgressBar, createProgressRing, type ProgressBarHandle, type ProgressRingHandle } from '../ui';

let activeRing: ProgressRingHandle | null = null;
let activeBar: ProgressBarHandle | null = null;
let activePill: HTMLDivElement | null = null;
let activeSubtitle: HTMLParagraphElement | null = null;
let analyzeStartMs: number | null = null;
let waitTimer: number | null = null;

function stopWaitTimer(): void {
  if (waitTimer !== null) {
    window.clearInterval(waitTimer);
    waitTimer = null;
  }
}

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

function getHumanizedMessage(state: AppStoreState, pct: number): string {
  if (pct >= 100) {
    return 'All done! Opening your clips...';
  }
  const elapsedS = analyzeStartMs ? (Date.now() - analyzeStartMs) / 1000 : 0;
  const stage = state.activeTask?.stage ?? '';

  if (elapsedS >= 55) {
    return 'Almost there — polishing your best moments. Thanks for waiting!';
  }
  if (elapsedS >= 30) {
    return 'Still working on your video — longer videos take a little extra time. Hang tight!';
  }
  if (elapsedS >= 12) {
    if (stage === 'transcribe' || stage === 'visual') {
      return 'Carefully listening to speech and tracking subjects — this can take a moment...';
    }
    return 'Taking a closer look at your video to find the strongest hooks...';
  }

  return 'Listening for great hooks and highlights';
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
    activeSubtitle.textContent = getHumanizedMessage(state, pct);
  }
  if (activePill) {
    renderChecklistItems(activePill, getChecklistStates(state, pct));
  }
  if (pct >= 100) {
    stopWaitTimer();
  }
}

export function renderAnalyzeScreen(container: HTMLElement, state: AppStoreState): void {
  stopWaitTimer();
  if (state.activeTask && analyzeStartMs === null) {
    analyzeStartMs = Date.now();
  } else if (!state.activeTask && state.analysis !== null) {
    analyzeStartMs = null;
  } else if (analyzeStartMs === null) {
    analyzeStartMs = Date.now();
  }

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
  subtitle.setAttribute('aria-live', 'polite');
  subtitle.textContent = getHumanizedMessage(state, pct);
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
      stopWaitTimer();
      analyzeStartMs = null;
      void client.analysisCancel().catch(() => undefined);
      store.update({ activeTask: null, statusMessage: 'Cancelled' });
      store.setWorkspace('source');
    },
  });
  cancelWrap.appendChild(cancelBtn.el);

  screen.append(card, footnote, cancelWrap);
  container.replaceChildren(screen);

  if (pct < 100) {
    waitTimer = window.setInterval(() => {
      if (!screen.isConnected || store.getState().workspace !== 'analyze') {
        stopWaitTimer();
        return;
      }
      const curState = store.getState();
      const curPct = getProgressPercent(curState);
      if (activeSubtitle) {
        activeSubtitle.textContent = getHumanizedMessage(curState, curPct);
      }
      if (curPct >= 100) {
        stopWaitTimer();
      }
    }, 1000);
  }
}
