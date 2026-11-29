import { client } from '../api/client';
import type {
  DownloadFormatMode,
  DownloadHistoryEntry,
  DownloadSpeedMode,
  DownloadUserError,
} from '../api/types';
import { selectDownloadReady } from '../state/selectors';
import { store, type AppStoreState } from '../state/store';
import {
  createBadge,
  createButton,
  createCard,
  createDownloadResultCard,
  createField,
  createFormatCards,
  createHistoryList,
  createLinkInput,
  createMediaSummaryCard,
  createModal,
  createPlanLine,
  createQualityChips,
  createSelect,
  createStageStepper,
  createSwitch,
  fmtBytesUi,
  showFirstUseNoticeModal,
  syncFormatCards,
  syncMediaSummaryCard,
  syncQualityChips,
  ToastManager,
  updatePlanLine,
} from '../ui';
import { openSetupModal } from '../ui/SetupModal';
import { setOutputFolder } from '../ui/OutputFolderPicker';
import { showConflictModal } from './export/conflictModal';
import { probeAndLoadVideo } from './sourceScreen';

let preflightTimer: ReturnType<typeof setTimeout> | null = null;
let historyLoaded = false;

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

export async function refreshDownloadPreflight(): Promise<void> {
  const dl = store.getState().download;
  if (!dl.url.trim() || !dl.folder || !dl.folderWritable) {
    store.updateDownload({ preflight: null });
    return;
  }
  try {
    const pf = await client.downloadPreflight({
      url: dl.url.trim(),
      folder: dl.folder,
      stem: dl.fileStem.trim() || dl.summary?.title || 'video',
      mode: dl.formatMode,
      cap: dl.cap,
      add_height_to_name: dl.addResolution,
    });
    store.updateDownload({ preflight: pf });
  } catch {
    // Ignore transient preflight errors while typing
  }
}

function schedulePreflight(): void {
  if (preflightTimer) clearTimeout(preflightTimer);
  preflightTimer = setTimeout(() => {
    void refreshDownloadPreflight();
  }, 300);
}

export async function triggerDownloadFetch(urlOverride?: string, toasts?: ToastManager): Promise<void> {
  const dl = store.getState().download;
  const targetUrl = (urlOverride ?? dl.url).trim();
  if (!targetUrl) {
    store.updateDownload({
      fetchState: 'error',
      error: { code: 'invalid_url', message: 'Enter a valid http:// or https:// video link.', hint: '', action: 'focus_url' },
    });
    return;
  }
  const urlChanged = dl.summary && dl.summary.url !== targetUrl;
  store.updateDownload({
    url: targetUrl,
    fetchState: 'fetching',
    error: null,
    result: null,
    ...(urlChanged
      ? {
          folder: null,
          folderExists: false,
          folderWritable: false,
          folderFreeBytes: null,
          preflight: null,
          summary: null,
          plan: null,
        }
      : {}),
  });
  try {
    await client.downloadFetch(targetUrl, dl.cap);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    store.updateDownload({
      fetchState: 'error',
      error: { code: 'download_error', message: msg, hint: '', action: 'retry' },
    });
    toasts?.show(msg, 'danger');
  }
}

async function applyOfflineReselect(
  cap: number | null,
  mode: DownloadFormatMode,
  profile: 2 | 3,
  speed: DownloadSpeedMode,
  toasts: ToastManager,
): Promise<void> {
  const dl = store.getState().download;
  store.updateDownload({ cap, formatMode: mode, proresProfile: profile, speed });
  if (!dl.summary) return;
  try {
    const res = await client.downloadReselect({ url: dl.summary.url, cap, mode, profile, speed });
    const prevThumb = store.getState().download.summary?.thumbnail_path ?? null;
    store.updateDownload({
      summary: { ...res.info, thumbnail_path: res.info.thumbnail_path ?? prevThumb },
      plan: res.plan,
      error: null,
    });
    schedulePreflight();
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    toasts.show(msg, 'danger');
  }
}

async function setDownloadFolder(nextDir: string): Promise<void> {
  const trimmed = nextDir.trim();
  if (!trimmed) {
    store.updateDownload({ folder: null, folderExists: false, folderWritable: false, folderFreeBytes: null, preflight: null });
    return;
  }
  const disk = await client.api().diskSpace(trimmed);
  store.updateDownload({
    folder: trimmed,
    folderExists: disk.exists,
    folderWritable: disk.writable,
    folderFreeBytes: disk.freeBytes,
  });
  void refreshDownloadPreflight();
}

async function runDownloadAction(analyzeAfter: boolean, toasts: ToastManager): Promise<void> {
  const st = store.getState();
  const dl = st.download;
  if (!dl.termsAccepted) {
    showFirstUseNoticeModal(() => {
      store.updateDownload({ termsAccepted: true });
      void client.api().setUiPrefs({ downloader_terms_accepted: true });
      void runDownloadAction(analyzeAfter, toasts);
    });
    return;
  }
  if (!dl.folder) return;

  await refreshDownloadPreflight();
  const latestDl = store.getState().download;
  let conflictPolicy: 'replace' | 'keep_both' | 'skip' = 'keep_both';
  if (latestDl.preflight?.exists && latestDl.preflight.filename && latestDl.preflight.target_path) {
    const { decision } = await showConflictModal([
      {
        clip_id: 1,
        rank: 1,
        filename: latestDl.preflight.filename,
        path: latestDl.preflight.target_path,
        exists: true,
        size_bytes: latestDl.preflight.size_bytes ?? 0,
        mtime_ms: latestDl.preflight.mtime_ms ?? 0,
      },
    ]);
    if (decision === 'cancel') return;
    conflictPolicy = decision;
  }

  store.updateDownload({ pendingAnalyzeAfterDownload: analyzeAfter, error: null, result: null, progress: null });
  try {
    await client.downloadStart({
      url: latestDl.url.trim(),
      folder: latestDl.folder!,
      file_stem: latestDl.fileStem.trim() || latestDl.summary?.title || 'video',
      mode: latestDl.formatMode,
      profile: latestDl.proresProfile,
      cap: latestDl.cap,
      speed: latestDl.speed,
      conflict_policy: conflictPolicy,
      add_height_to_name: latestDl.addResolution,
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    store.updateDownload({
      pendingAnalyzeAfterDownload: false,
      error: { code: 'download_error', message: msg, hint: '', action: 'retry' },
    });
    toasts.show(msg, 'danger');
  }
}

function renderErrorBox(err: DownloadUserError, toasts: ToastManager): HTMLElement {
  const box = document.createElement('div');
  box.className = 'dl-error-box';
  box.id = 'dl-error-box';
  box.setAttribute('role', 'alert');
  box.setAttribute('aria-live', 'polite');

  const txt = document.createElement('div');
  txt.className = 'stack-sm';
  const msg = document.createElement('div');
  msg.textContent = err.code === 'no_internet'
    ? 'No internet connection. Downloading needs internet; everything else keeps working offline.'
    : err.message;
  txt.appendChild(msg);
  if (err.hint) {
    const hint = document.createElement('div');
    hint.className = 'vvc-field-helper';
    hint.textContent = err.hint;
    txt.appendChild(hint);
  }

  const actions = document.createElement('div');
  actions.className = 'ks-row';
  if (err.action === 'retry' || err.action === 'retry_later') {
    actions.appendChild(createButton({ label: 'Retry', variant: 'secondary', size: 'sm', onClick: () => void triggerDownloadFetch(undefined, toasts) }).el);
  } else if (err.action === 'update_engine') {
    actions.appendChild(createButton({ label: 'Update downloader', variant: 'secondary', size: 'sm', onClick: () => void openSetupModal(toasts) }).el);
  } else if (err.action === 'open_setup') {
    actions.appendChild(createButton({ label: 'Open settings', variant: 'secondary', size: 'sm', onClick: () => void openSetupModal(toasts) }).el);
  }
  actions.appendChild(
    createButton({
      label: 'Copy details',
      variant: 'ghost',
      size: 'sm',
      onClick: () => {
        void client.api().clipboardWrite(`${err.code}: ${err.message}${err.hint ? `\n${err.hint}` : ''}`);
        toasts.show('Error details copied', 'ok');
      },
    }).el,
  );

  box.append(txt, actions);
  return box;
}

function syncQualityExtras(cardBody: HTMLElement, state: AppStoreState, toasts: ToastManager): void {
  const dl = state.download;
  if (!dl.summary) return;
  const planLine = cardBody.querySelector('#dl-plan-line');
  const insertBefore = (el: HTMLElement): void => {
    if (planLine) cardBody.insertBefore(el, planLine);
    else cardBody.appendChild(el);
  };

  // Copy caveat
  const needCaveat = dl.formatMode === 'copy' && ['vp9', 'av1'].includes(dl.summary.vfamily);
  const existingCaveat = cardBody.querySelector<HTMLElement>('#dl-copy-caveat');
  if (needCaveat) {
    const caveat = existingCaveat ?? document.createElement('div');
    caveat.className = 'dl-note-warn';
    caveat.id = 'dl-copy-caveat';
    caveat.textContent = dl.summary.copy_height > 0
      ? `Direct copy isn’t supported for this video; using the best compatible stream (${dl.summary.copy_width}×${dl.summary.copy_height}).`
      : 'Direct copy isn’t supported for this video. Choose Compatible MOV or Original MKV.';
    if (!existingCaveat) insertBefore(caveat);
  } else {
    existingCaveat?.remove();
  }

  // ProRes profile selector
  const needProres = dl.formatMode === 'prores' || (dl.formatMode === 'auto' && dl.summary.hdr);
  const existingProres = cardBody.querySelector<HTMLElement>('#dl-prores-profile-wrap');
  if (needProres) {
    if (!existingProres) {
      const profSel = createSelect({
        label: 'Editing quality',
        value: String(dl.proresProfile),
        options: [
          { value: '3', label: 'High Quality' },
          { value: '2', label: 'Standard' },
        ],
        onChange: (v) => {
          const cur = store.getState().download;
          void applyOfflineReselect(cur.cap, cur.formatMode, Number(v) === 2 ? 2 : 3, cur.speed, toasts);
        },
      });
      profSel.el.id = 'dl-prores-profile-wrap';
      insertBefore(profSel.el);
    } else {
      const sel = existingProres.querySelector('select');
      if (sel) sel.value = String(dl.proresProfile);
    }
  } else {
    existingProres?.remove();
  }

  // Conversion speed selector
  const needsSpeed = dl.formatMode === 'auto' && !['h264', 'hevc'].includes(dl.summary.vfamily) && !dl.summary.hdr;
  const existingSpeed = cardBody.querySelector<HTMLElement>('#dl-speed-wrap');
  if (needsSpeed) {
    if (!existingSpeed) {
      const spdSel = createSelect({
        label: 'Conversion speed',
        value: dl.speed,
        options: [
          { value: 'fast', label: 'Fast (Recommended)' },
          { value: 'balanced', label: 'Balanced' },
          { value: 'best', label: 'Highest Quality' },
        ],
        onChange: (v) => {
          const cur = store.getState().download;
          void applyOfflineReselect(cur.cap, cur.formatMode, cur.proresProfile, v as DownloadSpeedMode, toasts);
        },
      });
      spdSel.el.id = 'dl-speed-wrap';
      insertBefore(spdSel.el);
    } else {
      const sel = existingSpeed.querySelector('select');
      if (sel) sel.value = dl.speed;
    }
  } else {
    existingSpeed?.remove();
  }
}

export function updatePasteLinkMode(container: HTMLElement, state: AppStoreState, toasts: ToastManager): boolean {
  const root = container.querySelector<HTMLElement>('#dl-paste-root');
  if (!root) return false;
  const dl = state.download;
  const nextShape = [
    dl.fetchState,
    Boolean(dl.summary),
    dl.summary?.url ?? '',
    Boolean(dl.result),
    Boolean(state.activeTask),
    dl.folder ?? '',
    dl.folderWritable,
    dl.termsAccepted,
    dl.error?.code ?? '',
    dl.history.length,
    Boolean(dl.summary?.is_playlist_url),
  ].join('|');
  if (root.dataset.shape !== nextShape) return false;

  const busy = Boolean(state.activeTask);
  const summaryCard = root.querySelector<HTMLElement>('#dl-summary-card');
  if (summaryCard && dl.summary) {
    syncMediaSummaryCard(summaryCard, dl.summary, dl.plan);
  }
  const qCard = root.querySelector<HTMLElement>('#dl-quality-card');
  if (qCard && dl.summary) {
    syncQualityChips(qCard, dl.summary, dl.cap, busy);
    syncFormatCards(qCard, dl.formatMode, busy);
    const body = qCard.querySelector<HTMLElement>('.vvc-card-body');
    if (body) syncQualityExtras(body, state, toasts);
    const planEl = qCard.querySelector<HTMLElement>('#dl-plan-line');
    if (planEl) updatePlanLine(planEl, dl.plan);
  }

  const ready = selectDownloadReady(state);
  const startBtn = root.querySelector<HTMLButtonElement>('#dl-start-btn');
  const startAnalyzeBtn = root.querySelector<HTMLButtonElement>('#dl-start-analyze-btn');
  if (startBtn) startBtn.disabled = !ready.canDownload;
  if (startAnalyzeBtn) startAnalyzeBtn.disabled = !ready.canDownload;
  const reasonEl = root.querySelector<HTMLElement>('#dl-disabled-reason');
  if (reasonEl && ready.disabledReason) reasonEl.textContent = ready.disabledReason;

  const clearBtn = root.querySelector<HTMLButtonElement>('#dl-clear-btn');
  if (clearBtn) clearBtn.disabled = !dl.url.trim() || dl.fetchState === 'fetching';

  if (state.activeTask?.kind === 'download') {
    const detail = root.querySelector<HTMLElement>('#dl-progress-detail');
    if (detail) {
      const p = dl.progress;
      if (p) {
        const doneTxt = fmtBytesUi(p.downloaded_bytes);
        const totTxt = p.total_bytes ? ` of about ${fmtBytesUi(p.total_bytes)}` : '';
        const spdTxt = p.speed_bps ? ` · ${fmtBytesUi(p.speed_bps)}/s` : '';
        detail.textContent = `Downloaded ${doneTxt}${totTxt}${spdTxt}`;
      } else {
        detail.textContent = state.activeTask.message || 'Working…';
      }
    }
    const stepperEl = root.querySelector<HTMLElement>('#dl-stage-stepper');
    if (stepperEl) {
      const curStage = state.activeTask.stage;
      const order = ['fetch', 'download', 'convert', 'verify'];
      const idx = Math.max(0, order.indexOf(curStage));
      const nextStepper = createStageStepper(
        order.map((k, i) => ({
          key: k,
          label: k[0]!.toUpperCase() + k.slice(1),
          state: i < idx ? 'done' : i === idx ? 'active' : 'pending',
        })),
      );
      nextStepper.el.id = 'dl-stage-stepper';
      stepperEl.replaceWith(nextStepper.el);
    }
  }

  return true;
}

export function renderPasteLinkMode(wrap: HTMLElement, state: AppStoreState, toasts: ToastManager): void {
  const dl = state.download;
  wrap.id = 'dl-paste-root';
  wrap.dataset.shape = [
    dl.fetchState,
    Boolean(dl.summary),
    dl.summary?.url ?? '',
    Boolean(dl.result),
    Boolean(state.activeTask),
    dl.folder ?? '',
    dl.folderWritable,
    dl.termsAccepted,
    dl.error?.code ?? '',
    dl.history.length,
    Boolean(dl.summary?.is_playlist_url),
  ].join('|');

  if (!historyLoaded) {
    historyLoaded = true;
    void client.downloadHistoryVerify().then((entries) => store.updateDownload({ history: entries })).catch(() => undefined);
    void client.downloadEngineStatus(state.uiPrefs.js_runtime_path).then((es) => store.updateDownload({ engineStatus: es })).catch(() => undefined);
  }

  // 1. Link Card
  const linkCard = createCard({
    title: 'Download from link',
    subtitle: 'Public links only · Clipping and editing stay offline.',
  });
  const linkInput = createLinkInput({
    value: dl.url,
    loading: dl.fetchState === 'fetching',
    error: dl.error?.code === 'invalid_url' ? dl.error.message : null,
    onChange: (val) => {
      const changed = dl.summary && dl.summary.url !== val.trim();
      store.updateDownload({
        url: val,
        ...(changed ? { folder: null, folderExists: false, folderWritable: false, folderFreeBytes: null, preflight: null } : {}),
      });
    },
    onPasteClick: () => {
      void client.api().clipboardRead().then((text) => {
        const trimmed = text.trim();
        if (trimmed) {
          store.updateDownload({ url: trimmed });
          void triggerDownloadFetch(trimmed, toasts);
        }
      });
    },
    onFetch: () => void triggerDownloadFetch(undefined, toasts),
    onClear: () => {
      store.updateDownload({
        url: '',
        fetchState: 'idle',
        summary: null,
        plan: null,
        error: null,
        result: null,
        folder: null,
        folderExists: false,
        folderWritable: false,
        folderFreeBytes: null,
        preflight: null,
      });
    },
  });
  linkCard.body.append(linkInput.el);

  if (dl.summary?.is_playlist_url) {
    const plNote = document.createElement('div');
    plNote.className = 'dl-note-warn';
    plNote.textContent = 'Only this video will be downloaded (playlist ignored).';
    linkCard.body.append(plNote);
  }
  if (!dl.termsAccepted) {
    const noticeRow = document.createElement('div');
    noticeRow.className = 'ks-row';
    const note = document.createElement('span');
    note.className = 'vvc-field-helper';
    note.textContent = 'First-use notice required before downloading.';
    const acceptBtn = createButton({
      label: 'Review notice',
      variant: 'secondary',
      size: 'sm',
      onClick: () =>
        showFirstUseNoticeModal(() => {
          store.updateDownload({ termsAccepted: true });
          void client.api().setUiPrefs({ downloader_terms_accepted: true });
        }),
    });
    acceptBtn.el.id = 'dl-review-notice-btn';
    noticeRow.append(note, acceptBtn.el);
    linkCard.body.append(noticeRow);
  }
  if (dl.error && dl.error.code !== 'invalid_url') {
    linkCard.body.append(renderErrorBox(dl.error, toasts));
  }
  wrap.append(linkCard.el);

  // 2. Video Preview Card
  if (dl.fetchState === 'fetching' || dl.summary) {
    wrap.append(createMediaSummaryCard({ loading: dl.fetchState === 'fetching', summary: dl.summary, plan: dl.plan }));
  }

  // 3. Quality & Format Card
  if (dl.summary) {
    const optCard = createCard({
      title: 'Quality & format',
      subtitle: 'Select target resolution and output container',
      className: 'dl-quality-card',
    });
    optCard.el.id = 'dl-quality-card';
    const busy = Boolean(state.activeTask);
    const qChips = createQualityChips({
      summary: dl.summary,
      selectedCap: dl.cap,
      disabled: busy,
      onSelect: (cap) => {
        const cur = store.getState().download;
        void applyOfflineReselect(cap, cur.formatMode, cur.proresProfile, cur.speed, toasts);
      },
    });
    const fCards = createFormatCards({
      selected: dl.formatMode,
      disabled: busy,
      onSelect: (mode) => {
        const cur = store.getState().download;
        void applyOfflineReselect(cur.cap, mode, cur.proresProfile, cur.speed, toasts);
      },
    });
    optCard.body.append(qChips, fCards);
    optCard.body.append(createPlanLine(dl.plan));
    syncQualityExtras(optCard.body, state, toasts);
    wrap.append(optCard.el);

    // 4. Destination Card
    const destCard = createCard({ title: 'Destination' });
    const folderRow = document.createElement('div');
    folderRow.className = 'src-path-row';
    const folderField = createField({
      label: 'Download folder',
      value: dl.folder ?? '',
      placeholder: 'Choose where to save the downloaded video',
    });
    folderField.input.id = 'dl-folder-input';
    folderField.input.addEventListener('change', () => void setDownloadFolder(folderField.input.value));
    const browseBtn = createButton({
      label: 'Browse…',
      variant: 'secondary',
      iconName: 'folder',
      onClick: () => {
        void client.api().chooseFolderDialog(dl.folder ?? undefined).then((picked) => {
          if (picked) void setDownloadFolder(picked);
        });
      },
    });
    browseBtn.el.id = 'dl-folder-browse';
    folderRow.append(folderField.el, browseBtn.el);
    destCard.body.append(folderRow);

    if (dl.folder && dl.folderWritable) {
      const metaRow = document.createElement('div');
      metaRow.className = 'ks-row';
      if (dl.folderFreeBytes !== null) {
        metaRow.appendChild(createBadge(`Free: ${fmtBytesUi(dl.folderFreeBytes)}`, dl.preflight?.enough_space === false ? 'danger' : 'neutral'));
      }
      const existingHist = dl.history.find((h) => h.url === dl.url.trim() && !h.missing);
      const existingPath = dl.preflight?.exists ? dl.preflight.target_path : existingHist?.path;
      if (dl.preflight?.exists) {
        const existsChip = createBadge('File already exists', 'warn');
        existsChip.id = 'dl-exists-chip';
        metaRow.appendChild(existsChip);
      }
      if (existingPath) {
        const useExistingBtn = createButton({
          label: 'Use existing file',
          variant: 'secondary',
          size: 'sm',
          onClick: () =>
            void probeAndLoadVideo(existingPath, toasts, {
              kind: 'link',
              site: dl.summary?.site || 'Web',
              url: dl.url,
            }),
        });
        useExistingBtn.el.id = 'dl-use-existing-btn';
        metaRow.appendChild(useExistingBtn.el);
      }
      const shareBtn = createButton({
        label: 'Use this folder for clips too',
        variant: 'ghost',
        size: 'sm',
        onClick: () => {
          const curExport = store.getState().settings?.export.output_dir;
          if (!curExport) {
            void setOutputFolder(dl.folder!);
            toasts.show('Clip export folder updated', 'ok');
            return;
          }
          const m = createModal({
            title: 'Replace clip export folder?',
            body: `Replace current clip export folder (${curExport}) with ${dl.folder}?`,
            actions: [
              createButton({ label: 'Cancel', variant: 'ghost', onClick: () => m.close() }).el,
              createButton({
                label: 'Replace',
                variant: 'primary',
                onClick: () => {
                  m.close();
                  void setOutputFolder(dl.folder!);
                  toasts.show('Clip export folder updated', 'ok');
                },
              }).el,
            ],
          });
          m.open();
        },
      });
      metaRow.appendChild(shareBtn.el);
      destCard.body.append(metaRow);
    }

    const nameField = createField({
      label: 'File name',
      value: dl.fileStem,
      placeholder: 'Video title',
    });
    nameField.input.id = 'dl-filename-input';
    nameField.input.addEventListener('input', () => {
      const san = sanitizeFileStemClient(nameField.input.value);
      store.updateDownload({ fileStem: san });
      schedulePreflight();
    });

    const addResSwitch = createSwitch({
      label: 'Add resolution to name',
      checked: dl.addResolution,
      onChange: (checked) => {
        store.updateDownload({ addResolution: checked });
        void client.api().setUiPrefs({ download_add_resolution: checked });
        schedulePreflight();
      },
    });
    destCard.body.append(nameField.el, addResSwitch.el);

    const ready = selectDownloadReady(state);
    const btnRow = document.createElement('div');
    btnRow.className = 'ks-row';
    const dlBtn = createButton({
      label: 'Download',
      variant: 'primary',
      iconName: 'download',
      disabled: !ready.canDownload,
      ...(ready.disabledReason ? { disabledReason: ready.disabledReason } : {}),
      onClick: () => void runDownloadAction(false, toasts),
    });
    dlBtn.el.id = 'dl-start-btn';
    const dlAnalyzeBtn = createButton({
      label: 'Download and analyze',
      variant: 'secondary',
      iconName: 'analyze',
      disabled: !ready.canDownload,
      ...(ready.disabledReason ? { disabledReason: ready.disabledReason } : {}),
      onClick: () => void runDownloadAction(true, toasts),
    });
    dlAnalyzeBtn.el.id = 'dl-start-analyze-btn';
    btnRow.append(dlBtn.el, dlAnalyzeBtn.el);
    if (ready.disabledReason) {
      const reasonEl = document.createElement('span');
      reasonEl.className = 'vvc-field-helper';
      reasonEl.id = 'dl-disabled-reason';
      reasonEl.textContent = ready.disabledReason;
      btnRow.append(reasonEl);
    }
    destCard.body.append(btnRow);

    if (state.activeTask?.kind === 'download') {
      const curStage = state.activeTask.stage;
      const order = ['fetch', 'download', 'convert', 'verify'];
      const idx = Math.max(0, order.indexOf(curStage));
      const stepper = createStageStepper(
        order.map((k, i) => ({
          key: k,
          label: k[0]!.toUpperCase() + k.slice(1),
          state: i < idx ? 'done' : i === idx ? 'active' : 'pending',
        })),
      );
      stepper.el.id = 'dl-stage-stepper';
      const detail = document.createElement('div');
      detail.className = 'vvc-field-helper mono';
      detail.id = 'dl-progress-detail';
      detail.setAttribute('aria-live', 'polite');
      const p = dl.progress;
      if (p) {
        const doneTxt = fmtBytesUi(p.downloaded_bytes);
        const totTxt = p.total_bytes ? ` of about ${fmtBytesUi(p.total_bytes)}` : '';
        const spdTxt = p.speed_bps ? ` · ${fmtBytesUi(p.speed_bps)}/s` : '';
        detail.textContent = `Downloaded ${doneTxt}${totTxt}${spdTxt}`;
      } else {
        detail.textContent = state.activeTask.message || 'Working…';
      }
      destCard.body.append(stepper.el, detail);
    }

    wrap.append(destCard.el);
  }

  // 5. Result Card
  if (dl.result) {
    const r = dl.result;
    wrap.append(
      createDownloadResultCard({
        result: r,
        thumbPath: dl.summary?.thumbnail_path ?? null,
        onUseAsSource: () =>
          void probeAndLoadVideo(r.path, toasts, {
            kind: 'link',
            site: dl.summary?.site || 'Web',
            url: dl.url,
          }),
        onShowInFolder: () => void client.api().revealInFolder(r.path),
        onCopyPath: () => {
          void client.api().clipboardWrite(r.path);
          toasts.show('Path copied', 'ok');
        },
        onPlay: () => void client.api().openPath(r.path),
        onDelete: () => {
          const m = createModal({
            title: 'Move downloaded file to Trash?',
            body: r.path,
            actions: [
              createButton({ label: 'Cancel', variant: 'ghost', onClick: () => m.close() }).el,
              createButton({
                label: 'Move to Trash',
                variant: 'danger',
                onClick: () => {
                  m.close();
                  void client.api().trashItem(r.path).then(() => {
                    store.updateDownload({ result: null });
                    void client.downloadHistoryVerify().then((entries) => store.updateDownload({ history: entries }));
                    toasts.show('Moved to Trash', 'ok');
                  });
                },
              }).el,
            ],
          });
          m.open();
        },
      }),
    );
  }

  // 6. Recent Downloads
  const historyCard = createHistoryList(dl.history, (entry: DownloadHistoryEntry) => ({
    onUseAsSource: () =>
      void probeAndLoadVideo(entry.path, toasts, {
        kind: 'link',
        site: entry.site || 'Web',
        url: entry.url,
      }),
    onShowInFolder: () => void client.api().revealInFolder(entry.path),
    onCopyPath: () => {
      void client.api().clipboardWrite(entry.path);
      toasts.show('Path copied', 'ok');
    },
    onPlay: () => void client.api().openPath(entry.path),
    onRemoveFromList: () => {
      void client.downloadHistoryRemove(entry.id).then(() => client.downloadHistoryVerify()).then((entries) => {
        store.updateDownload({ history: entries });
      });
    },
    onDeleteFile: () => {
      const m = createModal({
        title: 'Move downloaded file to Trash?',
        body: entry.path,
        actions: [
          createButton({ label: 'Cancel', variant: 'ghost', onClick: () => m.close() }).el,
          createButton({
            label: 'Move to Trash',
            variant: 'danger',
            onClick: () => {
              m.close();
              void client.api().trashItem(entry.path).then(() => client.downloadHistoryVerify()).then((entries) => {
                store.updateDownload({ history: entries });
                toasts.show('Moved to Trash', 'ok');
              });
            },
          }).el,
        ],
      });
      m.open();
    },
  }));
  wrap.append(historyCard);
}
