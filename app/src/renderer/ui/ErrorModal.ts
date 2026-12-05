import { store } from '../state/store';
import { buildCopyDetailsText, formatError, type FormattedError } from '../utils/errors';
import { createButton } from './Button';
import type { ToastManager } from './Toast';

export interface ShowErrorOptions {
  context?: string;
  title?: string;
  onRetry?: () => void;
  modal?: boolean;
}

export function openErrorModal(
  formatted: FormattedError,
  opts?: { title?: string; onRetry?: () => void; toasts?: ToastManager | null },
): void {
  const existing = document.querySelector('.vvc-error-modal-backdrop');
  if (existing) existing.remove();

  const backdrop = document.createElement('div');
  backdrop.className = 'vvc-modal-backdrop vvc-error-modal-backdrop';

  const modal = document.createElement('div');
  modal.className = 'vvc-modal';
  modal.setAttribute('role', 'alertdialog');
  modal.setAttribute('aria-modal', 'true');
  modal.setAttribute('aria-labelledby', 'vvc-err-modal-title');
  modal.setAttribute('aria-describedby', 'vvc-err-modal-desc');

  const hdr = document.createElement('div');
  hdr.className = 'vvc-modal__header';
  const titleEl = document.createElement('h2');
  titleEl.id = 'vvc-err-modal-title';
  titleEl.className = 'vvc-modal__title';
  titleEl.textContent = opts?.title ?? 'Something needs your attention';

  const closeBtn = document.createElement('button');
  closeBtn.type = 'button';
  closeBtn.className = 'vvc-modal__close';
  closeBtn.setAttribute('aria-label', 'Close');
  closeBtn.textContent = '×';

  const close = (): void => {
    window.removeEventListener('keydown', onKey);
    backdrop.remove();
  };
  const onKey = (e: KeyboardEvent): void => {
    if (e.key === 'Escape') close();
  };
  closeBtn.addEventListener('click', close);
  backdrop.addEventListener('click', (e) => {
    if (e.target === backdrop) close();
  });
  window.addEventListener('keydown', onKey);
  hdr.append(titleEl, closeBtn);

  const body = document.createElement('div');
  body.className = 'vvc-modal__body';
  body.id = 'vvc-err-modal-desc';
  body.setAttribute('role', 'alert');

  const msgP = document.createElement('p');
  msgP.textContent = formatted.userMessage;
  const hintP = document.createElement('p');
  hintP.className = 'text-muted';
  hintP.textContent = formatted.userHint;
  body.append(msgP, hintP);

  const actions = document.createElement('div');
  actions.className = 'vvc-modal__actions';

  const copyBtn = createButton({
    label: 'Copy details',
    variant: 'ghost',
    onClick: () => {
      void (async () => {
        const api = (window as unknown as {
          vvc?: {
            clipboardWrite?: (t: string) => Promise<void>;
            appPaths?: () => Promise<{ platform: string; arch: string }>;
          };
        }).vvc;
        const paths = api?.appPaths ? await api.appPaths().catch(() => undefined) : undefined;
        const ver = store.getState().vvcVersion;
        const text = buildCopyDetailsText(formatted, {
          ...(ver ? { version: ver } : {}),
          ...(paths?.platform ? { platform: paths.platform } : {}),
          ...(paths?.arch ? { arch: paths.arch } : {}),
        });
        if (api?.clipboardWrite) {
          await api.clipboardWrite(text).catch(() => undefined);
        } else if (navigator.clipboard) {
          await navigator.clipboard.writeText(text).catch(() => undefined);
        }
        opts?.toasts?.show('Error details copied', 'info', 2500);
      })();
    },
  });
  actions.appendChild(copyBtn.el);

  const api = (window as unknown as {
    vvc?: {
      appPaths?: () => Promise<{ logs: string }>;
      openPath?: (p: string) => Promise<string>;
    };
  }).vvc;
  if (api?.appPaths && api?.openPath) {
    const logsBtn = createButton({
      label: 'Open logs folder',
      variant: 'ghost',
      onClick: () => {
        void api.appPaths?.().then((p) => {
          if (p.logs) return api.openPath?.(p.logs);
          return '';
        });
      },
    });
    actions.appendChild(logsBtn.el);
  }

  if (formatted.retryable && opts?.onRetry) {
    const retryFn = opts.onRetry;
    const retryBtn = createButton({
      label: 'Retry',
      variant: 'primary',
      onClick: () => {
        close();
        retryFn();
      },
    });
    actions.appendChild(retryBtn.el);
  } else {
    const okBtn = createButton({
      label: 'OK',
      variant: 'primary',
      onClick: close,
    });
    actions.appendChild(okBtn.el);
  }

  modal.append(hdr, body, actions);
  backdrop.appendChild(modal);
  document.body.appendChild(backdrop);
  copyBtn.el.focus();
}

export function showError(
  toasts: ToastManager | null | undefined,
  err: unknown,
  opts?: ShowErrorOptions,
): FormattedError {
  const formatted = formatError(err, opts?.context);
  if (formatted.technicalDetail) {
    console.error(`[VVC:${formatted.code}]`, formatted.technicalDetail);
  }
  if (opts?.modal) {
    openErrorModal(formatted, {
      ...(opts.title !== undefined ? { title: opts.title } : {}),
      ...(opts.onRetry !== undefined ? { onRetry: opts.onRetry } : {}),
      ...(toasts !== undefined ? { toasts } : {}),
    });
    return formatted;
  }
  if (toasts) {
    const text = `${formatted.userMessage} ${formatted.userHint}`.trim();
    toasts.show(text, 'danger', 5500, {
      label: 'Details',
      onClick: () =>
        openErrorModal(formatted, {
          ...(opts?.title !== undefined ? { title: opts.title } : {}),
          ...(opts?.onRetry !== undefined ? { onRetry: opts.onRetry } : {}),
          toasts,
        }),
    });
  } else {
    openErrorModal(formatted, {
      ...(opts?.title !== undefined ? { title: opts.title } : {}),
      ...(opts?.onRetry !== undefined ? { onRetry: opts.onRetry } : {}),
    });
  }
  return formatted;
}
