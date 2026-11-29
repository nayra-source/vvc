import { icon, type IconName } from '../icons/sprite';
import { attachTooltip } from './Tooltip';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'icon';
export type ButtonSize = 'sm' | 'md' | 'lg';

export interface ButtonOptions {
  label?: string;
  variant?: ButtonVariant;
  size?: ButtonSize;
  iconName?: IconName;
  ariaLabel?: string;
  tooltip?: string;
  disabled?: boolean;
  disabledReason?: string;
  loading?: boolean;
  onClick?: () => void;
}

export interface ButtonHandle {
  el: HTMLButtonElement;
  setDisabled: (disabled: boolean, reason?: string) => void;
  setLoading: (loading: boolean) => void;
  setLabel: (label: string) => void;
}

export function createButton(opts: ButtonOptions): ButtonHandle {
  const variant = opts.variant ?? 'secondary';
  const size = opts.size ?? 'md';
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = `btn btn--${variant} btn--${size}`;

  if (opts.ariaLabel) {
    btn.setAttribute('aria-label', opts.ariaLabel);
  } else if (variant === 'icon' && opts.tooltip) {
    btn.setAttribute('aria-label', opts.tooltip);
  }

  let iconEl = opts.iconName ? icon(opts.iconName, size === 'sm' ? 14 : 16) : null;
  const labelEl = document.createElement('span');
  labelEl.className = 'btn-label';
  if (opts.label) {
    labelEl.textContent = opts.label;
  }

  const syncContent = (loading: boolean): void => {
    btn.replaceChildren();
    if (loading) {
      const spin = icon('refresh', size === 'sm' ? 14 : 16);
      spin.classList.add('is-spinning');
      btn.appendChild(spin);
    } else if (iconEl) {
      btn.appendChild(iconEl);
    }
    if (labelEl.textContent) {
      btn.appendChild(labelEl);
    }
  };

  syncContent(Boolean(opts.loading));

  let baseTooltip = opts.tooltip ?? '';
  let disabledReason = opts.disabledReason ?? '';
  const tt = attachTooltip(btn, opts.disabled && disabledReason ? disabledReason : baseTooltip);

  const applyDisabled = (disabled: boolean, reason?: string): void => {
    if (reason !== undefined) {
      disabledReason = reason;
    }
    btn.disabled = disabled;
    btn.setAttribute('aria-disabled', disabled ? 'true' : 'false');
    tt.setText(disabled && disabledReason ? disabledReason : baseTooltip);
  };

  applyDisabled(Boolean(opts.disabled), opts.disabledReason);

  if (opts.onClick) {
    btn.addEventListener('click', () => {
      if (!btn.disabled) {
        opts.onClick?.();
      }
    });
  }

  return {
    el: btn,
    setDisabled: applyDisabled,
    setLoading: (loading: boolean) => {
      btn.classList.toggle('is-loading', loading);
      btn.setAttribute('aria-busy', loading ? 'true' : 'false');
      syncContent(loading);
    },
    setLabel: (label: string) => {
      labelEl.textContent = label;
      syncContent(btn.classList.contains('is-loading'));
    },
  };
}
