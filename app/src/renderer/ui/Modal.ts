import { icon } from '../icons/sprite';

export interface ModalOptions {
  title: string;
  body: HTMLElement | string;
  actions?: HTMLElement[];
  onClose?: () => void;
}

export interface ModalHandle {
  open: () => void;
  close: () => void;
}

export function createModal(opts: ModalOptions): ModalHandle {
  const backdrop = document.createElement('div');
  backdrop.className = 'vvc-modal-backdrop';
  backdrop.hidden = true;

  const dialog = document.createElement('div');
  dialog.className = 'vvc-modal';
  dialog.setAttribute('role', 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  dialog.setAttribute('aria-label', opts.title);

  const header = document.createElement('div');
  header.className = 'vvc-modal-header';

  const titleEl = document.createElement('h2');
  titleEl.className = 'vvc-modal-title';
  titleEl.textContent = opts.title;

  const closeBtn = document.createElement('button');
  closeBtn.type = 'button';
  closeBtn.className = 'btn btn--icon btn--sm';
  closeBtn.setAttribute('aria-label', 'Close dialog');
  closeBtn.appendChild(icon('x', 16));

  header.append(titleEl, closeBtn);

  const bodyEl = document.createElement('div');
  bodyEl.className = 'vvc-modal-body';
  if (typeof opts.body === 'string') {
    bodyEl.textContent = opts.body;
  } else {
    bodyEl.appendChild(opts.body);
  }

  dialog.append(header, bodyEl);

  if (opts.actions && opts.actions.length > 0) {
    const footer = document.createElement('div');
    footer.className = 'vvc-modal-footer';
    opts.actions.forEach((a) => footer.appendChild(a));
    dialog.appendChild(footer);
  }

  backdrop.appendChild(dialog);
  document.body.appendChild(backdrop);

  let previousFocus: HTMLElement | null = null;

  const close = (): void => {
    backdrop.hidden = true;
    previousFocus?.focus();
    opts.onClose?.();
  };

  const open = (): void => {
    previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    backdrop.hidden = false;
    const focusables = dialog.querySelectorAll<HTMLElement>(
      'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])',
    );
    focusables[0]?.focus();
  };

  closeBtn.addEventListener('click', close);
  backdrop.addEventListener('click', (e) => {
    if (e.target === backdrop) {
      close();
    }
  });
  dialog.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      close();
      return;
    }
    if (e.key === 'Tab') {
      const focusables = Array.from(
        dialog.querySelectorAll<HTMLElement>(
          'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])',
        ),
      );
      if (focusables.length === 0) {
        return;
      }
      const first = focusables[0]!;
      const last = focusables[focusables.length - 1]!;
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  });

  return { open, close };
}
