export interface ModalOptions {
  title: string;
  body: HTMLElement;
  footer?: HTMLElement;
  closeOnBackdrop?: boolean;
  closeOnEscape?: boolean;
  onClose?: () => void;
}

export interface ModalHandle {
  close: () => void;
  el: HTMLDivElement;
}

export function createModal(opts: ModalOptions): ModalHandle {
  const prevFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;

  const backdrop = document.createElement('div');
  backdrop.className = 'vvc-modal-backdrop';

  const dialog = document.createElement('div');
  dialog.className = 'vvc-modal';
  dialog.setAttribute('role', 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  dialog.setAttribute('aria-label', opts.title);

  const header = document.createElement('div');
  header.className = 'vvc-modal__header';

  const title = document.createElement('h2');
  title.className = 'vvc-modal__title';
  title.textContent = opts.title;

  const closeBtn = document.createElement('button');
  closeBtn.type = 'button';
  closeBtn.className = 'vvc-modal__close';
  closeBtn.setAttribute('aria-label', 'Close dialog');
  closeBtn.textContent = '×';

  header.append(title, closeBtn);

  const bodyWrap = document.createElement('div');
  bodyWrap.className = 'vvc-modal__body';
  bodyWrap.appendChild(opts.body);

  dialog.append(header, bodyWrap);
  if (opts.footer) {
    const footerWrap = document.createElement('div');
    footerWrap.className = 'vvc-modal__footer';
    footerWrap.appendChild(opts.footer);
    dialog.appendChild(footerWrap);
  }

  backdrop.appendChild(dialog);
  document.body.appendChild(backdrop);

  const close = (): void => {
    window.removeEventListener('keydown', onKeyDown);
    backdrop.remove();
    opts.onClose?.();
    if (prevFocus && prevFocus.isConnected) {
      prevFocus.focus();
    }
  };

  const onKeyDown = (e: KeyboardEvent): void => {
    if (e.key === 'Escape' && opts.closeOnEscape !== false) {
      e.preventDefault();
      close();
    }
  };

  window.addEventListener('keydown', onKeyDown);
  closeBtn.addEventListener('click', close);
  backdrop.addEventListener('click', (e) => {
    if (e.target === backdrop && opts.closeOnBackdrop !== false) {
      close();
    }
  });

  requestAnimationFrame(() => closeBtn.focus());

  return { close, el: dialog };
}
