import { client, toMediaUrl } from '../api/client';
import type { DownloadProgressPayload, StreamInfoSummary } from '../api/types';
import { store, type AppStoreState } from '../state/store';
import { createButton, createModal, createProgressBar, openConfirmModal, openConflictModal, type ModalHandle, type ProgressBarHandle, type ToastManager } from '../ui';
import { probeAndLoadVideo } from './sourceScreen';
import { formatError } from '../utils/errors';

let activeModal: ModalHandle | null = null;
let modalContainer: HTMLDivElement | null = null;
let activeProgressBar: ProgressBarHandle | null = null;
let activeProgressStageEl: HTMLSpanElement | null = null;
let activeProgressPctEl: HTMLSpanElement | null = null;
let activeProgressMetaEl: HTMLDivElement | null = null;
let lastRenderedFetchKey = '';
let maxDlPct = 0;
let selectedCap: number | null = null;
let selectedMode: 'auto' | 'copy' = 'auto';

function fmtBytesMb(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function fmtSpeed(bps: number): string {
  const mbps = bps / (1024 * 1024);
  if (mbps >= 1) return `${mbps.toFixed(1)} MB/s`;
  return `${Math.round(bps / 1024)} KB/s`;
}

function fmtEta(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  if (s < 60) return `${s}s left`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}m ${rem}s left`;
}

function formatStageLabel(stage: string | undefined): string {
  if (!stage || stage === 'starting') return 'Preparing download…';
  if (stage === 'video') return 'Downloading video…';
  if (stage === 'audio') return 'Downloading audio…';
  if (stage === 'merging' || stage === 'postprocess') return 'Merging video & audio…';
  if (stage === 'convert') return 'Finalizing video…';
  if (stage === 'verify') return 'Verifying output…';
  return 'Downloading…';
}

function formatProgressMeta(p: DownloadProgressPayload | null | undefined): string {
  if (!p) return 'Connecting to source…';
  if (p.stage === 'merging' || p.stage === 'postprocess') return 'Combining video and original audio…';
  if (p.stage === 'convert') return 'Preparing high-quality .mov container…';
  if (p.stage === 'verify') return 'Checking saved file…';
  const parts: string[] = [];
  if (p.downloaded_bytes > 0) {
    parts.push(
      p.total_bytes && p.total_bytes > 0
        ? `${fmtBytesMb(p.downloaded_bytes)} / ${fmtBytesMb(p.total_bytes)}`
        : fmtBytesMb(p.downloaded_bytes),
    );
  }
  if (p.speed_bps && p.speed_bps > 0) {
    parts.push(fmtSpeed(p.speed_bps));
  }
  if (p.eta_s !== null && p.eta_s !== undefined && p.eta_s > 0) {
    parts.push(fmtEta(p.eta_s));
  }
  return parts.length > 0 ? parts.join(' · ') : 'Downloading…';
}

function fmtDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, '0')}`;
}

export function sanitizeFileStemClient(name: string): string {
  const noCtrl = Array.from(name || '')
    .filter((ch) => {
      const code = ch.charCodeAt(0);
      return code >= 32 && code !== 127;
    })
    .join('');
  return noCtrl
    .replace(/[<>:"/\\|?*]/g, '_')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 120);
}

async function ensureDefaultDownloadFolder(): Promise<string> {
  const cur = store.getState().download.folder;
  if (cur) {
    return cur;
  }
  let fallback = '';
  try {
    const paths = await client.api().appPaths();
    fallback = paths.videos || paths.home || '';
  } catch {
    fallback = '';
  }
  if (fallback) {
    store.updateDownload({ folder: fallback, folderExists: true, folderWritable: true });
  }
  return fallback;
}

const QUALITY_TIERS: ReadonlyArray<{ cap: number; label: string; minH: number; maxH: number }> = [
  { cap: 2160, label: '4K (2160p)', minH: 1800, maxH: 2600 },
  { cap: 1440, label: '2K (1440p)', minH: 1250, maxH: 1799 },
  { cap: 1080, label: 'Full HD (1080p)', minH: 950, maxH: 1249 },
  { cap: 720, label: 'HD (720p)', minH: 620, maxH: 949 },
  { cap: 480, label: 'SD (480p)', minH: 410, maxH: 619 },
  { cap: 360, label: 'Low (360p)', minH: 280, maxH: 409 },
];

interface QualityOption {
  label: string;
  cap: number | null;
  mode: 'auto' | 'copy';
  disabled: boolean;
}

function getQualityOptions(summary: StreamInfoSummary): QualityOption[] {
  const streams = summary.available
    .filter(([h]) => h > 0)
    .map(([h, fps]) => ({ h, fps: Math.round(fps || 0) }));

  const fallbackMax = summary.max_height > 0 ? summary.max_height : 0;

  const tierOptions: QualityOption[] = QUALITY_TIERS.map((tier) => {
    const matches = streams.filter((s) => s.h >= tier.minH && s.h <= tier.maxH);
    const bestFps = matches.reduce((acc, s) => Math.max(acc, s.fps), 0);
    const supported = streams.length > 0 ? matches.length > 0 : fallbackMax >= tier.minH;

    if (!supported) {
      return {
        label: `${tier.label} — Not available`,
        cap: tier.cap,
        mode: 'auto',
        disabled: true,
      };
    }

    const fpsTag = bestFps >= 45 ? ` · ${bestFps}fps` : '';
    return {
      label: `${tier.label}${fpsTag}`,
      cap: tier.cap,
      mode: 'auto',
      disabled: false,
    };
  });

  if (tierOptions.some((o) => !o.disabled)) {
    return tierOptions;
  }

  // Fallback for very low-res videos (<280p) or streams without height metadata
  const maxStreamH = streams.reduce((acc, s) => Math.max(acc, s.h), fallbackMax);
  if (maxStreamH > 0) {
    return [{ label: `${maxStreamH}p`, cap: maxStreamH, mode: 'auto', disabled: false }, ...tierOptions];
  }
  return [{ label: 'Best available', cap: null, mode: 'auto', disabled: false }, ...tierOptions];
}

function pickDefaultCap(options: QualityOption[]): number | null {
  const firstEnabled = options.find((o) => !o.disabled);
  return firstEnabled ? firstEnabled.cap : null;
}

function renderModalBody(state: AppStoreState, toasts: ToastManager): void {
  if (!modalContainer) return;
  const dl = state.download;
  const isDownloading = state.activeTask?.kind === 'download';
  const isCompleted = dl.result !== null && !isDownloading && !dl.error;
  const isLocked = isDownloading || isCompleted;

  // Update active download progress bar in-place so CSS width transition & sweep animation stay smooth
  const rawFrac = Math.max(dl.progress?.fraction ?? 0, isDownloading ? (state.activeTask?.fraction ?? 0) : 0);
  const rawPct = Math.max(0, Math.min(100, Math.round(rawFrac * 100)));
  if (isDownloading) {
    maxDlPct = Math.max(maxDlPct, rawPct);
  } else {
    maxDlPct = 0;
  }
  const pct = maxDlPct;
  const renderKey = `${dl.fetchState}:${dl.summary?.url ?? ''}:${dl.summary?.thumbnail_path ?? ''}:${dl.folder ?? ''}:${dl.error?.message ?? ''}:${isDownloading}:${isCompleted}`;

  if (
    isDownloading &&
    renderKey === lastRenderedFetchKey &&
    activeProgressBar &&
    activeProgressBar.el.isConnected
  ) {
    activeProgressBar.setProgress(pct);
    if (activeProgressStageEl) {
      activeProgressStageEl.textContent = formatStageLabel(dl.progress?.stage ?? state.activeTask?.stage);
    }
    if (activeProgressPctEl) {
      activeProgressPctEl.textContent = `${pct}%`;
    }
    if (activeProgressMetaEl) {
      activeProgressMetaEl.textContent = formatProgressMeta(dl.progress);
    }
    return;
  }

  lastRenderedFetchKey = renderKey;
  activeProgressBar = null;
  activeProgressStageEl = null;
  activeProgressPctEl = null;
  activeProgressMetaEl = null;
  modalContainer.replaceChildren();

  if (dl.fetchState === 'fetching' && !dl.summary) {
    const loading = document.createElement('div');
    loading.className = 'dl-fetching';
    const spinner = document.createElement('span');
    spinner.className = 'dl-spinner';
    spinner.setAttribute('aria-hidden', 'true');
    const textWrap = document.createElement('div');
    textWrap.className = 'dl-fetching__text';
    const title = document.createElement('span');
    title.className = 'dl-fetching__title';
    title.textContent = 'Fetching video details…';
    const sub = document.createElement('span');
    sub.className = 'dl-fetching__sub';
    sub.textContent = 'Checking available qualities and duration';
    textWrap.append(title, sub);
    loading.append(spinner, textWrap);
    modalContainer.appendChild(loading);
    return;
  }

  if (dl.error) {
    const errBox = document.createElement('div');
    errBox.className = 'dl-error-box';
    const msg = document.createElement('span');
    msg.textContent = dl.error.message || 'Could not fetch or download video.';
    const retryBtn = createButton({
      label: 'Retry',
      variant: 'ghost',
      onClick: () => {
        void triggerDownloadFetch(dl.url, toasts);
      },
    });
    errBox.append(msg, retryBtn.el);
    modalContainer.appendChild(errBox);
  }

  if (dl.summary) {
    const s = dl.summary;
    const infoRow = document.createElement('div');
    infoRow.className = 'dl-info-row';

    if (s.thumbnail_path) {
      const img = document.createElement('img');
      img.className = 'dl-info-row__thumb';
      img.src = toMediaUrl(s.thumbnail_path);
      img.alt = s.title;
      infoRow.appendChild(img);
    } else {
      const ph = document.createElement('div');
      ph.className = 'dl-info-row__thumb';
      infoRow.appendChild(ph);
    }

    const meta = document.createElement('div');
    meta.className = 'dl-info-row__meta';
    const title = document.createElement('div');
    title.className = 'dl-info-row__title';
    title.textContent = s.title || 'Untitled video';
    const sub = document.createElement('div');
    sub.className = 'dl-info-row__sub';
    const parts = [s.channel || s.site, s.duration > 0 ? fmtDuration(s.duration) : ''].filter(Boolean);
    sub.textContent = parts.join(' · ');
    meta.append(title, sub);
    infoRow.appendChild(meta);
    modalContainer.appendChild(infoRow);

    // Quality dropdown
    const options = getQualityOptions(s);
    const selectedStillValid = options.some((o) => !o.disabled && o.cap === selectedCap);
    if (!selectedStillValid) {
      selectedCap = pickDefaultCap(options);
    }
    const qualField = document.createElement('div');
    qualField.className = 'vvc-field';
    const qualLabel = document.createElement('label');
    qualLabel.className = 'vvc-field__label';
    qualLabel.htmlFor = 'dl-quality-select';
    qualLabel.textContent = 'Quality';
    const qualSelect = document.createElement('select');
    qualSelect.id = 'dl-quality-select';
    qualSelect.className = 'vvc-select';
    qualSelect.disabled = isLocked;
    options.forEach((opt) => {
      const o = document.createElement('option');
      o.value = opt.cap === null ? '' : String(opt.cap);
      o.textContent = opt.label;
      o.disabled = opt.disabled;
      if (!opt.disabled && opt.cap === selectedCap) {
        o.selected = true;
      }
      qualSelect.appendChild(o);
    });
    qualSelect.addEventListener('change', () => {
      selectedCap = qualSelect.value ? Number(qualSelect.value) : null;
      store.updateDownload({ cap: selectedCap, formatMode: selectedMode });
    });
    qualField.append(qualLabel, qualSelect);
    modalContainer.appendChild(qualField);
  }

  // Save location
  const folderField = document.createElement('div');
  folderField.className = 'vvc-field';
  const folderLabel = document.createElement('span');
  folderLabel.className = 'vvc-field__label';
  folderLabel.textContent = 'Save location';

  const folderRow = document.createElement('div');
  folderRow.className = 'dl-folder-row';
  const folderPath = document.createElement('div');
  folderPath.className = 'dl-folder-row__path';
  folderPath.textContent = dl.folder || 'Default Videos folder';
  folderPath.title = dl.folder || '';

  const changeBtn = createButton({
    label: 'Change',
    variant: 'ghost',
    disabled: isLocked,
    onClick: () => {
      void (async () => {
        const picked = await client.api().chooseFolderDialog(dl.folder ?? undefined);
        if (picked) {
          store.updateDownload({ folder: picked, folderExists: true, folderWritable: true });
        }
      })();
    },
  });

  folderRow.append(folderPath, changeBtn.el);
  folderField.append(folderLabel, folderRow);
  modalContainer.appendChild(folderField);

  // Download progress
  if (isDownloading) {
    const card = document.createElement('div');
    card.className = 'dl-progress-card';
    card.setAttribute('aria-live', 'polite');

    const head = document.createElement('div');
    head.className = 'dl-progress-card__head';

    const stageWrap = document.createElement('span');
    stageWrap.className = 'dl-progress-card__stage';
    const dot = document.createElement('span');
    dot.className = 'dl-progress-card__dot';
    dot.setAttribute('aria-hidden', 'true');
    const stageText = document.createElement('span');
    stageText.textContent = formatStageLabel(dl.progress?.stage);
    stageWrap.append(dot, stageText);

    const pctEl = document.createElement('span');
    pctEl.className = 'dl-progress-card__pct';
    pctEl.textContent = `${pct}%`;

    head.append(stageWrap, pctEl);

    const bar = createProgressBar(pct);
    bar.el.style.width = '100%';

    const metaEl = document.createElement('div');
    metaEl.className = 'dl-progress-card__meta';
    metaEl.textContent = formatProgressMeta(dl.progress);

    card.append(head, bar.el, metaEl);
    modalContainer.appendChild(card);

    activeProgressBar = bar;
    activeProgressStageEl = stageText;
    activeProgressPctEl = pctEl;
    activeProgressMetaEl = metaEl;
  } else if (isCompleted && dl.result) {
    const doneCard = document.createElement('div');
    doneCard.className = 'dl-done-card';
    doneCard.dataset.testid = 'dl-completed-card';

    const tick = document.createElement('div');
    tick.className = 'dl-done-card__tick';
    tick.dataset.testid = 'dl-done-tick';
    tick.setAttribute('aria-hidden', 'true');
    tick.innerHTML = `
      <svg width="42" height="42" viewBox="0 0 42 42" fill="none" xmlns="http://www.w3.org/2000/svg">
        <circle cx="21" cy="21" r="19" stroke="var(--select-blue)" stroke-width="2.5" fill="rgba(78, 168, 222, 0.14)"/>
        <path d="M12.5 21.5L18.2 27.2L29.5 15.8" stroke="var(--select-blue)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
    `;

    const doneTitle = document.createElement('div');
    doneTitle.className = 'dl-done-card__title';
    doneTitle.textContent = 'Video downloaded';

    const fileName = dl.result.path.split(/[/\\]/).pop() ?? dl.result.path;
    const doneSub = document.createElement('div');
    doneSub.className = 'dl-done-card__sub';
    doneSub.textContent = fileName;
    doneSub.title = dl.result.path;

    doneCard.append(tick, doneTitle, doneSub);
    modalContainer.appendChild(doneCard);
  }
}

export async function triggerDownloadFetch(urlOverride?: string, toasts?: ToastManager): Promise<void> {
  const dl = store.getState().download;
  const targetUrl = (urlOverride ?? dl.url).trim();
  if (!/^https?:\/\/\S+$/i.test(targetUrl)) {
    store.updateDownload({
      fetchState: 'error',
      error: { code: 'invalid_url', message: 'Enter a valid http:// or https:// video link.', hint: '', action: 'focus_url' },
    });
    toasts?.show('Enter a valid http:// or https:// video link.', 'warn');
    return;
  }

  selectedCap = null;
  store.updateDownload({
    url: targetUrl,
    fetchState: 'fetching',
    summary: null,
    error: null,
    result: null,
    progress: null,
  });

  try {
    await client.downloadFetch(targetUrl, null);
  } catch (err) {
    const formatted = formatError(err, 'download');
    store.updateDownload({
      fetchState: 'error',
      error: {
        code: formatted.code,
        message: formatted.userMessage,
        hint: formatted.userHint,
        action: formatted.retryable ? 'retry' : 'none',
      },
    });
  }
}

export async function openDownloadModal(url: string, toasts: ToastManager): Promise<void> {
  selectedCap = null;
  await ensureDefaultDownloadFolder();

  if (activeModal) {
    activeModal.close();
    activeModal = null;
  }

  modalContainer = document.createElement('div');
  modalContainer.className = 'vvc-modal__body';

  const footer = document.createElement('div');
  footer.className = 'vvc-modal__footer';

  const cancelBtn = createButton({
    label: 'Cancel',
    variant: 'ghost',
    onClick: () => {
      const st = store.getState();
      const isDownloading = st.activeTask?.kind === 'download';
      const isFetching = st.activeTask?.kind === 'download_fetch';
      const hasPreview = st.download.summary !== null;

      if (!isDownloading && !isFetching && !hasPreview) {
        activeModal?.close();
        return;
      }

      openConfirmModal({
        title: isDownloading ? 'Cancel download?' : 'Cancel video download?',
        message: isDownloading
          ? 'Your video download is currently in progress. Are you sure you want to cancel and discard it?'
          : 'Are you sure you want to cancel? This video will not be downloaded.',
        confirmLabel: isDownloading ? 'Yes, cancel download' : 'Yes, cancel',
        cancelLabel: isDownloading ? 'Keep downloading' : 'Go back',
        variant: 'danger',
        onConfirm: () => {
          if (isDownloading || isFetching) {
            void client.downloadCancel();
          }
          activeModal?.close();
        },
      });
    },
  });

  const startDownload = (conflictPolicy: 'keep_both' | 'replace'): void => {
    const s = store.getState();
    const dl = s.download;
    if (!dl.summary || !dl.folder) return;
    store.updateDownload({ error: null, progress: { stage: 'starting', fraction: 0, downloaded_bytes: 0, total_bytes: null, speed_bps: null, eta_s: null } });
    void client.downloadStart({
      url: dl.url,
      folder: dl.folder,
      file_stem: sanitizeFileStemClient(dl.summary.title || 'video'),
      mode: selectedMode,
      profile: 3,
      cap: selectedCap,
      speed: 'fast',
      conflict_policy: conflictPolicy,
      add_height_to_name: false,
    }).catch((err) => {
      const formatted = formatError(err, 'download');
      store.updateDownload({
        error: {
          code: formatted.code,
          message: formatted.userMessage,
          hint: formatted.userHint,
          action: formatted.retryable ? 'retry' : 'none',
        },
      });
    });
  };

  const downloadBtn = createButton({
    label: 'Download',
    variant: 'sm',
    disabled: true,
    onClick: () => {
      void (async () => {
        const s = store.getState();
        const dl = s.download;
        if (!dl.summary || !dl.folder) return;
        const stem = sanitizeFileStemClient(dl.summary.title || 'video');
        try {
          const preflight = await client.downloadPreflight({
            url: dl.url,
            folder: dl.folder,
            stem,
            mode: selectedMode,
            cap: selectedCap,
            add_height_to_name: false,
          });
          if (!preflight.ok) {
            toasts.show(preflight.message || 'Could not prepare download.', 'warn');
            return;
          }
          if (preflight.exists) {
            openConflictModal({
              title: 'Video already exists',
              message: 'A file with this name is already in your save folder. Would you like to keep both or replace the existing file?',
              filenames: [preflight.filename || `${stem}.mov`],
              onResolve: (choice) => {
                if (choice === 'keep_both' || choice === 'replace') {
                  startDownload(choice);
                }
              },
            });
            return;
          }
        } catch {
          // If preflight check fails unexpectedly, proceed with safe keep_both
        }
        startDownload('keep_both');
      })();
    },
  });

  const closeDoneBtn = createButton({
    label: 'Close',
    variant: 'ghost',
    id: 'btn-dl-close',
    onClick: () => {
      activeModal?.close();
    },
  });
  closeDoneBtn.el.hidden = true;

  const createClipsBtn = createButton({
    label: 'Create viral clips',
    variant: 'sm',
    id: 'btn-dl-create-clips',
    onClick: () => {
      void (async () => {
        const dlRes = store.getState().download.result;
        activeModal?.close();
        if (dlRes?.path && store.getState().video?.path !== dlRes.path) {
          await probeAndLoadVideo(dlRes.path, toasts, {
            kind: 'link',
            site: store.getState().download.summary?.site || 'Web',
            url: store.getState().download.url,
          });
        }
        if (store.getState().video) {
          store.update({ analysisError: null });
          store.setWorkspace('analyze');
        }
      })();
    },
  });
  createClipsBtn.el.hidden = true;

  footer.append(cancelBtn.el, downloadBtn.el, closeDoneBtn.el, createClipsBtn.el);

  const sync = (st: AppStoreState): void => {
    renderModalBody(st, toasts);
    const isBusy = st.activeTask?.kind.startsWith('download') ?? false;
    const isDone = st.download.result !== null && !isBusy && !st.download.error;
    cancelBtn.el.hidden = isDone;
    downloadBtn.el.hidden = isDone;
    closeDoneBtn.el.hidden = !isDone;
    createClipsBtn.el.hidden = !isDone;
    downloadBtn.setDisabled(!st.download.summary || !st.download.folder || isBusy);
    downloadBtn.setLabel(isBusy ? 'Downloading…' : 'Download');
  };

  const unsub = store.subscribe((st) => {
    sync(st);
  });

  activeModal = createModal({
    title: 'Download video',
    body: modalContainer,
    footer,
    closeOnBackdrop: false,
    closeOnEscape: false,
    onClose: () => {
      unsub();
      activeModal = null;
      modalContainer = null;
      activeProgressBar = null;
      activeProgressStageEl = null;
      activeProgressPctEl = null;
      activeProgressMetaEl = null;
      lastRenderedFetchKey = '';
      maxDlPct = 0;
    },
  });

  sync(store.getState());
  void triggerDownloadFetch(url, toasts);
}
