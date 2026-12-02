export type ButtonVariant = 'primary' | 'sm' | 'export' | 'ghost' | 'link';

export interface ButtonOptions {
  label: string;
  variant?: ButtonVariant;
  disabled?: boolean;
  ariaLabel?: string;
  id?: string;
  type?: 'button' | 'submit';
  onClick?: (e: MouseEvent) => void;
}

export interface ButtonHandle {
  el: HTMLButtonElement;
  setLabel: (label: string) => void;
  setDisabled: (disabled: boolean) => void;
}

export function createButton(opts: ButtonOptions): ButtonHandle {
  const btn = document.createElement('button');
  btn.type = opts.type ?? 'button';
  const variant = opts.variant ?? 'primary';
  btn.className = `vvc-btn vvc-btn--${variant}`;
  btn.textContent = opts.label;
  btn.disabled = Boolean(opts.disabled);
  if (opts.id) {
    btn.id = opts.id;
  }
  if (opts.ariaLabel) {
    btn.setAttribute('aria-label', opts.ariaLabel);
  }
  if (opts.onClick) {
    btn.addEventListener('click', opts.onClick);
  }

  return {
    el: btn,
    setLabel: (label: string) => {
      btn.textContent = label;
    },
    setDisabled: (disabled: boolean) => {
      btn.disabled = disabled;
    },
  };
}
