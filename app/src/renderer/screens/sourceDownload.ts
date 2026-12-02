import { client, toMediaUrl } from '../api/client';
import type { StreamInfoSummary } from '../api/types';
import { store, type AppStoreState } from '../state/store';
import { createButton, createModal, createProgressBar, type ModalHandle, type ToastManager } from '../ui';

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

function getQualityOptions(summary: StreamInfoSummary): Array<{ label: string; cap: number | null; mode: 'auto' | 'copy' }> {
  const heights = Array.from(new Set(summary.available.map(([, h]) => h).filter((h) => h > 0))).sort((a, b) => b - a);
  if (heights.length === 0) {
    return [{ label: 'Best available', cap: null, mode: 'auto' }];
  }
  return heights.map((h) => ({ label: `${h}p`, cap: h, mode: 'auto' as const }));
}

function pickDefaultCap(heights: number[]): number | null {
  if (heights.length === 0) return null;
  const preferred = heights.find((h) => h <= 1080);
  return preferred ?? heights[0] ?? null;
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
    if (selectedCap === null && options[0]) {
      selectedCap = pickDefaultCap(options.map((o) => o.cap).filter((c): c is number => c !== null));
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
      if (opt.cap === selectedCap) {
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
        void client.downloadCancel();
      }
      activeModal?.close();
    },
  });

  const downloadBtn = createButton({
    label: 'Download',
    variant: 'sm',
    disabled: true,
    onClick: () => {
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
        conflict_policy: 'keep_both',
        add_height_to_name: false,
      }).catch((err) => {
        const msg = err instanceof Error ? err.message : String(err);
        store.updateDownload({ error: { code: 'start_failed', message: msg, hint: '', action: 'retry' } });
      });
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
    onClose: () => {
      unsub();
      activeModal = null;
      modalContainer = null;
    },
  });

  sync(store.getState());
  void triggerDownloadFetch(url, toasts);
}
