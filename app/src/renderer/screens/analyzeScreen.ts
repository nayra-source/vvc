import { client, toMediaUrl } from '../api/client';
import type { CaptionStyle } from '../api/types';
import { store, type AppStoreState } from '../state/store';
import { createButton, createCard, createProgressBar, createProgressRing, openConfirmModal, type ProgressBarHandle, type ProgressRingHandle, type ToastManager } from '../ui';
import { OrganicProgressEngine, type ProgressSnapshot } from '../utils/progressEngine';

let activeRing: ProgressRingHandle | null = null;
let activeBar: ProgressBarHandle | null = null;
let activePill: HTMLDivElement | null = null;
let activeHeadline: HTMLHeadingElement | null = null;
let activeSubtitleText: HTMLSpanElement | null = null;
let activeEta: HTMLParagraphElement | null = null;
let progressEngine: OrganicProgressEngine | null = null;

function stopProgressEngine(): void {
  progressEngine?.stop();
  progressEngine = null;
}

function applyProgressSnapshot(snap: ProgressSnapshot): void {
  if (activeHeadline && !activeHeadline.isConnected) {
    stopProgressEngine();
    return;
  }
  activeRing?.setProgress(snap.displayPercent);
  activeBar?.setProgress(snap.displayPercent);
  if (activeHeadline) {
    activeHeadline.textContent = snap.headline;
  }
  if (activeSubtitleText) {
    activeSubtitleText.textContent = snap.detail;
  }
  if (activeEta) {
    activeEta.textContent = snap.etaText;
  }
}

function fmtDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, '0')}`;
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
  const task = state.activeTask;
  if (!task || task.kind !== 'analyze') {
    stopProgressEngine();
    return;
  }
  progressEngine?.ingest(task.stage, task.fraction, task.eta_s, task.telemetry);
  const realPct = Math.max(0, Math.min(100, Math.round(task.fraction * 100)));
  if (activePill) {
    renderChecklistItems(activePill, getChecklistStates(state, realPct));
  }
}

const CAPTION_PRESETS: ReadonlyArray<{
  id: string;
  label: string;
  captions: boolean;
  primary: string;
  highlight: string;
  position: string;
}> = [
  { id: 'classic-gold', label: 'Classic Gold', captions: true, primary: '#FFFFFF', highlight: '#FFD400', position: 'bottom' },
  { id: 'electric-cyan', label: 'Electric Cyan', captions: true, primary: '#FFFFFF', highlight: '#00E5FF', position: 'bottom' },
  { id: 'coral-pop', label: 'Coral Pop', captions: true, primary: '#FFFFFF', highlight: '#E5614A', position: 'middle' },
  { id: 'clean-white', label: 'Clean White', captions: true, primary: '#FFFFFF', highlight: '#FFFFFF', position: 'bottom' },
  { id: 'none', label: 'No Captions', captions: false, primary: '#FFFFFF', highlight: '#FFD400', position: 'bottom' },
];

const CAPTION_LANGUAGES: ReadonlyArray<{ value: string; label: string }> = [
  { value: 'en', label: 'English' },
  { value: 'auto', label: 'Auto-detect' },
  { value: 'es', label: 'Spanish' },
  { value: 'fr', label: 'French' },
  { value: 'de', label: 'German' },
  { value: 'pt', label: 'Portuguese' },
  { value: 'it', label: 'Italian' },
  { value: 'hi', label: 'Hindi' },
  { value: 'ja', label: 'Japanese' },
  { value: 'ko', label: 'Korean' },
  { value: 'zh', label: 'Chinese' },
  { value: 'ar', label: 'Arabic' },
  { value: 'ru', label: 'Russian' },
];

export function renderAnalyzeScreen(container: HTMLElement, state: AppStoreState, toasts?: ToastManager): void {
  const isAnalyzing = state.activeTask?.kind === 'analyze';
  const isComplete = !isAnalyzing && state.analysis !== null;

  if (!isAnalyzing) {
    stopProgressEngine();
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
    caption.textContent = 'No video selected';
  }
  thumbOverlay.appendChild(caption);
  thumbWrap.appendChild(thumbOverlay);

  // Right column
  const rightCol = document.createElement('div');
  rightCol.className = 'creating-progress-col';

  if (isAnalyzing) {
    if (!progressEngine || !progressEngine.isRunning()) {
      progressEngine = new OrganicProgressEngine(applyProgressSnapshot);
      progressEngine.start(state.video?.duration ?? 60);
    }
    if (state.activeTask) {
      progressEngine.ingest(
        state.activeTask.stage,
        state.activeTask.fraction,
        state.activeTask.eta_s,
        state.activeTask.telemetry,
      );
    }
    const snap = progressEngine.getSnapshot();
    const realPct = Math.max(0, Math.min(100, Math.round((state.activeTask?.fraction ?? 0) * 100)));

    activeRing = createProgressRing(snap.displayPercent);

    const title = document.createElement('h1');
    title.className = 't-section-title creating-progress-col__title';
    title.textContent = snap.headline;
    activeHeadline = title;

    const subtitle = document.createElement('p');
    subtitle.className = 'creating-progress-col__subtitle creating-live-line';
    subtitle.setAttribute('aria-live', 'polite');

    const pulseDot = document.createElement('span');
    pulseDot.className = 'creating-live-dot';
    pulseDot.setAttribute('aria-hidden', 'true');

    const subtitleText = document.createElement('span');
    subtitleText.textContent = snap.detail;
    activeSubtitleText = subtitleText;
    subtitle.append(pulseDot, subtitleText);

    activeBar = createProgressBar(snap.displayPercent);

    const etaLine = document.createElement('p');
    etaLine.className = 'creating-eta';
    etaLine.textContent = snap.etaText;
    activeEta = etaLine;

    activePill = document.createElement('div');
    activePill.className = 'checklist-pill';
    renderChecklistItems(activePill, getChecklistStates(state, realPct));

    rightCol.append(activeRing.el, title, subtitle, activeBar.el, etaLine, activePill);
    card.append(thumbWrap, rightCol);

    const footnote = document.createElement('p');
    footnote.className = 'creating-footnote';
    footnote.textContent = 'Live progress updates automatically as each stage finishes.';

    const cancelWrap = document.createElement('div');
    cancelWrap.className = 'creating-cancel-wrap';
    const cancelBtn = createButton({
      label: 'Cancel',
      variant: 'link',
      id: 'btn-cancel-creating',
      onClick: () => {
        openConfirmModal({
          title: 'Cancel analysis?',
          message: 'Are you sure you want to cancel finding moments? Your current analysis progress will be lost.',
          confirmLabel: 'Cancel analysis',
          cancelLabel: 'Continue',
          onConfirm: () => {
            stopProgressEngine();
            void client.analysisCancel().catch(() => undefined);
            store.update({ activeTask: null, statusMessage: 'Cancelled' });
            store.setWorkspace('source');
          },
        });
      },
    });
    cancelWrap.appendChild(cancelBtn.el);

    screen.append(card, footnote, cancelWrap);
    container.replaceChildren(screen);
    return;
  }

  activeRing = null;
  activeBar = null;
  activePill = null;
  activeHeadline = null;
  activeSubtitleText = null;
  activeEta = null;

  if (state.analysisError !== null) {
    const errRing = createProgressRing(0);
    const title = document.createElement('h1');
    title.className = 't-section-title creating-progress-col__title';
    title.textContent = 'Could not finish creating clips';

    const subtitle = document.createElement('p');
    subtitle.className = 'creating-progress-col__subtitle';
    subtitle.textContent = state.analysisError;

    const actions = document.createElement('div');
    actions.className = 'creating-actions-row';

    if (state.video) {
      const videoPath = state.video.path;
      const retryBtn = createButton({
        label: 'Retry',
        variant: 'sm',
        id: 'btn-analyze-retry',
        onClick: () => {
          if (store.getState().activeTask !== null) return;
          store.update({
            analysisError: null,
            activeTask: {
              kind: 'analyze',
              stage: 'probe',
              fraction: 0,
              message: 'Retrying analysis…',
              eta_s: null,
            },
            statusMessage: 'Retrying analysis…',
          });
          void client.analysisStart(videoPath, true).catch((err) => {
            const msg = err instanceof Error ? err.message : String(err);
            store.update({ activeTask: null, analysisError: msg, statusMessage: 'Analysis failed' });
          });
        },
      });
      actions.appendChild(retryBtn.el);
    }

    const backBtn = createButton({
      label: 'Back to Add video',
      variant: 'ghost',
      id: 'btn-analyze-back',
      onClick: () => {
        store.update({ analysisError: null, statusMessage: 'Ready' });
        store.setWorkspace('source');
      },
    });
    actions.appendChild(backBtn.el);

    rightCol.append(errRing.el, title, subtitle, actions);
    card.append(thumbWrap, rightCol);
    screen.append(card);
    container.replaceChildren(screen);
    return;
  }

  if (isComplete) {
    const ring = createProgressRing(100);
    const title = document.createElement('h1');
    title.className = 't-section-title creating-progress-col__title';
    title.textContent = state.clips.length > 0 ? 'Your clips are ready' : 'No clips found';

    const subtitle = document.createElement('p');
    subtitle.className = 'creating-progress-col__subtitle';
    subtitle.textContent =
      state.clips.length > 0
        ? `Found ${state.clips.length} ${state.clips.length === 1 ? 'clip' : 'clips'} from your video.`
        : 'No clip-worthy moments met the criteria for this video.';

    const actions = document.createElement('div');
    actions.className = 'creating-actions-row';

    if (state.clips.length > 0) {
      const viewBtn = createButton({
        label: 'View clips',
        variant: 'sm',
        id: 'btn-analyze-view-clips',
        onClick: () => store.setWorkspace('export'),
      });
      actions.appendChild(viewBtn.el);
    }

    if (state.video) {
      const videoPath = state.video.path;
      const reanalyzeBtn = createButton({
        label: 'Re-analyze',
        variant: 'ghost',
        id: 'btn-analyze-reanalyze',
        onClick: () => {
          void client.analysisStart(videoPath, true).catch(() => undefined);
        },
      });
      actions.appendChild(reanalyzeBtn.el);
    }

    const chooseBtn = createButton({
      label: 'Choose another video',
      variant: 'link',
      id: 'btn-analyze-choose-other',
      onClick: () => store.setWorkspace('source'),
    });
    actions.appendChild(chooseBtn.el);

    rightCol.append(ring.el, title, subtitle, actions);
    card.append(thumbWrap, rightCol);
    screen.append(card);
    container.replaceChildren(screen);
    return;
  }

  // Pre-analysis configuration state (or empty state if no video loaded)
  if (state.video) {
    const videoPath = state.video.path;
    const curSettings = state.settings;
    let captionsEnabled = curSettings?.export.captions ?? true;
    let position = curSettings?.export.caption_style.position || 'bottom';
    let primaryColor = curSettings?.export.caption_style.primary_color || '#FFFFFF';
    let highlightColor = curSettings?.export.caption_style.highlight_color || '#FFD400';

    // Replace static thumbnail image with a tall 9:16 live video + caption preview
    card.classList.add('creating-card--config');
    thumbWrap.classList.add('creating-thumb--tall');
    thumbWrap.replaceChildren();
    const previewVideo = document.createElement('video');
    previewVideo.className = 'creating-thumb__video';
    previewVideo.src = toMediaUrl(videoPath);
    if (state.videoThumbPath) {
      previewVideo.poster = toMediaUrl(state.videoThumbPath);
    }
    previewVideo.muted = true;
    previewVideo.playsInline = true;
    previewVideo.controls = true;
    previewVideo.preload = 'metadata';

    const captionOverlay = document.createElement('div');
    captionOverlay.className = 'creating-caption-preview';

    const captionLine = document.createElement('div');
    captionLine.className = 'creating-caption-preview__line';
    captionOverlay.appendChild(captionLine);

    thumbWrap.append(previewVideo, captionOverlay);

    const previewCol = document.createElement('div');
    previewCol.className = 'creating-preview-col';
    const previewMeta = document.createElement('p');
    previewMeta.className = 'creating-preview-meta';
    previewMeta.textContent = caption.textContent;
    previewCol.append(thumbWrap, previewMeta);

    const renderLiveCaptionPreview = (): void => {
      captionOverlay.hidden = !captionsEnabled;
      captionOverlay.dataset.position = position;
      captionLine.replaceChildren();
      if (!captionsEnabled) return;
      const words = ['WAIT', 'UNTIL', 'YOU', 'SEE', 'THIS'];
      words.forEach((word, idx) => {
        const span = document.createElement('span');
        span.textContent = idx === words.length - 1 ? word : `${word} `;
        span.style.color = idx === 2 ? highlightColor : primaryColor;
        captionLine.appendChild(span);
      });
    };

    const persistCaptionSettings = (): void => {
      const s = store.getState().settings;
      if (!s) return;
      const next = structuredClone(s);
      const nextStyle: CaptionStyle = {
        ...next.export.caption_style,
        position,
        primary_color: primaryColor,
        highlight_color: highlightColor,
        highlight_active_word: true,
      };
      next.export.captions = captionsEnabled;
      next.export.caption_style = nextStyle;
      store.setSettings(next);
      void client.setSettings(next).catch(() => undefined);
    };

    const configCol = document.createElement('div');
    configCol.className = 'creating-caption-config';

    const title = document.createElement('h1');
    title.className = 't-section-title creating-caption-config__title';
    title.textContent = 'Style your captions';

    const subtitle = document.createElement('p');
    subtitle.className = 'creating-caption-config__subtitle';
    subtitle.textContent = 'Preview how captions will appear on your clips before analyzing.';

    const presetRow = document.createElement('div');
    presetRow.className = 'creating-preset-row';
    const presetButtons: HTMLButtonElement[] = [];

    const posSelect = document.createElement('select');
    const textInput = document.createElement('input');
    const hiInput = document.createElement('input');

    const syncControlStates = (): void => {
      posSelect.disabled = !captionsEnabled;
      textInput.disabled = !captionsEnabled;
      hiInput.disabled = !captionsEnabled;
      presetButtons.forEach((btn) => {
        const pid = btn.dataset.presetId;
        const p = CAPTION_PRESETS.find((item) => item.id === pid);
        if (!p) return;
        const active = !captionsEnabled
          ? !p.captions
          : p.captions &&
            p.primary.toLowerCase() === primaryColor.toLowerCase() &&
            p.highlight.toLowerCase() === highlightColor.toLowerCase() &&
            p.position === position;
        btn.classList.toggle('is-active', active);
        btn.setAttribute('aria-pressed', String(active));
      });
    };

    CAPTION_PRESETS.forEach((preset) => {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'creating-preset-chip';
      chip.dataset.presetId = preset.id;
      chip.textContent = preset.label;
      chip.addEventListener('click', () => {
        captionsEnabled = preset.captions;
        if (preset.captions) {
          primaryColor = preset.primary;
          highlightColor = preset.highlight;
          position = preset.position;
          posSelect.value = position;
          textInput.value = primaryColor;
          hiInput.value = highlightColor;
        }
        renderLiveCaptionPreview();
        syncControlStates();
        persistCaptionSettings();
      });
      presetButtons.push(chip);
      presetRow.appendChild(chip);
    });

    const controlsGrid = document.createElement('div');
    controlsGrid.className = 'creating-caption-controls';

    // Position
    const posField = document.createElement('div');
    posField.className = 'vvc-field';
    const posLabel = document.createElement('label');
    posLabel.className = 'vvc-field__label';
    posLabel.htmlFor = 'creating-cap-position';
    posLabel.textContent = 'Position';
    posSelect.id = 'creating-cap-position';
    posSelect.className = 'vvc-select';
    [
      { value: 'bottom', label: 'Bottom' },
      { value: 'middle', label: 'Middle' },
      { value: 'top', label: 'Top' },
    ].forEach((opt) => {
      const o = document.createElement('option');
      o.value = opt.value;
      o.textContent = opt.label;
      o.selected = opt.value === position;
      posSelect.appendChild(o);
    });
    posSelect.addEventListener('change', () => {
      position = posSelect.value;
      renderLiveCaptionPreview();
      syncControlStates();
      persistCaptionSettings();
    });
    posField.append(posLabel, posSelect);

    // Language
    const langField = document.createElement('div');
    langField.className = 'vvc-field';
    const langLabel = document.createElement('label');
    langLabel.className = 'vvc-field__label';
    langLabel.htmlFor = 'creating-cap-language';
    langLabel.textContent = 'Language';
    const langSelect = document.createElement('select');
    langSelect.id = 'creating-cap-language';
    langSelect.className = 'vvc-select';
    const currentLang = curSettings?.analysis.language || 'en';
    CAPTION_LANGUAGES.forEach((opt) => {
      const o = document.createElement('option');
      o.value = opt.value;
      o.textContent = opt.label;
      o.selected = opt.value === currentLang;
      langSelect.appendChild(o);
    });
    langSelect.addEventListener('change', () => {
      const s = store.getState().settings;
      if (!s) return;
      const next = structuredClone(s);
      next.analysis.language = langSelect.value;
      store.setSettings(next);
      void client.setSettings(next).catch(() => undefined);
    });
    langField.append(langLabel, langSelect);

    // Text color
    const textField = document.createElement('div');
    textField.className = 'vvc-field';
    const textLabel = document.createElement('label');
    textLabel.className = 'vvc-field__label';
    textLabel.htmlFor = 'creating-cap-primary';
    textLabel.textContent = 'Text color';
    textInput.id = 'creating-cap-primary';
    textInput.type = 'color';
    textInput.value = primaryColor;
    textInput.className = 'vvc-input caption-color-input';
    textInput.addEventListener('input', () => {
      primaryColor = textInput.value;
      renderLiveCaptionPreview();
      syncControlStates();
      persistCaptionSettings();
    });
    textField.append(textLabel, textInput);

    // Highlight color
    const hiField = document.createElement('div');
    hiField.className = 'vvc-field';
    const hiLabel = document.createElement('label');
    hiLabel.className = 'vvc-field__label';
    hiLabel.htmlFor = 'creating-cap-highlight';
    hiLabel.textContent = 'Highlight color';
    hiInput.id = 'creating-cap-highlight';
    hiInput.type = 'color';
    hiInput.value = highlightColor;
    hiInput.className = 'vvc-input caption-color-input';
    hiInput.addEventListener('input', () => {
      highlightColor = hiInput.value;
      renderLiveCaptionPreview();
      syncControlStates();
      persistCaptionSettings();
    });
    hiField.append(hiLabel, hiInput);

    controlsGrid.append(posField, langField, textField, hiField);

    const runAnalysis = (force: boolean): void => {
      if (store.getState().activeTask !== null) return;
      store.update({
        analysisError: null,
        activeTask: {
          kind: 'analyze',
          stage: 'probe',
          fraction: 0,
          message: 'Starting analysis…',
          eta_s: null,
        },
        statusMessage: 'Analyzing video…',
      });
      void client.analysisStart(videoPath, force).catch((err) => {
        const msg = err instanceof Error ? err.message : String(err);
        store.update({ activeTask: null, analysisError: msg, statusMessage: 'Analysis failed' });
        toasts?.show(`Could not start analysis: ${msg}`, 'danger');
      });
    };

    const actions = document.createElement('div');
    actions.className = 'creating-actions-row';

    let checkingCache = false;
    const analyzeBtn = createButton({
      label: 'Analyze',
      variant: 'sm',
      id: 'btn-analyze-start',
      onClick: () => {
        if (checkingCache || store.getState().activeTask !== null) return;
        checkingCache = true;
        analyzeBtn.setDisabled(true);
        void (async () => {
          try {
            const curState = store.getState();
            const alreadyInMemory = curState.analysis?.video.path === videoPath && curState.clips.length > 0;
            const alreadyCached = alreadyInMemory || (await client.analysisIsCached(videoPath));
            if (store.getState().video?.path !== videoPath || store.getState().activeTask !== null) {
              return;
            }
            if (alreadyCached) {
              openConfirmModal({
                title: 'Video already analyzed',
                message: 'We have already analyzed this video. Would you like to re-analyze it from scratch or cancel?',
                confirmLabel: 'Re-analyze',
                cancelLabel: 'Cancel',
                onConfirm: () => runAnalysis(true),
              });
              return;
            }
            runAnalysis(false);
          } finally {
            checkingCache = false;
            analyzeBtn.setDisabled(store.getState().activeTask !== null);
          }
        })();
      },
    });

    const backBtn = createButton({
      label: 'Back',
      variant: 'ghost',
      id: 'btn-analyze-choose-video',
      onClick: () => store.setWorkspace('source'),
    });
    actions.append(analyzeBtn.el, backBtn.el);

    renderLiveCaptionPreview();
    syncControlStates();
    configCol.append(title, subtitle, presetRow, controlsGrid, actions);
    card.append(previewCol, configCol);
    screen.append(card);
    container.replaceChildren(screen);
    return;
  }

  // Idle state: no video loaded yet
  const idleRing = createProgressRing(0);
  const title = document.createElement('h1');
  title.className = 't-section-title creating-progress-col__title';
  title.textContent = 'No video analyzing yet';

  const subtitle = document.createElement('p');
  subtitle.className = 'creating-progress-col__subtitle';
  subtitle.textContent = 'Choose a video in Add Video to start finding your best moments.';

  const actions = document.createElement('div');
  actions.className = 'creating-actions-row';

  const chooseBtn = createButton({
    label: 'Choose Video',
    variant: 'sm',
    id: 'btn-analyze-choose-video',
    onClick: () => store.setWorkspace('source'),
  });
  actions.appendChild(chooseBtn.el);

  rightCol.append(idleRing.el, title, subtitle, actions);
  card.append(thumbWrap, rightCol);
  screen.append(card);
  container.replaceChildren(screen);
}
