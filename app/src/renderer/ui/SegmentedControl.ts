export interface SegmentedOption {
  value: string;
  label: string;
}

export interface SegmentedControlOptions {
  label: string;
  options: Array<string | SegmentedOption>;
  value: string;
  disabled?: boolean;
  onChange?: (value: string) => void;
}

export interface SegmentedControlHandle {
  el: HTMLElement;
  getValue: () => string;
  setValue: (value: string) => void;
  setDisabled: (disabled: boolean) => void;
}

export function createSegmentedControl(opts: SegmentedControlOptions): SegmentedControlHandle {
  const normalized: SegmentedOption[] = opts.options.map((o) =>
    typeof o === 'string' ? { value: o, label: o } : o,
  );
  let current = opts.value;
  let isDisabled = Boolean(opts.disabled);

  const el = document.createElement('div');
  el.className = 'vvc-segmented';
  el.setAttribute('role', 'radiogroup');
  el.setAttribute('aria-label', opts.label);

  const buttons: HTMLButtonElement[] = [];

  const sync = (): void => {
    buttons.forEach((btn, idx) => {
      const val = btn.dataset.value ?? '';
      const selected = val === current;
      btn.classList.toggle('is-selected', selected);
      btn.setAttribute('aria-checked', selected ? 'true' : 'false');
      btn.disabled = isDisabled;
      const anySelected = normalized.some((n) => n.value === current);
      btn.tabIndex = selected || (!anySelected && idx === 0) ? 0 : -1;
    });
  };

  normalized.forEach((opt, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'vvc-seg-btn';
    btn.setAttribute('role', 'radio');
    btn.dataset.value = opt.value;
    btn.textContent = opt.label;

    btn.addEventListener('click', () => {
      if (isDisabled || opt.value === current) {
        return;
      }
      current = opt.value;
      sync();
      opts.onChange?.(current);
    });

    btn.addEventListener('keydown', (e) => {
      if (isDisabled) {
        return;
      }
      let nextIdx = -1;
      if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
        nextIdx = (idx + 1) % buttons.length;
      } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
        nextIdx = (idx - 1 + buttons.length) % buttons.length;
      }
      if (nextIdx >= 0) {
        e.preventDefault();
        const nextBtn = buttons[nextIdx];
        if (nextBtn) {
          nextBtn.focus();
          const nextVal = nextBtn.dataset.value ?? '';
          if (nextVal !== current) {
            current = nextVal;
            sync();
            opts.onChange?.(current);
          }
        }
      }
    });

    buttons.push(btn);
    el.appendChild(btn);
  });

  sync();

  return {
    el,
    getValue: () => current,
    setValue: (val: string) => {
      current = val;
      sync();
    },
    setDisabled: (disabled: boolean) => {
      isDisabled = disabled;
      sync();
    },
  };
}
