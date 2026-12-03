import { client, toMediaUrl } from '../api/client';
import type { StreamInfoSummary } from '../api/types';
import { store, type AppStoreState } from '../state/store';
import { createButton, createModal, createProgressBar, openConfirmModal, openConflictModal, type ModalHandle, type ToastManager } from '../ui';

let activeModal: ModalHandle | null = null;
let modalContainer: HTMLDivElement | null = null;
let selectedCap: number | null = null;
let selectedMode: 'auto' | 'copy' = 'auto';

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
  modalContainer.replaceChildren();

  if (dl.fetchState === 'fetching' && !dl.summary) {
    const loading = document.createElement('div');
    loading.className = 't-helper';
    loading.textContent = 'Fetching video information…';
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
  const isDownloading = state.activeTask?.kind === 'download';
  if (isDownloading) {
    const pct = Math.round((dl.progress?.fraction ?? state.activeTask?.fraction ?? 0) * 100);
    const bar = createProgressBar(pct);
    bar.el.style.width = '100%';
    const status = document.createElement('div');
    status.className = 't-helper';
    status.setAttribute('aria-live', 'polite');
    status.textContent = `Downloading… ${pct}%`;
    modalContainer.append(bar.el, status);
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
    const msg = err instanceof Error ? err.message : String(err);
    store.updateDownload({
      fetchState: 'error',
      error: { code: 'fetch_failed', message: msg, hint: '', action: 'retry' },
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
      if (store.getState().activeTask?.kind.startsWith('download')) {
        openConfirmModal({
          title: 'Cancel download?',
          message: 'A download is currently in progress. Are you sure you want to cancel it?',
          confirmLabel: 'Cancel download',
          cancelLabel: 'Continue',
          onConfirm: () => {
            void client.downloadCancel();
            activeModal?.close();
          },
        });
        return;
      }
      activeModal?.close();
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
      const msg = err instanceof Error ? err.message : String(err);
      store.updateDownload({ error: { code: 'start_failed', message: msg, hint: '', action: 'retry' } });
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

  footer.append(cancelBtn.el, downloadBtn.el);

  const sync = (st: AppStoreState): void => {
    renderModalBody(st, toasts);
    const isBusy = st.activeTask?.kind.startsWith('download') ?? false;
    downloadBtn.setDisabled(!st.download.summary || !st.download.folder || isBusy);
    downloadBtn.setLabel(isBusy ? 'Downloading…' : 'Download');
  };

  const unsub = store.subscribe((st) => {
    if (st.download.result && !st.activeTask) {
      activeModal?.close();
      return;
    }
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
    },
  });

  sync(store.getState());
  void triggerDownloadFetch(url, toasts);
}
