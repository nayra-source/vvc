import { icon } from '../icons/sprite';

export interface NumberStepperOptions {
  label: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  unit?: string;
  onChange?: (value: number) => void;
}

export interface NumberStepperHandle {
  el: HTMLElement;
  getValue: () => number;
  setValue: (value: number, notify?: boolean) => void;
}

export function createNumberStepper(opts: NumberStepperOptions): NumberStepperHandle {
  const step = opts.step ?? 1;
  let current = Math.max(opts.min, Math.min(opts.max, opts.value));

  const el = document.createElement('div');
  el.className = 'vvc-stepper';

  const lbl = document.createElement('span');
  lbl.className = 'vvc-stepper-label';
  lbl.textContent = opts.label;

  const ctrl = document.createElement('div');
  ctrl.className = 'vvc-stepper-ctrl';
  ctrl.setAttribute('role', 'spinbutton');
  ctrl.setAttribute('aria-label', opts.label);
  ctrl.setAttribute('aria-valuemin', String(opts.min));
  ctrl.setAttribute('aria-valuemax', String(opts.max));
  ctrl.tabIndex = 0;

  const decBtn = document.createElement('button');
  decBtn.type = 'button';
  decBtn.className = 'vvc-stepper-btn';
  decBtn.setAttribute('aria-label', `Decrease ${opts.label}`);
  decBtn.appendChild(icon('minus', 14));

  const valEl = document.createElement('span');
  valEl.className = 'vvc-stepper-val mono';

  const incBtn = document.createElement('button');
  incBtn.type = 'button';
  incBtn.className = 'vvc-stepper-btn';
  incBtn.setAttribute('aria-label', `Increase ${opts.label}`);
  incBtn.appendChild(icon('plus', 14));

  ctrl.append(decBtn, valEl, incBtn);
  el.append(lbl, ctrl);

  const render = (): void => {
    valEl.textContent = opts.unit ? `${current}${opts.unit}` : String(current);
    ctrl.setAttribute('aria-valuenow', String(current));
    decBtn.disabled = current <= opts.min;
    incBtn.disabled = current >= opts.max;
  };

  const setValue = (next: number, notify = false): void => {
    const clamped = Math.max(opts.min, Math.min(opts.max, next));
    if (clamped !== current) {
      current = clamped;
      render();
      if (notify) {
        opts.onChange?.(current);
      }
    }
  };

  decBtn.addEventListener('click', () => setValue(current - step, true));
  incBtn.addEventListener('click', () => setValue(current + step, true));

  ctrl.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowUp' || e.key === 'ArrowRight') {
      e.preventDefault();
      setValue(current + step, true);
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') {
      e.preventDefault();
      setValue(current - step, true);
    }
  });

  render();
  return { el, getValue: () => current, setValue };
}
