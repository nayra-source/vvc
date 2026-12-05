import { client, toMediaUrl } from '../api/client';
import type { CaptionEventItem, CaptionEventsResult, CaptionStyle, ExportSettings, ScoredClip } from '../api/types';
import { store, type AppStoreState } from '../state/store';
import { createBadge, createButton, createCheckbox, openConfirmModal, openConflictModal, showError, type ToastManager } from '../ui';
import { openTrimModal } from '../ui/TrimModal';
import { plural } from '../utils/format';
import {
  buildCaptionEventsCacheKey,
  CaptionEventsLruCache,
  seedCaptionCacheFromBatch,
} from '../utils/captionCache';

const clipThumbCache = new Map<string, string>();
const clipPreviewCache = new Map<string, string>();
const clipPreviewListeners = new Map<string, (path: string) => void>();
const clipCaptionEventsCache = new CaptionEventsLruCache(200);
const exportCaptionSyncMap = new WeakMap<HTMLElement, Set<(state: AppStoreState, reloadEvents?: boolean) => void>>();

export function makePreviewCacheKey(
  videoPath: string,
  clipId: number,
  start: number,
  end: number,
  aspect: string,
  fit: string,
  speakerFocus: boolean,
): string {
  const sig = JSON.stringify({ aspect, fit, speaker_focus: speakerFocus });
  return `${videoPath}:${clipId}:${start.toFixed(2)}:${end.toFixed(2)}:${sig}`;
}

export function seedClipPreview(p: {
  video_path?: string;
  clip_id?: number;
  start?: number;
  end?: number;
  aspect?: string;
  fit?: string;
  speaker_focus?: boolean;
  path?: string;
}): void {
  if (!p.video_path || typeof p.clip_id !== 'number' || typeof p.start !== 'number' || typeof p.end !== 'number' || !p.path) {
    return;
  }
  const key = makePreviewCacheKey(
    p.video_path,
    p.clip_id,
    p.start,
    p.end,
    p.aspect ?? '9:16 Vertical',
    p.fit ?? 'Crop to fill',
    p.speaker_focus ?? true,
  );
  clipPreviewCache.set(key, p.path);
  const cb = clipPreviewListeners.get(key);
  if (cb) cb(p.path);
}

export function seedCaptionEvents(
  videoPath: string,
  clips: readonly ScoredClip[],
  lang: string,
  exportSettings: ExportSettings | undefined,
  byClipId: Record<string, CaptionEventsResult> | undefined,
): number {
  return seedCaptionCacheFromBatch(clipCaptionEventsCache, videoPath, clips, lang, exportSettings, byClipId);
}

const CLIPS_PAGE_SIZE = 24;
let clipScoreFilter: 'all' | '60' | '80' = 'all';
let clipSortOrder: 'score' | 'timeline' = 'score';
let clipVisibleLimit = CLIPS_PAGE_SIZE;

export function clearExportCaches(): void {
  pauseActiveCardVideo();
  clipThumbCache.clear();
  clipPreviewCache.clear();
  clipPreviewListeners.clear();
  clipCaptionEventsCache.clear();
  clipPlayButtons.clear();
  activeCardVideo = null;
  activePreviewCloseFn = null;
  clipVisibleLimit = CLIPS_PAGE_SIZE;
}

export function syncExportCaptions(container: HTMLElement, state: AppStoreState, reloadEvents = false): boolean {
  const screen = container.querySelector<HTMLElement>('.screen-export');
  if (!screen) return false;
  const fns = exportCaptionSyncMap.get(screen);
  fns?.forEach((fn) => fn(state, reloadEvents));
  return true;
}
let activeCardVideo: { video: HTMLVideoElement; syncUi: () => void } | null = null;
const clipPlayButtons = new Set<{ btn: HTMLButtonElement; getVideo: () => HTMLVideoElement | null }>();

function syncOtherPlayButtons(playingVideo: HTMLVideoElement | null): void {
  for (const entry of clipPlayButtons) {
    if (!entry.btn.isConnected) {
      clipPlayButtons.delete(entry);
      continue;
    }
    const ownVideo = entry.getVideo();
    entry.btn.disabled = playingVideo !== null && ownVideo !== playingVideo;
  }
}

const SPEAKER_ON_SVG = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"></polygon><path d="M15.54 8.46a5 5 0 0 1 0 7.07"></path><path d="M19.07 4.93a10 10 0 0 1 0 14.14"></path></svg>`;
const SPEAKER_MUTED_SVG = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"></polygon><line x1="22" y1="9" x2="16" y2="15"></line><line x1="16" y1="9" x2="22" y2="15"></line></svg>`;
const CLOSE_PREVIEW_SVG = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>`;

function setMuteButtonIcon(btn: HTMLButtonElement, muted: boolean): void {
  btn.innerHTML = muted ? SPEAKER_MUTED_SVG : SPEAKER_ON_SVG;
}

let activePreviewBackdrop: HTMLDivElement | null = null;
let activePreviewModal: HTMLDivElement | null = null;
let activePreviewCloseFn: (() => void) | null = null;
let previewDismissBound = false;

function ensurePreviewDismissHandlers(): void {
  if (previewDismissBound) return;
  previewDismissBound = true;
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && activePreviewCloseFn) {
      activePreviewCloseFn();
    }
  });
}

function pauseActiveCardVideo(except?: HTMLVideoElement): void {
  if (activeCardVideo && activeCardVideo.video !== except) {
    activeCardVideo.video.pause();
    activeCardVideo.syncUi();
    activeCardVideo = null;
    activePreviewCloseFn = null;
    if (activePreviewBackdrop) {
      activePreviewBackdrop.hidden = true;
    }
    if (activePreviewModal) {
      activePreviewModal.hidden = true;
    }
  }
}

function fmtDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, '0')}`;
}

function splitHookWords(clip: ScoredClip): { lead: string; accent: string } {
  const raw = (clip.hook_text || clip.text || 'WATCH THIS').trim();
  const words = raw.split(/\s+/).slice(0, 6);
  if (words.length <= 1) {
    return { lead: '', accent: words[0] ?? 'THIS' };
  }
  const last = words[words.length - 1] ?? '';
  return { lead: words.slice(0, -1).join(' '), accent: last };
}

function buildHookMarkup(lead: string, accent: string, accentClass: string): DocumentFragment {
  const frag = document.createDocumentFragment();
  if (lead) {
    frag.appendChild(document.createTextNode(`${lead} `));
  }
  const span = document.createElement('span');
  span.className = accentClass;
  span.textContent = accent;
  frag.appendChild(span);
  return frag;
}

async function chooseExportDir(state: AppStoreState): Promise<string | null> {
  let initialDir = state.settings?.export.output_dir ?? '';
  if (!initialDir) {
    try {
      const paths = await client.api().appPaths();
      const sep = paths.platform === 'win32' ? '\\' : '/';
      const base = paths.videos || paths.home;
      if (base) {
        initialDir = `${base.replace(/[/\\]+$/, '')}${sep}Viral Clips`;
      }
    } catch {
      // Ignore path lookup failure
    }
  }
  return client.api().chooseFolderDialog(initialDir || undefined);
}

export function renderExportScreen(container: HTMLElement, state: AppStoreState, toasts: ToastManager): void {
  const prevLeftScroll = container.querySelector<HTMLElement>('.export-left')?.scrollTop ?? 0;
  const clips = state.clips;
  const isExporting = state.activeTask?.kind === 'export';
  const exportPct = isExporting ? Math.round((state.activeTask?.fraction ?? 0) * 100) : 0;

  const screen = document.createElement('div');
  screen.className = 'screen-export';

  const body = document.createElement('div');
  body.className = 'export-body';

  // Left column: Heading + 2-column clip grid
  const left = document.createElement('div');
  left.className = 'export-left';

  const heading = document.createElement('h1');
  heading.className = 't-page-title export-heading';
  heading.textContent = `${clips.length} ${clips.length === 1 ? 'clip' : 'clips'} found (score 40\u2013100)`;

  const subtitleRow = document.createElement('div');
  subtitleRow.className = 'export-subtitle-row';

  const subtitle = document.createElement('p');
  subtitle.className = 't-subtitle export-subtitle';
  subtitle.textContent = 'Export and View';

  const captionControls = document.createElement('div');
  captionControls.className = 'export-caption-controls';

  const curCapStyle = state.settings?.export.caption_style;
  let capPos = curCapStyle?.position || 'bottom';
  let capPrimary = curCapStyle?.primary_color || '#FFFFFF';
  let capHighlight = curCapStyle?.highlight_color || '#FFD400';
  let persistCapTimer: number | null = null;
  let pendingCapPersist = false;

  const flushCaptionStyleSave = async (): Promise<void> => {
    if (persistCapTimer !== null) {
      window.clearTimeout(persistCapTimer);
      persistCapTimer = null;
    }
    if (!pendingCapPersist) return;
    pendingCapPersist = false;
    const latest = store.getState().settings;
    if (!latest) return;
    try {
      await client.setSettings(latest);
    } catch (err) {
      showError(toasts, err, { context: 'settings' });
    }
  };

  const applyInlineCaptionStyle = (persistNow: boolean): void => {
    const s = store.getState().settings;
    if (!s) return;
    const next = structuredClone(s);
    const nextStyle: CaptionStyle = {
      ...next.export.caption_style,
      position: capPos,
      primary_color: capPrimary,
      highlight_color: capHighlight,
    };
    next.export.caption_style = nextStyle;
    store.setSettings(next);
    pendingCapPersist = true;

    if (persistCapTimer !== null) {
      window.clearTimeout(persistCapTimer);
      persistCapTimer = null;
    }
    if (persistNow) {
      void flushCaptionStyleSave();
    } else {
      persistCapTimer = window.setTimeout(() => {
        persistCapTimer = null;
        void flushCaptionStyleSave();
      }, 300);
    }
  };

  const posField = document.createElement('div');
  posField.className = 'export-caption-field';
  const posLabel = document.createElement('label');
  posLabel.className = 'export-caption-field__label';
  posLabel.htmlFor = 'export-caption-position';
  posLabel.textContent = 'Position';
  const posSelect = document.createElement('select');
  posSelect.id = 'export-caption-position';
  posSelect.className = 'vvc-select export-caption-select';
  posSelect.dataset.testid = 'export-caption-position';
  posSelect.disabled = isExporting;
  [
    { value: 'bottom', label: 'Bottom' },
    { value: 'middle', label: 'Middle' },
    { value: 'top', label: 'Top' },
  ].forEach((opt) => {
    const o = document.createElement('option');
    o.value = opt.value;
    o.textContent = opt.label;
    o.selected = opt.value === capPos;
    posSelect.appendChild(o);
  });
  posSelect.addEventListener('change', () => {
    capPos = posSelect.value;
    applyInlineCaptionStyle(true);
  });
  posField.append(posLabel, posSelect);

  const primaryField = document.createElement('div');
  primaryField.className = 'export-caption-field';
  const primaryLabel = document.createElement('label');
  primaryLabel.className = 'export-caption-field__label';
  primaryLabel.htmlFor = 'export-caption-primary-color';
  primaryLabel.textContent = 'Text';
  const primaryInput = document.createElement('input');
  primaryInput.id = 'export-caption-primary-color';
  primaryInput.type = 'color';
  primaryInput.value = capPrimary;
  primaryInput.className = 'vvc-input export-caption-color';
  primaryInput.dataset.testid = 'export-caption-primary-color';
  primaryInput.disabled = isExporting;
  primaryInput.addEventListener('input', () => {
    capPrimary = primaryInput.value;
    applyInlineCaptionStyle(false);
  });
  primaryInput.addEventListener('change', () => {
    capPrimary = primaryInput.value;
    applyInlineCaptionStyle(true);
  });
  primaryField.append(primaryLabel, primaryInput);

  const highlightField = document.createElement('div');
  highlightField.className = 'export-caption-field';
  const highlightLabel = document.createElement('label');
  highlightLabel.className = 'export-caption-field__label';
  highlightLabel.htmlFor = 'export-caption-highlight-color';
  highlightLabel.textContent = 'Highlight';
  const highlightInput = document.createElement('input');
  highlightInput.id = 'export-caption-highlight-color';
  highlightInput.type = 'color';
  highlightInput.value = capHighlight;
  highlightInput.className = 'vvc-input export-caption-color';
  highlightInput.dataset.testid = 'export-caption-highlight-color';
  highlightInput.disabled = isExporting;
  highlightInput.addEventListener('input', () => {
    capHighlight = highlightInput.value;
    applyInlineCaptionStyle(false);
  });
  highlightInput.addEventListener('change', () => {
    capHighlight = highlightInput.value;
    applyInlineCaptionStyle(true);
  });
  highlightField.append(highlightLabel, highlightInput);

  captionControls.append(posField, primaryField, highlightField);
  subtitleRow.append(subtitle, captionControls);

  const selectedCount = clips.filter((c) => c.approved).length;
  const selectBar = document.createElement('div');
  selectBar.className = 'export-select-bar';

  const selectAllBtn = createButton({
    label: 'Select All',
    variant: 'ghost',
    id: 'btn-export-select-all',
    disabled: isExporting,
    onClick: () => {
      const nextClips = store.getState().clips.map((c) => ({ ...c, approved: true }));
      store.update({ clips: nextClips });
      void client.clipsUpdate(nextClips).catch(() => undefined);
    },
  });
  selectAllBtn.el.classList.add('export-select-btn');

  const deselectAllBtn = createButton({
    label: 'Deselect All',
    variant: 'ghost',
    id: 'btn-export-deselect-all',
    disabled: isExporting,
    onClick: () => {
      const nextClips = store.getState().clips.map((c) => ({ ...c, approved: false }));
      store.update({ clips: nextClips });
      void client.clipsUpdate(nextClips).catch(() => undefined);
    },
  });
  deselectAllBtn.el.classList.add('export-select-btn');

  if (clips.length === 0) {
    selectAllBtn.el.hidden = true;
    deselectAllBtn.el.hidden = true;
  } else if (selectedCount === 0) {
    selectAllBtn.el.hidden = false;
    deselectAllBtn.el.hidden = true;
  } else if (selectedCount === clips.length) {
    selectAllBtn.el.hidden = true;
    deselectAllBtn.el.hidden = false;
  } else {
    selectAllBtn.el.hidden = false;
    deselectAllBtn.el.hidden = false;
  }

  const speakerToggleWrap = document.createElement('label');
  speakerToggleWrap.className = 'export-speaker-toggle';
  speakerToggleWrap.title = 'Automatically keeps the person speaking centered in vertical clips';

  const speakerCheckbox = createCheckbox({
    checked: state.settings?.export.speaker_focus ?? true,
    ariaLabel: 'Smart Speaker Focus',
    onChange: (checked) => {
      const s = store.getState().settings;
      if (!s) return;
      const next = structuredClone(s);
      next.export.speaker_focus = checked;
      store.setSettings(next);
      void client.setSettings(next).catch((err) => {
        showError(toasts, err, { context: 'settings' });
      });
    },
  });
  speakerCheckbox.el.id = 'export-speaker-focus';
  speakerCheckbox.el.disabled = isExporting;

  const speakerLabel = document.createElement('span');
  speakerLabel.className = 'export-speaker-toggle__label';
  speakerLabel.textContent = 'Smart Speaker Focus';

  speakerToggleWrap.append(speakerCheckbox.el, speakerLabel);

  const minScoreVal = clipScoreFilter === '80' ? 80 : clipScoreFilter === '60' ? 60 : 0;
  const filteredClips = clips
    .filter((c) => c.final_score >= minScoreVal)
    .slice()
    .sort((a, b) => (clipSortOrder === 'timeline' ? a.start - b.start : b.final_score - a.final_score));
  const visibleClips = filteredClips.slice(0, clipVisibleLimit);

  const filterSelect = document.createElement('select');
  filterSelect.className = 'vvc-select';
  filterSelect.setAttribute('aria-label', 'Filter clips by score');
  filterSelect.style.width = 'auto';
  filterSelect.style.minWidth = '115px';
  [
    { value: 'all', label: 'All (40–100)' },
    { value: '60', label: 'Score 60+' },
    { value: '80', label: 'Score 80+' },
  ].forEach((opt) => {
    const o = document.createElement('option');
    o.value = opt.value;
    o.textContent = opt.label;
    o.selected = opt.value === clipScoreFilter;
    filterSelect.appendChild(o);
  });
  filterSelect.addEventListener('change', () => {
    clipScoreFilter = (filterSelect.value as 'all' | '60' | '80') || 'all';
    clipVisibleLimit = CLIPS_PAGE_SIZE;
    renderExportScreen(container, store.getState(), toasts);
  });

  const sortSelect = document.createElement('select');
  sortSelect.className = 'vvc-select';
  sortSelect.setAttribute('aria-label', 'Sort clips');
  sortSelect.style.width = 'auto';
  sortSelect.style.minWidth = '130px';
  [
    { value: 'score', label: 'Highest score' },
    { value: 'timeline', label: 'Timeline order' },
  ].forEach((opt) => {
    const o = document.createElement('option');
    o.value = opt.value;
    o.textContent = opt.label;
    o.selected = opt.value === clipSortOrder;
    sortSelect.appendChild(o);
  });
  sortSelect.addEventListener('change', () => {
    clipSortOrder = (sortSelect.value as 'score' | 'timeline') || 'score';
    renderExportScreen(container, store.getState(), toasts);
  });

  selectBar.append(selectAllBtn.el, deselectAllBtn.el, filterSelect, sortSelect, speakerToggleWrap);

  const grid = document.createElement('div');
  grid.className = 'clip-grid';
  clipPlayButtons.clear();

  ensurePreviewDismissHandlers();
  if (!activePreviewBackdrop || !activePreviewBackdrop.isConnected) {
    activePreviewBackdrop = document.createElement('div');
    activePreviewBackdrop.className = 'clip-preview-backdrop';
    activePreviewBackdrop.hidden = true;
    document.body.appendChild(activePreviewBackdrop);
  }
  if (!activePreviewModal || !activePreviewModal.isConnected) {
    activePreviewModal = document.createElement('div');
    activePreviewModal.className = 'clip-preview-modal';
    activePreviewModal.hidden = true;
    document.body.appendChild(activePreviewModal);
  }

  const previewAspect = state.settings?.export.aspect ?? '9:16 Vertical';
  const previewFit = state.settings?.export.fit ?? 'Crop to fill';
  const previewSpeakerFocus = state.settings?.export.speaker_focus ?? true;

  const screenSyncFns = new Set<(s: AppStoreState, reloadEvents?: boolean) => void>();
  exportCaptionSyncMap.set(screen, screenSyncFns);
  clipPreviewListeners.clear();

  visibleClips.forEach((clip, cardIdx) => {
    const card = document.createElement('div');
    card.className = 'clip-card';
    card.dataset.testid = `clip-card-${clip.id}`;

    // Inline 9:16 video preview player
    const thumbWrap = document.createElement('div');
    thumbWrap.className = 'clip-card__thumb';
    thumbWrap.tabIndex = 0;
    thumbWrap.setAttribute('role', 'region');
    thumbWrap.setAttribute('aria-label', `Clip ${clip.rank} preview player`);
    thumbWrap.dataset.testid = 'clip-player';

    const thumbKey = `${state.video?.path ?? ''}:${clip.id}:${clip.start.toFixed(1)}`;
    const cachedThumb = clipThumbCache.get(thumbKey);
    if (cachedThumb) {
      const img = document.createElement('img');
      img.className = 'clip-card__thumb-img';
      img.src = toMediaUrl(cachedThumb);
      img.alt = `Clip ${clip.rank}`;
      thumbWrap.appendChild(img);
    } else if (state.video) {
      const mid = clip.start + (clip.end - clip.start) / 2;
      void client.thumbsGet(state.video.path, [mid], 320).then((res) => {
        if (res[0]?.path) {
          clipThumbCache.set(thumbKey, res[0].path);
          const img = document.createElement('img');
          img.className = 'clip-card__thumb-img';
          img.src = toMediaUrl(res[0].path);
          img.alt = `Clip ${clip.rank}`;
          thumbWrap.prepend(img);
        }
      }).catch(() => undefined);
    }

    const thumbOverlay = document.createElement('div');
    thumbOverlay.className = 'clip-card__thumb-overlay';
    const hookEl = document.createElement('div');
    hookEl.className = 'clip-card__hook';
    const { lead, accent } = splitHookWords(clip);
    hookEl.appendChild(buildHookMarkup(lead, accent, 'clip-card__hook-accent'));
    thumbOverlay.appendChild(hookEl);
    thumbWrap.appendChild(thumbOverlay);

    const previewKey = makePreviewCacheKey(
      state.video?.path ?? '',
      clip.id,
      clip.start,
      clip.end,
      previewAspect,
      previewFit,
      previewSpeakerFocus,
    );
    let videoEl: HTMLVideoElement | null = null;
    let isLoadingPreview = false;

    const playBtn = document.createElement('button');
    playBtn.type = 'button';
    playBtn.className = 'clip-card__play-btn';
    playBtn.dataset.testid = 'clip-play-btn';
    playBtn.setAttribute('aria-label', `Play clip ${clip.rank}`);
    playBtn.textContent = '▶';
    clipPlayButtons.add({ btn: playBtn, getVideo: () => videoEl });

    const closePreviewBtn = document.createElement('button');
    closePreviewBtn.type = 'button';
    closePreviewBtn.className = 'clip-card__close-btn';
    closePreviewBtn.setAttribute('aria-label', `Close clip ${clip.rank} preview`);
    closePreviewBtn.innerHTML = CLOSE_PREVIEW_SVG;
    closePreviewBtn.hidden = true;

    const loaderEl = document.createElement('span');
    loaderEl.className = 'clip-card__loader';
    loaderEl.setAttribute('aria-hidden', 'true');
    loaderEl.hidden = true;

    const controlsBar = document.createElement('div');
    controlsBar.className = 'clip-card__controls';
    controlsBar.hidden = true;

    const scrubber = document.createElement('input');
    scrubber.type = 'range';
    scrubber.className = 'clip-card__scrubber';
    scrubber.min = '0';
    scrubber.max = '100';
    scrubber.step = '0.5';
    scrubber.value = '0';
    scrubber.setAttribute('aria-label', `Seek clip ${clip.rank}`);

    const muteBtn = document.createElement('button');
    muteBtn.type = 'button';
    muteBtn.className = 'clip-card__mute-btn';
    muteBtn.dataset.testid = 'clip-mute-btn';
    muteBtn.setAttribute('aria-label', `Mute clip ${clip.rank}`);
    setMuteButtonIcon(muteBtn, false);

    controlsBar.append(scrubber, muteBtn);

    const restoreThumbToCard = (): void => {
      if (thumbWrap.parentElement !== card) {
        card.prepend(thumbWrap);
      }
      thumbWrap.classList.remove('is-preview-open', 'is-playing');
      card.classList.remove('is-preview-card');
      closePreviewBtn.hidden = true;
      if (activePreviewBackdrop) {
        activePreviewBackdrop.hidden = true;
      }
      if (activePreviewModal) {
        activePreviewModal.hidden = true;
      }
    };

    const closePreview = (): void => {
      if (videoEl && !videoEl.paused) {
        videoEl.pause();
      }
      restoreThumbToCard();
      if (activeCardVideo?.video === videoEl) {
        activeCardVideo = null;
      }
      if (activePreviewCloseFn === closePreview) {
        activePreviewCloseFn = null;
      }
      syncOtherPlayButtons(null);
      if (videoEl) {
        syncPlayerUi();
      }
    };

    closePreviewBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      closePreview();
    });

    const syncPlayerUi = (): void => {
      loaderEl.hidden = !isLoadingPreview;
      thumbWrap.classList.toggle('is-loading', isLoadingPreview);
      if (!videoEl) {
        playBtn.hidden = isLoadingPreview;
        playBtn.textContent = '▶';
        playBtn.dataset.state = isLoadingPreview ? 'loading' : 'idle';
        thumbWrap.classList.remove('is-playing', 'is-preview-open');
        closePreviewBtn.hidden = true;
        return;
      }
      playBtn.hidden = false;
      if (videoEl.ended) {
        playBtn.textContent = '↻';
        playBtn.dataset.state = 'ended';
        playBtn.setAttribute('aria-label', `Replay clip ${clip.rank}`);
        thumbWrap.classList.remove('is-playing');
        if (activeCardVideo?.video === videoEl) {
          activeCardVideo = null;
        }
        syncOtherPlayButtons(null);
      } else if (videoEl.paused) {
        playBtn.textContent = '▶';
        playBtn.dataset.state = 'paused';
        playBtn.setAttribute('aria-label', `Play clip ${clip.rank}`);
        thumbWrap.classList.remove('is-playing');
        if (activeCardVideo?.video === videoEl) {
          activeCardVideo = null;
        }
        syncOtherPlayButtons(null);
      } else {
        playBtn.textContent = '⏸';
        playBtn.dataset.state = 'playing';
        playBtn.setAttribute('aria-label', `Pause clip ${clip.rank}`);
        thumbWrap.classList.add('is-playing', 'is-preview-open');
        card.classList.add('is-preview-card');
        if (activePreviewModal && thumbWrap.parentElement !== activePreviewModal) {
          activePreviewModal.replaceChildren(thumbWrap);
          activePreviewModal.hidden = false;
        }
        closePreviewBtn.hidden = false;
        if (activePreviewBackdrop) {
          activePreviewBackdrop.hidden = false;
        }
        syncOtherPlayButtons(videoEl);
      }
      setMuteButtonIcon(muteBtn, videoEl.muted);
      muteBtn.setAttribute('aria-label', videoEl.muted ? `Unmute clip ${clip.rank}` : `Mute clip ${clip.rank}`);
    };

    const liveCaptionOverlay = document.createElement('div');
    liveCaptionOverlay.className = 'clip-card__caption-overlay';
    liveCaptionOverlay.hidden = true;

    let clipCaptionEvents: CaptionEventItem[] = [];
    let clipCaptionMeta: { fontFamily: string; rtl: boolean; cjk: boolean } | null = null;
    let eventsLoadedForKey: string | null = null;
    let activeEventsReqToken = 0;

    const getStyleSnapshot = (s: AppStoreState): { enabled: boolean; style: CaptionStyle; lang: string } => {
      const exp = s.settings?.export;
      const rawLang = s.analysis?.language || s.settings?.analysis.language;
      const lang = rawLang === null ? 'auto' : (rawLang || 'en');
      return {
        enabled: exp?.captions ?? true,
        style: exp?.caption_style ?? {
          font: '',
          size_ratio: 0.055,
          primary_color: '#FFFFFF',
          highlight_color: '#FFD400',
          outline_color: '#000000',
          outline: 3.0,
          position: 'bottom',
          margin_v_ratio: 0.08,
          words_per_line: 4,
          uppercase: true,
          highlight_active_word: true,
        },
        lang,
      };
    };

    const renderLiveCaptionFrame = (s: AppStoreState): void => {
      if (!videoEl) {
        liveCaptionOverlay.hidden = true;
        return;
      }
      const { enabled, style, lang } = getStyleSnapshot(s);
      if (!enabled) {
        liveCaptionOverlay.hidden = true;
        return;
      }
      liveCaptionOverlay.dataset.position = style.position || 'bottom';
      const isRtl = clipCaptionMeta?.rtl ?? (lang === 'ar' || lang === 'ur');
      const isCjk = clipCaptionMeta?.cjk ?? (lang === 'ja' || lang === 'zh' || lang === 'zh-tw' || lang === 'zh-cn');
      const fontFamily = style.font || clipCaptionMeta?.fontFamily || 'Noto Sans';
      liveCaptionOverlay.style.fontFamily = `'${fontFamily}', 'Noto Sans', sans-serif`;
      liveCaptionOverlay.dir = isRtl ? 'rtl' : 'ltr';
      const t = videoEl.currentTime;
      const ev = clipCaptionEvents.find((item) => t >= item.start && t <= item.end);
      if (!ev || ev.words.length === 0) {
        liveCaptionOverlay.hidden = true;
        liveCaptionOverlay.replaceChildren();
        return;
      }
      liveCaptionOverlay.hidden = false;
      liveCaptionOverlay.replaceChildren();
      ev.words.forEach((w, idx) => {
        const span = document.createElement('span');
        const txt = style.uppercase ? w.text.toUpperCase() : w.text;
        span.textContent = idx === ev.words.length - 1 || isCjk ? txt : `${txt} `;
        const isActive = style.highlight_active_word !== false && t >= w.start && t <= w.end;
        span.style.color = isActive ? (style.highlight_color || '#FFD400') : (style.primary_color || '#FFFFFF');
        liveCaptionOverlay.appendChild(span);
      });
    };

    const ensureCaptionEvents = async (s: AppStoreState, forceReload = false): Promise<void> => {
      const { style, lang } = getStyleSnapshot(s);
      const exp = s.settings?.export;
      const cacheKey = buildCaptionEventsCacheKey({
        videoPath: state.video?.path ?? '',
        clipId: clip.id,
        start: clip.start,
        end: clip.end,
        lang,
        style,
        aspect: exp?.aspect ?? '9:16 Vertical',
        fit: exp?.fit ?? 'Crop to fill',
        outputHeight: exp?.output_height ?? 0,
      });
      if (!forceReload && eventsLoadedForKey === cacheKey && clipCaptionEvents.length > 0) {
        renderLiveCaptionFrame(s);
        return;
      }
      const memCached = !forceReload ? clipCaptionEventsCache.get(cacheKey) : undefined;
      if (memCached) {
        clipCaptionEvents = memCached.events;
        clipCaptionMeta = {
          fontFamily: memCached.font_family || 'Noto Sans',
          rtl: Boolean(memCached.rtl),
          cjk: Boolean(memCached.cjk),
        };
        eventsLoadedForKey = cacheKey;
        renderLiveCaptionFrame(s);
        return;
      }
      const reqToken = ++activeEventsReqToken;
      try {
        const res = await client.captionsEvents({
          clip_id: clip.id,
          t0: clip.start,
          t1: clip.end,
          aspect: exp?.aspect ?? '9:16 Vertical',
          fit: exp?.fit ?? 'Crop to fill',
          output_height: exp?.output_height ?? 0,
          style,
        });
        if (reqToken !== activeEventsReqToken) {
          return;
        }
        clipCaptionEvents = res.events;
        clipCaptionMeta = {
          fontFamily: res.font_family || 'Noto Sans',
          rtl: Boolean(res.rtl),
          cjk: Boolean(res.cjk),
        };
        eventsLoadedForKey = cacheKey;
        clipCaptionEventsCache.set(cacheKey, res);
        renderLiveCaptionFrame(store.getState());
      } catch {
        // Ignore transient caption event fetch errors
      }
    };

    screenSyncFns.add((nextState, reloadEvents) => {
      const updatedClip = nextState.clips.find((c) => c.id === clip.id);
      if (updatedClip) {
        const { lead: nextLead, accent: nextAccent } = splitHookWords(updatedClip);
        hookEl.replaceChildren(buildHookMarkup(nextLead, nextAccent, 'clip-card__hook-accent'));
      }
      if (reloadEvents) {
        clipCaptionEvents = [];
        eventsLoadedForKey = null;
        if (videoEl) {
          void ensureCaptionEvents(nextState, true);
        } else {
          renderLiveCaptionFrame(nextState);
        }
      } else {
        renderLiveCaptionFrame(nextState);
      }
    });

    const mountVideo = (mediaPath: string, preloadMode: 'auto' | 'metadata' = 'auto'): HTMLVideoElement => {
      if (videoEl) return videoEl;
      const v = document.createElement('video');
      v.className = 'clip-card__video';
      v.src = toMediaUrl(mediaPath);
      v.playsInline = true;
      v.preload = preloadMode;
      v.addEventListener('error', () => {
        // Fallback if cached preview file was deleted or corrupted
        clipPreviewCache.delete(previewKey);
        if (videoEl === v) {
          v.remove();
          videoEl = null;
          syncPlayerUi();
        }
      });
      v.addEventListener('timeupdate', () => {
        if (v.duration > 0 && Number.isFinite(v.duration)) {
          scrubber.value = String((v.currentTime / v.duration) * 100);
        }
        renderLiveCaptionFrame(store.getState());
      });
      v.addEventListener('ended', () => {
        syncPlayerUi();
      });
      v.addEventListener('pause', () => {
        syncPlayerUi();
      });
      v.addEventListener('play', () => {
        pauseActiveCardVideo(v);
        activeCardVideo = {
          video: v,
          syncUi: () => {
            restoreThumbToCard();
            syncPlayerUi();
          },
        };
        activePreviewCloseFn = closePreview;
        thumbOverlay.hidden = true;
        controlsBar.hidden = false;
        void ensureCaptionEvents(store.getState());
        syncPlayerUi();
      });
      thumbWrap.prepend(v);
      videoEl = v;
      void ensureCaptionEvents(store.getState());
      return v;
    };

    const cardPreloadMode: 'auto' | 'metadata' = cardIdx < 4 ? 'auto' : 'metadata';
    const alreadyReadyPrev = clipPreviewCache.get(previewKey);
    if (alreadyReadyPrev) {
      mountVideo(alreadyReadyPrev, cardPreloadMode);
    } else {
      clipPreviewListeners.set(previewKey, (readyPath) => {
        if (card.isConnected && !videoEl) {
          mountVideo(readyPath, cardPreloadMode);
        }
      });
    }
    card.addEventListener('pointerenter', () => {
      if (videoEl && videoEl.preload !== 'auto') {
        videoEl.preload = 'auto';
      }
    });

    const togglePlayback = async (): Promise<void> => {
      if (isLoadingPreview) return;
      if (videoEl) {
        if (videoEl.ended) {
          videoEl.currentTime = 0;
          await videoEl.play().catch(() => undefined);
        } else if (videoEl.paused) {
          await videoEl.play().catch(() => undefined);
        } else {
          videoEl.pause();
        }
        syncPlayerUi();
        return;
      }

      const cachedPrev = clipPreviewCache.get(previewKey);
      if (cachedPrev) {
        const v = mountVideo(cachedPrev);
        await v.play().catch(() => undefined);
        syncPlayerUi();
        return;
      }

      const srcVideo = store.getState().video;
      if (!srcVideo) return;
      isLoadingPreview = true;
      const loaderTimer = window.setTimeout(() => {
        if (isLoadingPreview) {
          syncPlayerUi();
        }
      }, 120);
      try {
        const res = await client.previewClip(srcVideo.path, clip.start, clip.end, 480);
        clipPreviewCache.set(previewKey, res.path);
        const v = mountVideo(res.path);
        await v.play().catch(() => undefined);
      } catch (err) {
        showError(toasts, err, { context: 'preview' });
      } finally {
        window.clearTimeout(loaderTimer);
        isLoadingPreview = false;
        syncPlayerUi();
      }
    };

    playBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      void togglePlayback();
    });

    scrubber.addEventListener('input', (e) => {
      e.stopPropagation();
      if (videoEl && videoEl.duration > 0 && Number.isFinite(videoEl.duration)) {
        videoEl.currentTime = (Number(scrubber.value) / 100) * videoEl.duration;
      }
    });
    scrubber.addEventListener('click', (e) => e.stopPropagation());

    muteBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      if (videoEl) {
        videoEl.muted = !videoEl.muted;
        syncPlayerUi();
      }
    });

    thumbWrap.addEventListener('keydown', (e) => {
      if (e.code === 'Space' || e.key === ' ') {
        e.preventDefault();
        void togglePlayback();
      }
    });

    thumbWrap.append(liveCaptionOverlay, playBtn, loaderEl, closePreviewBtn, controlsBar);

    // Right column: duration, badge, checkbox, Trim
    const meta = document.createElement('div');
    meta.className = 'clip-card__meta';

    const dur = document.createElement('div');
    dur.className = 'clip-card__duration';
    dur.textContent = fmtDuration(clip.end - clip.start);

    const badge = createBadge(clip.final_score >= 70 ? 'great' : 'good');

    const cb = createCheckbox({
      checked: clip.approved,
      ariaLabel: `Select clip ${clip.rank} for export`,
      onChange: (checked) => {
        const nextClips = store.getState().clips.map((c) =>
          c.id === clip.id ? { ...c, approved: checked } : c,
        );
        store.update({ clips: nextClips });
        void client.clipsUpdate(nextClips).catch(() => undefined);
      },
    });
    cb.el.disabled = isExporting;

    const actionsRow = document.createElement('div');
    actionsRow.className = 'clip-card__actions';

    const trimBtn = document.createElement('button');
    trimBtn.type = 'button';
    trimBtn.className = 'clip-card__trim';
    trimBtn.textContent = 'Trim';
    trimBtn.disabled = isExporting;
    trimBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const v = store.getState().video;
      if (v) {
        openTrimModal(clip, v, toasts);
      }
    });

    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'clip-card__delete';
    deleteBtn.setAttribute('aria-label', `Delete clip ${clip.rank}`);
    deleteBtn.textContent = 'Delete';
    deleteBtn.disabled = isExporting;
    deleteBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      openConfirmModal({
        title: 'Delete clip?',
        message: `Are you sure you want to delete Clip ${clip.rank}? You can undo this right after deleting.`,
        confirmLabel: 'Delete',
        cancelLabel: 'Keep',
        onConfirm: () => {
          void client.clipsRemove([clip.id]).then((res) => {
            store.update({ clips: res.clips, removedClips: res.removed_clips });
            toasts.show(`Clip ${clip.rank} deleted`, 'info', 5000, {
              label: 'Undo',
              onClick: () => {
                void client.clipsRestore([clip.id]).then((restored) => {
                  store.update({ clips: restored.clips, removedClips: restored.removed_clips });
                }).catch(() => undefined);
              },
            });
          }).catch((err) => {
            showError(toasts, err, { context: 'clips' });
          });
        },
      });
    });

    actionsRow.append(trimBtn, deleteBtn);
    meta.append(dur, badge, cb.el, actionsRow);
    card.append(thumbWrap, meta);

    grid.appendChild(card);
  });

  if (filteredClips.length > visibleClips.length) {
    const remaining = filteredClips.length - visibleClips.length;
    const pagerRow = document.createElement('div');
    pagerRow.style.display = 'flex';
    pagerRow.style.justifyContent = 'center';
    pagerRow.style.gap = '10px';
    pagerRow.style.marginTop = '12px';

    const moreBtn = createButton({
      label: `Show more (${Math.min(CLIPS_PAGE_SIZE, remaining)} of ${remaining} remaining)`,
      variant: 'ghost',
      onClick: () => {
        clipVisibleLimit += CLIPS_PAGE_SIZE;
        renderExportScreen(container, store.getState(), toasts);
      },
    });
    const allBtn = createButton({
      label: `Show all (${filteredClips.length})`,
      variant: 'ghost',
      onClick: () => {
        clipVisibleLimit = filteredClips.length;
        renderExportScreen(container, store.getState(), toasts);
      },
    });
    pagerRow.append(moreBtn.el, allBtn.el);
    grid.appendChild(pagerRow);
  }

  if (clips.length === 0) {
    const emptyState = document.createElement('div');
    emptyState.className = 'export-empty';

    const emptyTitle = document.createElement('p');
    emptyTitle.className = 'export-empty__title';
    emptyTitle.textContent = 'No clips left in export list';

    const emptyHint = document.createElement('p');
    emptyHint.className = 'export-empty__hint';
    emptyHint.textContent = state.removedClips.length > 0
      ? 'Restore deleted clips or go back to Add video to start over.'
      : 'Go back to Add video to analyze another clip.';
    emptyState.append(emptyTitle, emptyHint);

    if (state.removedClips.length > 0) {
      const restoreAllBtn = createButton({
        label: `Restore ${plural(state.removedClips.length, 'deleted clip')}`,
        variant: 'ghost',
        id: 'btn-export-restore-all',
        disabled: isExporting,
        onClick: () => {
          const ids = store.getState().removedClips.map((c) => c.id);
          if (ids.length === 0) return;
          void client.clipsRestore(ids).then((restored) => {
            store.update({ clips: restored.clips, removedClips: restored.removed_clips });
            toasts.show(`Restored ${plural(ids.length, 'clip')}`, 'ok');
          }).catch((err) => {
            showError(toasts, err, { context: 'clips' });
          });
        },
      });
      emptyState.appendChild(restoreAllBtn.el);
    }

    left.append(heading, subtitleRow, selectBar, emptyState);
  } else {
    left.append(heading, subtitleRow, selectBar, grid);
  }

  body.append(left);

  // Bottom action bar (UI_SPEC.md section 6.4)
  const footer = document.createElement('footer');
  footer.className = 'export-footer';
  const footerInner = document.createElement('div');
  footerInner.className = 'export-footer__inner';

  let isPreparingExport = false;
  const exportBtn = createButton({
    label: isExporting ? `Exporting… ${exportPct}%` : `Export ${plural(selectedCount, 'clip')}`,
    variant: 'export',
    id: 'btn-export-download',
    disabled: selectedCount === 0 || isExporting,
    onClick: () => {
      if (isPreparingExport) return;
      void (async () => {
        await flushCaptionStyleSave();
        const curState = store.getState();
        const curSettings = curState.settings;
        if (!curSettings) return;

        isPreparingExport = true;
        exportBtn.setDisabled(true);
        const restoreBtn = (): void => {
          isPreparingExport = false;
          const s = store.getState();
          const stillExporting = s.activeTask?.kind === 'export';
          const count = s.clips.filter((c) => c.approved).length;
          exportBtn.setDisabled(count === 0 || stillExporting);
        };

        try {
          const normalizedBase = filenameInput.value.trim() || 'Clip';
          if (normalizedBase !== filenameInput.value) {
            filenameInput.value = normalizedBase;
          }
          const naming = { ...curState.uiPrefs.naming, base_name: normalizedBase };
          if (naming.base_name !== curState.uiPrefs.naming.base_name) {
            store.update({ uiPrefs: { ...curState.uiPrefs, naming } });
          }

          const outDir = await chooseExportDir(curState);
          if (!outDir) {
            toasts.show('Choose a folder to save your clips', 'info');
            restoreBtn();
            return;
          }

          const nextSettings = structuredClone(curSettings);
          nextSettings.export.output_dir = outDir;
          store.setSettings(nextSettings);
          void client.setSettings(nextSettings).catch(() => undefined);

          const runExport = async (conflictMode: 'keep_both' | 'skip' | 'replace'): Promise<void> => {
            isPreparingExport = false;
            store.update({
              results: [],
              activeTask: {
                kind: 'export',
                stage: 'export',
                fraction: 0,
                message: 'Exporting clips…',
                eta_s: null,
              },
            });

            try {
              await client.exportStart(nextSettings.export, {
                naming,
                conflict_mode: conflictMode,
              });
            } catch (err) {
              store.update({ activeTask: null });
              showError(toasts, err, { context: 'export' });
            }
          };

          try {
            const preflight = await client.exportPreflight(nextSettings.export, naming);
            const existing = preflight.items.filter((item) => item.exists);
            if (existing.length > 0) {
              openConflictModal({
                title: existing.length === 1 ? 'Clip already exists' : 'Some clips already exist',
                message: 'These files already exist in your export folder. How would you like to proceed?',
                filenames: existing.map((item) => item.filename),
                allowSkip: true,
                onResolve: (choice) => {
                  if (choice !== 'cancel') {
                    void runExport(choice);
                  } else {
                    restoreBtn();
                  }
                },
              });
              return;
            }
          } catch {
            // If preflight fails unexpectedly, proceed with safe keep_both
          }

          await runExport('keep_both');
        } catch (err) {
          showError(toasts, err, { context: 'export' });
          restoreBtn();
        }
      })();
    },
  });
  if (isExporting) {
    exportBtn.el.setAttribute('aria-busy', 'true');
  }

  const statusSlot = document.createElement('div');
  statusSlot.className = 'export-status';
  const okResults = state.results.filter((r) => r.ok && r.mode !== 'skipped');
  const skippedResults = state.results.filter((r) => r.ok && r.mode === 'skipped');
  const failedResults = state.results.filter((r) => !r.ok);
  const folderName = state.settings?.export.output_dir?.split(/[/\\]/).filter(Boolean).pop();

  if (!isExporting && okResults.length > 0) {
    const checkIcon = document.createElement('span');
    checkIcon.innerHTML = `
      <svg width="28" height="28" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
        <circle cx="14" cy="14" r="12.5" stroke="var(--ok)" stroke-width="2"/>
        <path d="M8.5 14.5L12.2 18L19.5 10.5" stroke="var(--ok)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
    `;
    const statusText = document.createElement('span');
    const baseText = folderName ? `Saved to "${folderName}"` : 'Clips exported';
    statusText.textContent = failedResults.length > 0
      ? `${baseText} (${failedResults.length} failed)`
      : baseText;

    const revealBtn = document.createElement('button');
    revealBtn.type = 'button';
    revealBtn.className = 'export-status__reveal';
    revealBtn.textContent = 'Open folder';
    revealBtn.addEventListener('click', () => {
      const firstPath = okResults[0]?.path;
      if (firstPath) {
        void client.api().revealInFolder(firstPath);
      } else if (state.settings?.export.output_dir) {
        void client.api().openPath(state.settings.export.output_dir);
      }
    });

    statusSlot.append(checkIcon, statusText, revealBtn);
  } else if (!isExporting && failedResults.length > 0) {
    const failText = document.createElement('span');
    failText.className = 'export-status--danger';
    failText.textContent = `Export failed (${plural(failedResults.length, 'clip')})`;
    statusSlot.appendChild(failText);
  } else if (!isExporting && skippedResults.length > 0) {
    const skipText = document.createElement('span');
    skipText.className = 'export-status--warn';
    skipText.textContent = 'Skipped existing files';
    const revealBtn = document.createElement('button');
    revealBtn.type = 'button';
    revealBtn.className = 'export-status__reveal';
    revealBtn.textContent = 'Open folder';
    revealBtn.addEventListener('click', () => {
      if (state.settings?.export.output_dir) {
        void client.api().openPath(state.settings.export.output_dir);
      }
    });
    statusSlot.append(skipText, revealBtn);
  } else {
    statusSlot.hidden = true;
  }

  const filenameGroup = document.createElement('div');
  filenameGroup.className = 'export-filename-group';

  const filenameLabel = document.createElement('label');
  filenameLabel.className = 'export-filename-label';
  filenameLabel.htmlFor = 'export-filename-input';
  filenameLabel.textContent = 'File name';

  const filenameInput = document.createElement('input');
  filenameInput.type = 'text';
  filenameInput.id = 'export-filename-input';
  filenameInput.className = 'vvc-input export-filename-input';
  filenameInput.placeholder = 'Clip';
  filenameInput.value = state.uiPrefs.naming.base_name;
  filenameInput.disabled = isExporting;
  filenameInput.setAttribute('aria-label', 'Export file name');
  filenameInput.addEventListener('input', () => {
    const cur = store.getState();
    store.update({
      uiPrefs: {
        ...cur.uiPrefs,
        naming: {
          ...cur.uiPrefs.naming,
          base_name: filenameInput.value,
        },
      },
    });
  });
  filenameInput.addEventListener('blur', () => {
    const trimmed = filenameInput.value.trim() || 'Clip';
    if (trimmed !== filenameInput.value) {
      filenameInput.value = trimmed;
      const cur = store.getState();
      store.update({
        uiPrefs: {
          ...cur.uiPrefs,
          naming: {
            ...cur.uiPrefs.naming,
            base_name: trimmed,
          },
        },
      });
    }
  });

  filenameGroup.append(filenameLabel, filenameInput);

  const sourcePath = state.video?.path;
  if (sourcePath) {
    const fileBase = sourcePath.split(/[/\\]/).pop() ?? '';
    const dotIdx = fileBase.lastIndexOf('.');
    const sourceStem = (dotIdx > 0 ? fileBase.slice(0, dotIdx) : fileBase).trim();
    if (sourceStem) {
      const useVideoNameBtn = document.createElement('button');
      useVideoNameBtn.type = 'button';
      useVideoNameBtn.className = 'export-status__reveal';
      useVideoNameBtn.textContent = 'Use video name';
      useVideoNameBtn.title = `Use "${sourceStem}"`;
      useVideoNameBtn.disabled = isExporting;
      useVideoNameBtn.addEventListener('click', () => {
        filenameInput.value = sourceStem;
        const cur = store.getState();
        store.update({
          uiPrefs: {
            ...cur.uiPrefs,
            naming: {
              ...cur.uiPrefs.naming,
              base_name: sourceStem,
            },
          },
        });
      });
      filenameGroup.appendChild(useVideoNameBtn);
    }
  }

  const footerActions = document.createElement('div');
  footerActions.className = 'export-footer__actions';
  footerActions.append(exportBtn.el);

  if (isExporting) {
    const cancelExportBtn = createButton({
      label: 'Cancel',
      variant: 'ghost',
      id: 'btn-export-cancel',
      onClick: () => {
        cancelExportBtn.setDisabled(true);
        void client.exportCancel().catch(() => {
          cancelExportBtn.setDisabled(false);
        });
      },
    });
    footerActions.append(cancelExportBtn.el);
  }

  footerActions.append(filenameGroup);

  footerInner.append(footerActions, statusSlot);
  footer.appendChild(footerInner);

  screen.append(body, footer);
  pauseActiveCardVideo();
  container.querySelectorAll<HTMLVideoElement>('video').forEach((v) => {
    v.pause();
    v.removeAttribute('src');
    v.load();
  });
  container.replaceChildren(screen);
  if (prevLeftScroll > 0) {
    const nextLeft = container.querySelector<HTMLElement>('.export-left');
    if (nextLeft) {
      nextLeft.scrollTop = prevLeftScroll;
    }
  }
}
