import { client, toMediaUrl } from '../api/client';
import type { CaptionStyle } from '../api/types';
import { store, type AppStoreState } from '../state/store';
import { createButton, createCard, createProgressBar, createProgressRing, openConfirmModal, openSetupDownloadModal, type ProgressBarHandle, type ProgressRingHandle, type ToastManager } from '../ui';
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

export function updateAnalyzeOllamaBanner(container: HTMLElement, state: AppStoreState): void {
  const banner = container.querySelector<HTMLElement>('[data-testid="ollama-status-banner"]');
  if (!banner) return;
  applyOllamaBannerContent(banner, state);
}

function applyOllamaBannerContent(banner: HTMLElement, state: AppStoreState): void {
  banner.classList.remove(
    'creating-ollama-banner--ok',
    'creating-ollama-banner--offline',
    'creating-ollama-banner--checking',
  );
  const dot = document.createElement('span');
  dot.className = 'creating-ollama-banner__dot';
  dot.setAttribute('aria-hidden', 'true');

  const body = document.createElement('div');
  body.className = 'creating-ollama-banner__body';

  const label = document.createElement('span');
  label.className = 'creating-ollama-banner__label';

  if (state.ollamaStatus === 'ok') {
    banner.classList.add('creating-ollama-banner--ok');
    label.textContent = state.ollamaModel ? `Ollama is connected (${state.ollamaModel})` : 'Ollama is connected';
    body.appendChild(label);
  } else if (state.ollamaStatus === 'offline') {
    banner.classList.add('creating-ollama-banner--offline');
    label.textContent = 'Ollama is not connected';
    const note = document.createElement('span');
    note.className = 'creating-ollama-banner__note';
    note.textContent = 'Using standard mode · Start Ollama for local AI enhancement';
    body.append(label, note);
  } else {
    banner.classList.add('creating-ollama-banner--checking');
    label.textContent = 'Checking Ollama…';
    body.appendChild(label);
  }

  banner.replaceChildren(dot, body);
}

function createOllamaStatusBanner(state: AppStoreState): HTMLElement {
  const banner = document.createElement('div');
  banner.className = 'creating-ollama-banner';
  banner.dataset.testid = 'ollama-status-banner';
  banner.setAttribute('role', 'status');
  banner.setAttribute('aria-live', 'polite');
  applyOllamaBannerContent(banner, state);
  return banner;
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

const CREATING_PROGRESS_MESSAGES: readonly string[] = [
  'Please be patient — nayra-source will be happy with your earnings.',
  'Hang tight! nayra-source is crafting your viral clips for free.',
  'Good things take a moment — nayra-source is rooting for your next viral hit.',
  'Sit back and relax while nayra-source finds your highest-earning moments.',
  'Almost there — nayra-source built this free tool to help creators grow and earn.',
];

function pickCreatingProgressMessage(): string {
  const idx = Math.floor(Math.random() * CREATING_PROGRESS_MESSAGES.length);
  return CREATING_PROGRESS_MESSAGES[idx] ?? CREATING_PROGRESS_MESSAGES[0]!;
}

function startAnalysisTask(videoPath: string, force: boolean, toasts?: ToastManager, label = 'Analyzing video…'): void {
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
    statusMessage: label,
  });
  void client.analysisStart(videoPath, force).catch((err) => {
    const msg = err instanceof Error ? err.message : String(err);
    store.update({ activeTask: null, analysisError: msg, statusMessage: 'Analysis failed' });
    toasts?.show(`Could not start analysis: ${msg}`, 'danger');
  });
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

const FALLBACK_LANGUAGES: ReadonlyArray<{ id: string; label: string; rtl: boolean; cjk: boolean; preview_words: string[] }> = [
  { id: 'en', label: 'English', rtl: false, cjk: false, preview_words: ['WAIT', 'UNTIL', 'YOU', 'SEE', 'THIS'] },
  { id: 'auto', label: 'Auto-detect', rtl: false, cjk: false, preview_words: ['WAIT', 'UNTIL', 'YOU', 'SEE', 'THIS'] },
  { id: 'es', label: 'Spanish', rtl: false, cjk: false, preview_words: ['ESPERA', 'HASTA', 'VER', 'ESTO'] },
  { id: 'fr', label: 'French', rtl: false, cjk: false, preview_words: ['ATTENDS', 'DE', 'VOIR', 'ÇA'] },
  { id: 'de', label: 'German', rtl: false, cjk: false, preview_words: ['WARTE', 'BIS', 'DU', 'DAS', 'SIEHST'] },
  { id: 'pt', label: 'Portuguese', rtl: false, cjk: false, preview_words: ['ESPERE', 'ATÉ', 'VER', 'ISSO'] },
  { id: 'it', label: 'Italian', rtl: false, cjk: false, preview_words: ['ASPETTA', 'DI', 'VEDERE', 'QUESTO'] },
  { id: 'tr', label: 'Turkish', rtl: false, cjk: false, preview_words: ['BUNU', 'GÖRENE', 'KADAR', 'BEKLE'] },
  { id: 'hi-latn', label: 'Hinglish (Roman)', rtl: false, cjk: false, preview_words: ['RUKO', 'ZARA', 'YEH', 'DEKHO'] },
  { id: 'hi-deva', label: 'Hindi (Devanagari)', rtl: false, cjk: false, preview_words: ['रुको', 'ज़रा', 'यह', 'देखो'] },
  { id: 'ur', label: 'Urdu', rtl: true, cjk: false, preview_words: ['ذرا', 'رکو', 'یہ', 'دیکھو'] },
  { id: 'ja', label: 'Japanese', rtl: false, cjk: true, preview_words: ['これ', 'を', '見て', 'みて'] },
  { id: 'ko', label: 'Korean', rtl: false, cjk: false, preview_words: ['이걸', '꼭', '보세요'] },
  { id: 'zh', label: 'Chinese (Simplified)', rtl: false, cjk: true, preview_words: ['等等', '你看', '这个'] },
  { id: 'ar', label: 'Arabic', rtl: true, cjk: false, preview_words: ['انتظر', 'حتى', 'ترى', 'هذا'] },
  { id: 'ru', label: 'Russian', rtl: false, cjk: false, preview_words: ['ПОДОЖДИ', 'ПОКА', 'УВИДИШЬ', 'ЭТО'] },
];

function getLanguageList(state: AppStoreState): ReadonlyArray<{ id: string; label: string; rtl: boolean; cjk: boolean; preview_words: readonly string[] }> {
  const catLangs = state.catalog?.languages;
  if (catLangs && catLangs.length > 0) {
    return catLangs;
  }
  return FALLBACK_LANGUAGES;
}

function normalizeLangForStore(value: string): string | null {
  return value === 'auto' ? null : value;
}

function normalizeLangForSelect(value: string | null | undefined, hindiStyle?: string | null): string {
  if (!value) return 'auto';
  if (value === 'hi') {
    return hindiStyle === 'devanagari' ? 'hi-deva' : 'hi-latn';
  }
  return value;
}

const configSyncMap = new WeakMap<HTMLElement, (state: AppStoreState) => void>();
let pendingSettingsTimer: number | null = null;
let pendingSettingsFlushFn: (() => Promise<void>) | null = null;

export async function flushAnalyzeCaptionSettings(): Promise<void> {
  if (pendingSettingsTimer !== null) {
    window.clearTimeout(pendingSettingsTimer);
    pendingSettingsTimer = null;
  }
  const fn = pendingSettingsFlushFn;
  pendingSettingsFlushFn = null;
  if (fn) {
    await fn();
  }
}

export function syncAnalyzeCaptionConfig(container: HTMLElement, state: AppStoreState): boolean {
  const card = container.querySelector<HTMLElement>('.creating-card--config');
  if (!card || !state.video || card.dataset.videoPath !== state.video.path) {
    return false;
  }
  const video = card.querySelector<HTMLVideoElement>('video.creating-thumb__video');
  if (video && state.videoThumbPath) {
    const nextPoster = toMediaUrl(state.videoThumbPath);
    if (video.poster !== nextPoster) {
      video.poster = nextPoster;
    }
  }
  const syncFn = configSyncMap.get(card);
  syncFn?.(state);
  return true;
}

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

    const ollamaBanner = createOllamaStatusBanner(state);
    rightCol.append(activeRing.el, title, subtitle, ollamaBanner, activeBar.el, etaLine, activePill);
    card.append(thumbWrap, rightCol);

    const footnote = document.createElement('p');
    footnote.className = 'creating-footnote';
    footnote.textContent = pickCreatingProgressMessage();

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
        onClick: () => startAnalysisTask(videoPath, true, toasts, 'Retrying analysis…'),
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
          if (store.getState().activeTask !== null) return;
          openConfirmModal({
            title: 'Re-analyze video?',
            message: 'Do you want to analyze this video again?',
            confirmLabel: 'Re-analyze',
            cancelLabel: 'Cancel',
            onConfirm: () => startAnalysisTask(videoPath, true, toasts, 'Re-analyzing video…'),
          });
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
    if (syncAnalyzeCaptionConfig(container, state)) {
      return;
    }

    const videoPath = state.video.path;
    const curSettings = state.settings;
    let captionsEnabled = curSettings?.export.captions ?? true;
    let position = curSettings?.export.caption_style.position || 'bottom';
    let primaryColor = curSettings?.export.caption_style.primary_color || '#FFFFFF';
    let highlightColor = curSettings?.export.caption_style.highlight_color || '#FFD400';
    let selectedLang = normalizeLangForSelect(curSettings?.analysis.language, curSettings?.analysis.hindi_caption_style);
    const langCatalog = getLanguageList(state);
    let minDuration = Math.max(5, Math.min(599, curSettings?.analysis.min_duration ?? 15));
    let maxDuration = Math.max(minDuration + 1, Math.min(600, curSettings?.analysis.max_duration ?? 60));

    // Replace static thumbnail image with a tall 9:16 live video + caption preview
    card.classList.add('creating-card--config');
    card.dataset.videoPath = videoPath;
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
    previewVideo.disablePictureInPicture = true;
    previewVideo.setAttribute('controlsList', 'nofullscreen nodownload noplaybackrate noremoteplayback');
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

    let wordSpans: HTMLSpanElement[] = [];
    let renderedLang = '';
    let activeWordIdx = 2;

    const rebuildPreviewWordsIfNeeded = (): void => {
      if (renderedLang === selectedLang && wordSpans.length > 0) return;
      renderedLang = selectedLang;
      const spec = langCatalog.find((item) => item.id === selectedLang);
      const isRtl = spec?.rtl ?? (selectedLang === 'ar' || selectedLang === 'ur');
      const isCjk = spec?.cjk ?? (selectedLang === 'ja' || selectedLang === 'zh');
      captionLine.dir = isRtl ? 'rtl' : 'ltr';
      const words = spec?.preview_words ?? ['WAIT', 'UNTIL', 'YOU', 'SEE', 'THIS'];
      captionLine.replaceChildren();
      wordSpans = words.map((word, idx) => {
        const span = document.createElement('span');
        span.textContent = idx === words.length - 1 || isCjk ? word : `${word} `;
        captionLine.appendChild(span);
        return span;
      });
      activeWordIdx = Math.min(2, Math.max(0, wordSpans.length - 1));
    };

    const applyPreviewColors = (): void => {
      captionOverlay.hidden = !captionsEnabled;
      captionOverlay.dataset.position = position;
      if (!captionsEnabled) return;
      rebuildPreviewWordsIfNeeded();
      const idx = wordSpans.length > 0 ? activeWordIdx % wordSpans.length : 0;
      wordSpans.forEach((span, i) => {
        span.style.color = i === idx ? highlightColor : primaryColor;
      });
    };

    const syncWordToPlayback = (): void => {
      if (!captionsEnabled || wordSpans.length === 0) return;
      const nextIdx =
        previewVideo.paused && previewVideo.currentTime < 0.05
          ? Math.min(2, wordSpans.length - 1)
          : Math.floor(previewVideo.currentTime / 0.45) % wordSpans.length;
      if (nextIdx !== activeWordIdx) {
        activeWordIdx = nextIdx;
        applyPreviewColors();
      }
    };

    previewVideo.addEventListener('timeupdate', syncWordToPlayback);
    previewVideo.addEventListener('play', syncWordToPlayback);
    previewVideo.addEventListener('pause', syncWordToPlayback);

    const buildNextSettings = (): ReturnType<typeof store.getState>['settings'] => {
      const s = store.getState().settings;
      if (!s) return null;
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
      next.analysis.language = normalizeLangForStore(selectedLang);
      next.analysis.hindi_caption_style = selectedLang === 'hi-deva' ? 'devanagari' : 'hinglish';
      if (minDuration >= 5 && maxDuration <= 600 && minDuration < maxDuration) {
        next.analysis.min_duration = minDuration;
        next.analysis.max_duration = maxDuration;
      }
      return next;
    };

    const persistCaptionSettingsNow = async (): Promise<void> => {
      if (pendingSettingsTimer !== null) {
        window.clearTimeout(pendingSettingsTimer);
        pendingSettingsTimer = null;
      }
      pendingSettingsFlushFn = null;
      const next = buildNextSettings();
      if (!next) return;
      store.setSettings(next);
      try {
        await client.setSettings(next);
      } catch {
        // Ignore transient save errors during rapid edits
      }
    };

    const schedulePersistCaptionSettings = (): void => {
      if (pendingSettingsTimer !== null) {
        window.clearTimeout(pendingSettingsTimer);
      }
      pendingSettingsFlushFn = persistCaptionSettingsNow;
      pendingSettingsTimer = window.setTimeout(() => {
        void persistCaptionSettingsNow();
      }, 200);
    };

    const configCol = document.createElement('div');
    configCol.className = 'creating-caption-config';

    const title = document.createElement('h1');
    title.className = 't-section-title creating-caption-config__title';
    title.textContent = 'Style your captions';

    const subtitle = document.createElement('p');
    subtitle.className = 'creating-caption-config__subtitle';
    subtitle.textContent = 'Preview how captions will appear on your clips before analyzing.';

    const ollamaBanner = createOllamaStatusBanner(state);

    const presetRow = document.createElement('div');
    presetRow.className = 'creating-preset-row';
    const presetButtons: HTMLButtonElement[] = [];

    const posSelect = document.createElement('select');
    const langSelect = document.createElement('select');
    const textInput = document.createElement('input');
    const hiInput = document.createElement('input');
    const minDurInput = document.createElement('input');
    const maxDurInput = document.createElement('input');
    const durErrorEl = document.createElement('p');
    durErrorEl.className = 'creating-duration-error';
    durErrorEl.style.color = 'var(--danger, #e5614a)';
    durErrorEl.style.fontSize = '12px';
    durErrorEl.style.margin = '4px 0 0';
    durErrorEl.hidden = true;

    const validateDurations = (): boolean => {
      const mn = Number(minDurInput.value);
      const mx = Number(maxDurInput.value);
      if (!Number.isFinite(mn) || !Number.isFinite(mx)) {
        durErrorEl.textContent = 'Enter valid numbers for min and max duration.';
        durErrorEl.hidden = false;
        return false;
      }
      if (mn < 5) {
        durErrorEl.textContent = 'Minimum duration must be at least 5 seconds.';
        durErrorEl.hidden = false;
        return false;
      }
      if (mx > 600) {
        durErrorEl.textContent = 'Maximum duration cannot exceed 600 seconds.';
        durErrorEl.hidden = false;
        return false;
      }
      if (mn >= mx) {
        durErrorEl.textContent = 'Minimum duration must be less than maximum duration.';
        durErrorEl.hidden = false;
        return false;
      }
      minDuration = mn;
      maxDuration = mx;
      durErrorEl.textContent = '';
      durErrorEl.hidden = true;
      return true;
    };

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

    configSyncMap.set(card, (nextState) => {
      const s = nextState.settings;
      if (!s) return;
      captionsEnabled = s.export.captions ?? true;
      position = s.export.caption_style.position || 'bottom';
      primaryColor = s.export.caption_style.primary_color || '#FFFFFF';
      highlightColor = s.export.caption_style.highlight_color || '#FFD400';
      selectedLang = normalizeLangForSelect(s.analysis.language, s.analysis.hindi_caption_style);

      if (document.activeElement !== posSelect) posSelect.value = position;
      if (document.activeElement !== langSelect) langSelect.value = selectedLang;
      if (document.activeElement !== textInput) textInput.value = primaryColor;
      if (document.activeElement !== hiInput) hiInput.value = highlightColor;

      applyPreviewColors();
      syncControlStates();
    });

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
        applyPreviewColors();
        syncControlStates();
        void persistCaptionSettingsNow();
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
      applyPreviewColors();
      syncControlStates();
      void persistCaptionSettingsNow();
    });
    posField.append(posLabel, posSelect);

    // Language
    const langField = document.createElement('div');
    langField.className = 'vvc-field';
    const langLabel = document.createElement('label');
    langLabel.className = 'vvc-field__label';
    langLabel.htmlFor = 'creating-cap-language';
    langLabel.textContent = 'Language';
    langSelect.id = 'creating-cap-language';
    langSelect.className = 'vvc-select';
    langCatalog.forEach((opt) => {
      const o = document.createElement('option');
      o.value = opt.id;
      o.textContent = opt.label;
      o.selected = opt.id === selectedLang;
      langSelect.appendChild(o);
    });
    langSelect.addEventListener('change', () => {
      selectedLang = langSelect.value;
      applyPreviewColors();
      void persistCaptionSettingsNow();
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
      applyPreviewColors();
      syncControlStates();
      schedulePersistCaptionSettings();
    });
    textInput.addEventListener('change', () => {
      primaryColor = textInput.value;
      applyPreviewColors();
      syncControlStates();
      void persistCaptionSettingsNow();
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
      applyPreviewColors();
      syncControlStates();
      schedulePersistCaptionSettings();
    });
    hiInput.addEventListener('change', () => {
      highlightColor = hiInput.value;
      applyPreviewColors();
      syncControlStates();
      void persistCaptionSettingsNow();
    });
    hiField.append(hiLabel, hiInput);

    controlsGrid.append(posField, langField, textField, hiField);

    // Clip duration presets & custom min/max (seconds)
    const durSection = document.createElement('div');
    durSection.className = 'creating-duration-section';
    durSection.style.marginTop = '12px';

    const durHeaderRow = document.createElement('div');
    durHeaderRow.style.display = 'flex';
    durHeaderRow.style.alignItems = 'center';
    durHeaderRow.style.justifyContent = 'space-between';
    durHeaderRow.style.gap = '8px';
    durHeaderRow.style.marginBottom = '6px';

    const durLabel = document.createElement('span');
    durLabel.className = 'vvc-field__label';
    durLabel.textContent = 'Clip duration (seconds)';

    const durPresetRow = document.createElement('div');
    durPresetRow.style.display = 'flex';
    durPresetRow.style.gap = '6px';
    const durPresetBtns: HTMLButtonElement[] = [];
    const syncDurPresets = (): void => {
      durPresetBtns.forEach((b) => {
        const pMin = Number(b.dataset.min);
        const pMax = Number(b.dataset.max);
        const active = Math.abs(minDuration - pMin) < 0.1 && Math.abs(maxDuration - pMax) < 0.1;
        b.classList.toggle('is-active', active);
        b.setAttribute('aria-pressed', String(active));
      });
    };
    [
      { label: 'Shorts (15–60s)', min: 15, max: 60 },
      { label: '60–90s', min: 60, max: 90 },
      { label: '90–180s', min: 90, max: 180 },
    ].forEach((p) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'creating-preset-chip';
      b.textContent = p.label;
      b.dataset.min = String(p.min);
      b.dataset.max = String(p.max);
      b.addEventListener('click', () => {
        minDurInput.value = String(p.min);
        maxDurInput.value = String(p.max);
        if (validateDurations()) {
          syncDurPresets();
          analyzeBtn.setDisabled(store.getState().activeTask !== null);
          void persistCaptionSettingsNow();
        }
      });
      durPresetBtns.push(b);
      durPresetRow.appendChild(b);
    });
    durHeaderRow.append(durLabel, durPresetRow);

    const durInputsRow = document.createElement('div');
    durInputsRow.style.display = 'grid';
    durInputsRow.style.gridTemplateColumns = '1fr 1fr';
    durInputsRow.style.gap = '10px';

    const minField = document.createElement('div');
    minField.className = 'vvc-field';
    const minLbl = document.createElement('label');
    minLbl.className = 'vvc-field__label';
    minLbl.htmlFor = 'creating-min-duration';
    minLbl.textContent = 'Min duration (s)';
    minDurInput.id = 'creating-min-duration';
    minDurInput.type = 'number';
    minDurInput.min = '5';
    minDurInput.max = '599';
    minDurInput.step = '1';
    minDurInput.value = String(minDuration);
    minDurInput.className = 'vvc-input';
    minField.append(minLbl, minDurInput);

    const maxField = document.createElement('div');
    maxField.className = 'vvc-field';
    const maxLbl = document.createElement('label');
    maxLbl.className = 'vvc-field__label';
    maxLbl.htmlFor = 'creating-max-duration';
    maxLbl.textContent = 'Max duration (s)';
    maxDurInput.id = 'creating-max-duration';
    maxDurInput.type = 'number';
    maxDurInput.min = '6';
    maxDurInput.max = '600';
    maxDurInput.step = '1';
    maxDurInput.value = String(maxDuration);
    maxDurInput.className = 'vvc-input';
    maxField.append(maxLbl, maxDurInput);

    const onDurInput = (persistNow: boolean): void => {
      const ok = validateDurations();
      syncDurPresets();
      analyzeBtn.setDisabled(!ok || store.getState().activeTask !== null);
      if (ok) {
        if (persistNow) {
          void persistCaptionSettingsNow();
        } else {
          schedulePersistCaptionSettings();
        }
      }
    };
    minDurInput.addEventListener('input', () => onDurInput(false));
    minDurInput.addEventListener('change', () => onDurInput(true));
    maxDurInput.addEventListener('input', () => onDurInput(false));
    maxDurInput.addEventListener('change', () => onDurInput(true));

    durInputsRow.append(minField, maxField);
    syncDurPresets();
    durSection.append(durHeaderRow, durInputsRow, durErrorEl);

    const actions = document.createElement('div');
    actions.className = 'creating-actions-row creating-actions-row--split';

    let checkingCache = false;
    const analyzeBtn = createButton({
      label: 'Create Clips',
      variant: 'sm',
      id: 'btn-analyze-start',
      onClick: () => {
        if (checkingCache || store.getState().activeTask !== null) return;
        checkingCache = true;
        analyzeBtn.setDisabled(true);
        void (async () => {
          try {
            await persistCaptionSettingsNow();
            const curState = store.getState();
            const targetLang = normalizeLangForStore(selectedLang);
            const sameLangInMemory = (curState.analysis?.language_hint ?? null) === targetLang;
            const alreadyInMemory =
              curState.analysis?.video.path === videoPath && curState.clips.length > 0 && sameLangInMemory;
            const alreadyCached = alreadyInMemory || (await client.analysisIsCached(videoPath));
            if (store.getState().video?.path !== videoPath || store.getState().activeTask !== null) {
              return;
            }
            const launchWithSetupCheck = async (forceRun: boolean): Promise<void> => {
              try {
                const reqPlan = await client.requirementsCheck({ language: targetLang });
                if (!reqPlan.all_ready && reqPlan.missing.length > 0) {
                  openSetupDownloadModal({
                    plan: reqPlan,
                    language: targetLang,
                    toasts,
                    onReady: () => startAnalysisTask(videoPath, forceRun, toasts),
                  });
                  return;
                }
              } catch {
                // If requirements check fails unexpectedly, fall back to direct analysis path
              }
              startAnalysisTask(videoPath, forceRun, toasts);
            };
            if (alreadyCached) {
              openConfirmModal({
                title: 'Video already analyzed',
                message: 'We have already analyzed this video. Would you like to re-analyze it from scratch or cancel?',
                confirmLabel: 'Re-analyze',
                cancelLabel: 'Cancel',
                onConfirm: () => {
                  void launchWithSetupCheck(true);
                },
              });
              return;
            }
            await launchWithSetupCheck(false);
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
      onClick: () => {
        void persistCaptionSettingsNow();
        store.setWorkspace('source');
      },
    });
    actions.append(backBtn.el, analyzeBtn.el);

    applyPreviewColors();
    syncControlStates();
    configCol.append(title, subtitle, ollamaBanner, presetRow, controlsGrid, durSection, actions);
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
