export interface PopoverOptions {
  anchor: HTMLElement;
  content: HTMLElement;
  label: string;
}

export interface PopoverHandle {
  el: HTMLElement;
  open: () => void;
  close: () => void;
  toggle: () => void;
}

export function createPopover(opts: PopoverOptions): PopoverHandle {
  let isOpen = false;
  const el = document.createElement('div');
  el.className = 'vvc-popover';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-label', opts.label);
  el.hidden = true;
  el.appendChild(opts.content);

  const close = (): void => {
    isOpen = false;
    el.hidden = true;
    opts.anchor.setAttribute('aria-expanded', 'false');
  };

  const open = (): void => {
    isOpen = true;
    el.hidden = false;
    opts.anchor.setAttribute('aria-expanded', 'true');
  };

  opts.anchor.setAttribute('aria-haspopup', 'dialog');
  opts.anchor.setAttribute('aria-expanded', 'false');
  opts.anchor.addEventListener('click', (e) => {
    e.stopPropagation();
    if (isOpen) {
      close();
    } else {
      open();
    }
  });

  el.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      close();
      opts.anchor.focus();
    }
  });

  document.addEventListener('click', (e) => {
    if (isOpen && !el.contains(e.target as Node) && !opts.anchor.contains(e.target as Node)) {
      close();
    }
  });

  return {
    el,
    open,
    close,
    toggle: () => (isOpen ? close() : open()),
  };
}
