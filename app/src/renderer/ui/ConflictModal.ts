import { createButton } from './Button';
import { createModal, type ModalHandle } from './Modal';

export type ConflictResolution = 'cancel' | 'keep_both' | 'skip' | 'replace';

export interface ConflictModalOptions {
  title: string;
  message: string;
  filenames: string[];
  allowSkip?: boolean;
  onResolve: (choice: ConflictResolution) => void;
}

export function openConflictModal(opts: ConflictModalOptions): ModalHandle {
  const body = document.createElement('div');
  body.className = 'vvc-confirm-body';

  const msg = document.createElement('p');
  msg.className = 'vvc-confirm-message';
  msg.textContent = opts.message;
  body.appendChild(msg);

  if (opts.filenames.length > 0) {
    const list = document.createElement('ul');
    list.className = 'vvc-conflict-list';
    const visible = opts.filenames.slice(0, 4);
    visible.forEach((name) => {
      const li = document.createElement('li');
      li.textContent = name;
      list.appendChild(li);
    });
    if (opts.filenames.length > visible.length) {
      const more = document.createElement('li');
      more.textContent = `+ ${opts.filenames.length - visible.length} more`;
      list.appendChild(more);
    }
    body.appendChild(list);
  }

  const footer = document.createElement('div');
  footer.className = 'vvc-modal__footer';

  let modal: ModalHandle | null = null;
  let resolved = false;

  const finish = (choice: ConflictResolution): void => {
    if (resolved) return;
    resolved = true;
    modal?.close();
    opts.onResolve(choice);
  };

  const cancelBtn = createButton({
    label: 'Cancel',
    variant: 'ghost',
    onClick: () => finish('cancel'),
  });

  const keepBothBtn = createButton({
    label: 'Keep Both',
    variant: 'ghost',
    onClick: () => finish('keep_both'),
  });

  footer.append(cancelBtn.el, keepBothBtn.el);

  if (opts.allowSkip) {
    const skipBtn = createButton({
      label: 'Skip Existing',
      variant: 'ghost',
      onClick: () => finish('skip'),
    });
    footer.appendChild(skipBtn.el);
  }

  const replaceBtn = createButton({
    label: 'Replace',
    variant: 'sm',
    onClick: () => finish('replace'),
  });
  replaceBtn.el.classList.add('vvc-btn--danger');
  footer.appendChild(replaceBtn.el);

  modal = createModal({
    title: opts.title,
    body,
    footer,
    onClose: () => {
      if (!resolved) {
        resolved = true;
        opts.onResolve('cancel');
      }
    },
  });

  return modal;
}
