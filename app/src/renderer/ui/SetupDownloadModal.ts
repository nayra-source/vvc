import { client } from '../api/client';
import type { RequirementsPlan } from '../api/types';
import { store } from '../state/store';
import { createButton, createModal, createProgressBar, showError, type ModalHandle, type ToastManager } from './index';
import { formatError } from '../utils/errors';

export function openSetupDownloadModal(opts: {
  plan: RequirementsPlan;
  language: string | null;
  toasts?: ToastManager | undefined;
  onReady: () => void;
}): void {
  const { plan, language, toasts, onReady } = opts;

  const body = document.createElement('div');
  body.className = 'vvc-modal__body';
  body.dataset.testid = 'setup-download-modal';

  const intro = document.createElement('p');
  intro.className = 't-subtitle';
  intro.style.margin = '0 0 10px';
  intro.textContent =
    'One-time setup: the components below are needed for this language and will be cached locally for offline use.';

  const list = document.createElement('div');
  list.style.display = 'flex';
  list.style.flexDirection = 'column';
  list.style.gap = '8px';
  list.style.marginBottom = '12px';

  plan.missing.forEach((item) => {
    const row = document.createElement('div');
    row.style.padding = '8px 10px';
    row.style.borderRadius = '8px';
    row.style.border = '1px solid var(--border-subtle, rgba(255,255,255,0.12))';
    row.style.background = 'var(--surface-2, rgba(255,255,255,0.04))';

    const top = document.createElement('div');
    top.style.display = 'flex';
    top.style.justifyContent = 'space-between';
    top.style.fontWeight = '600';
    top.style.fontSize = '13px';
    const nameEl = document.createElement('span');
    nameEl.textContent = item.name;
    const sizeEl = document.createElement('span');
    sizeEl.textContent = `~${item.approx_mb} MB`;
    top.append(nameEl, sizeEl);

    const whyEl = document.createElement('div');
    whyEl.style.fontSize = '12px';
    whyEl.style.opacity = '0.8';
    whyEl.style.marginTop = '2px';
    whyEl.textContent = item.why;

    row.append(top, whyEl);
    list.appendChild(row);
  });

  const metaLine = document.createElement('p');
  metaLine.style.fontSize = '12px';
  metaLine.style.opacity = '0.85';
  metaLine.style.margin = '0 0 10px';
  metaLine.textContent = `Total download: ~${plan.total_download_mb} MB · Free disk space: ${plan.free_disk_mb} MB`;

  const bar = createProgressBar(0);
  const statusLine = document.createElement('p');
  statusLine.style.fontSize = '12px';
  statusLine.style.margin = '8px 0 0';
  statusLine.textContent = plan.disk_ok ? 'Starting download…' : (plan.error || 'Not enough free disk space.');
  if (!plan.disk_ok) {
    statusLine.style.color = 'var(--danger, #e5614a)';
  }

  body.append(intro, list, metaLine, bar.el, statusLine);

  const footer = document.createElement('div');
  footer.className = 'vvc-modal__footer';

  let modal: ModalHandle | null = null;
  let closed = false;
  let downloading = false;
  let dlStartedAt = 0;
  let unsub: (() => void) | null = null;

  const cleanup = (): void => {
    closed = true;
    if (unsub) {
      unsub();
      unsub = null;
    }
  };

  const cancelBtn = createButton({
    label: 'Cancel',
    variant: 'ghost',
    id: 'btn-setup-cancel',
    onClick: () => {
      if (downloading) {
        void client.analysisCancel().catch(() => undefined);
      }
      cleanup();
      modal?.close();
    },
  });

  const retryBtn = createButton({
    label: 'Retry / Resume',
    variant: 'sm',
    id: 'btn-setup-retry',
    disabled: !plan.disk_ok,
    onClick: () => {
      void beginDownload();
    },
  });
  retryBtn.el.hidden = plan.disk_ok;

  const beginDownload = async (): Promise<void> => {
    if (closed || !plan.disk_ok || downloading) return;
    downloading = true;
    retryBtn.el.hidden = true;
    statusLine.style.color = '';
    statusLine.textContent = `Preparing download (~${plan.total_download_mb} MB)…`;
    dlStartedAt = Date.now();
    try {
      const res = await client.requirementsEnsure({ language });
      if (closed) return;
      if (res.all_ready || !res.started) {
        cleanup();
        modal?.close();
        onReady();
        return;
      }
      store.update({
        activeTask: {
          kind: 'setup',
          stage: 'download',
          fraction: 0,
          message: 'Starting setup download…',
          eta_s: null,
        },
      });
    } catch (err) {
      downloading = false;
      const formatted = formatError(err, 'assets');
      statusLine.style.color = 'var(--danger, #e5614a)';
      statusLine.textContent = `${formatted.userMessage} ${formatted.userHint}`;
      retryBtn.el.hidden = false;
      showError(toasts ?? null, err, { context: 'assets' });
    }
  };

  unsub = store.subscribe((s) => {
    if (closed || !downloading) return;
    const t = s.activeTask;
    if (t && t.kind === 'setup') {
      bar.setProgress(t.fraction * 100);
      const elapsedS = Math.max(0.5, (Date.now() - dlStartedAt) / 1000);
      const tel = t.telemetry as { mbDone?: number; mbTotal?: number } | undefined;
      const mbDone = typeof tel?.mbDone === 'number' ? tel.mbDone : 0;
      const mbTotal = typeof tel?.mbTotal === 'number' ? tel.mbTotal : plan.total_download_mb;
      if (mbDone > 0 && mbTotal > 0) {
        const speed = mbDone / elapsedS;
        const etaS = speed > 0.05 ? Math.max(1, Math.round((mbTotal - mbDone) / speed)) : 0;
        const etaStr = etaS > 0 ? ` · ~${etaS}s left` : '';
        statusLine.textContent = `${mbDone} / ${mbTotal} MB (${speed.toFixed(1)} MB/s${etaStr})`;
      } else {
        statusLine.textContent = t.message || 'Downloading…';
      }
      return;
    }

    // Active task cleared -> check if setup completed or failed
    if (t === null) {
      downloading = false;
      void client.requirementsCheck({ language }).then((nextPlan) => {
        if (closed) return;
        if (nextPlan.all_ready) {
          bar.setProgress(100);
          cleanup();
          modal?.close();
          onReady();
        } else {
          statusLine.style.color = 'var(--danger, #e5614a)';
          statusLine.textContent = 'Download interrupted. Click Retry / Resume to continue.';
          retryBtn.el.hidden = false;
        }
      }).catch(() => {
        if (!closed) {
          retryBtn.el.hidden = false;
        }
      });
    }
  });

  footer.append(cancelBtn.el, retryBtn.el);
  modal = createModal({
    title: 'One-time component setup',
    body,
    footer,
    onClose: cleanup,
  });

  if (plan.disk_ok) {
    void beginDownload();
  }
}
