import { createButton } from './Button';
import { createModal, type ModalHandle } from './Modal';

export interface ConfirmModalOptions {
  title: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: 'danger' | 'primary';
  onConfirm: () => void;
  onCancel?: () => void;
}

export function openConfirmModal(opts: ConfirmModalOptions): ModalHandle {
  const body = document.createElement('div');
  body.className = 'vvc-confirm-body';

  const msg = document.createElement('p');
  msg.className = 'vvc-confirm-message';
  msg.textContent = opts.message;
  body.appendChild(msg);

  const footer = document.createElement('div');
  footer.className = 'vvc-modal__footer';

  let modal: ModalHandle | null = null;
  let confirmed = false;

  const cancelBtn = createButton({
    label: opts.cancelLabel ?? 'Keep',
    variant: 'ghost',
    onClick: () => {
      modal?.close();
    },
  });

  const confirmBtn = createButton({
    label: opts.confirmLabel ?? 'Confirm',
    variant: 'sm',
    onClick: () => {
      confirmed = true;
      modal?.close();
      opts.onConfirm();
    },
  });
  if ((opts.variant ?? 'danger') === 'danger') {
    confirmBtn.el.classList.add('vvc-btn--danger');
  }

  footer.append(cancelBtn.el, confirmBtn.el);

  modal = createModal({
    title: opts.title,
    body,
    footer,
    onClose: () => {
      if (!confirmed) {
        opts.onCancel?.();
      }
    },
  });

  return modal;
}
