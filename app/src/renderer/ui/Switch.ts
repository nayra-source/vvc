import { attachTooltip } from './Tooltip';

export interface SwitchOptions {
  label: string;
  helper?: string;
  checked: boolean;
  disabled?: boolean;
  disabledReason?: string;
  onChange?: (checked: boolean) => void;
}

export interface SwitchHandle {
  el: HTMLElement;
  getChecked: () => boolean;
  setChecked: (checked: boolean) => void;
  setDisabled: (disabled: boolean, reason?: string) => void;
}

export function createSwitch(opts: SwitchOptions): SwitchHandle {
  let checked = opts.checked;
  let disabled = Boolean(opts.disabled);
  let reason = opts.disabledReason ?? '';

  const el = document.createElement('div');
  el.className = 'vvc-switch-row';

  const textCol = document.createElement('div');
  textCol.className = 'vvc-switch-text';

  const lbl = document.createElement('span');
  lbl.className = 'vvc-switch-label';
  lbl.textContent = opts.label;
  textCol.appendChild(lbl);

  if (opts.helper) {
    const help = document.createElement('span');
    help.className = 'vvc-switch-helper';
    help.textContent = opts.helper;
    textCol.appendChild(help);
  }

  const reasonEl = document.createElement('span');
  reasonEl.className = 'vvc-switch-reason';
  textCol.appendChild(reasonEl);

  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'vvc-switch-btn';
  btn.setAttribute('role', 'switch');
  btn.setAttribute('aria-label', opts.label);

  const thumb = document.createElement('span');
  thumb.className = 'vvc-switch-thumb';
  btn.appendChild(thumb);

  const tt = attachTooltip(btn, disabled && reason ? reason : '');

  const sync = (): void => {
    btn.setAttribute('aria-checked', checked ? 'true' : 'false');
    btn.classList.toggle('is-checked', checked);
    btn.disabled = disabled;
    reasonEl.textContent = disabled && reason ? reason : '';
    reasonEl.hidden = !(disabled && reason);
    tt.setText(disabled && reason ? reason : '');
  };

  btn.addEventListener('click', () => {
    if (disabled) {
      return;
    }
    checked = !checked;
    sync();
    opts.onChange?.(checked);
  });

  el.append(textCol, btn);
  sync();

  return {
    el,
    getChecked: () => checked,
    setChecked: (val: boolean) => {
      checked = val;
      sync();
    },
    setDisabled: (dis: boolean, nextReason?: string) => {
      disabled = dis;
      if (nextReason !== undefined) {
        reason = nextReason;
      }
      sync();
    },
  };
}
