export interface DurationPreset {
  id: string;
  label: string;
  min: number;
  max: number;
}

export interface ChipGroupOptions {
  label: string;
  presets: DurationPreset[];
  min: number;
  max: number;
  onSelect: (preset: DurationPreset) => void;
}

export interface ChipGroupHandle {
  el: HTMLElement;
  setRange: (min: number, max: number) => void;
}

export function createChipGroup(opts: ChipGroupOptions): ChipGroupHandle {
  let curMin = opts.min;
  let curMax = opts.max;

  const el = document.createElement('div');
  el.className = 'vvc-chip-group';
  el.setAttribute('role', 'radiogroup');
  el.setAttribute('aria-label', opts.label);

  const buttons: HTMLButtonElement[] = [];

  const customBadge = document.createElement('span');
  customBadge.className = 'vvc-badge vvc-badge--warn';
  customBadge.textContent = 'Custom';

  const sync = (): void => {
    const matched = opts.presets.find((p) => p.min === curMin && p.max === curMax);
    buttons.forEach((btn, idx) => {
      const isMatch = matched ? btn.dataset.presetId === matched.id : false;
      btn.classList.toggle('is-selected', isMatch);
      btn.setAttribute('aria-checked', isMatch ? 'true' : 'false');
      btn.tabIndex = isMatch || (!matched && idx === 0) ? 0 : -1;
    });
    customBadge.hidden = Boolean(matched);
  };

  opts.presets.forEach((preset, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'vvc-preset-chip';
    btn.setAttribute('role', 'radio');
    btn.dataset.presetId = preset.id;
    btn.textContent = preset.label;

    btn.addEventListener('click', () => {
      curMin = preset.min;
      curMax = preset.max;
      sync();
      opts.onSelect(preset);
    });

    btn.addEventListener('keydown', (e) => {
      let nextIdx = -1;
      if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
        nextIdx = (idx + 1) % buttons.length;
      } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
        nextIdx = (idx - 1 + buttons.length) % buttons.length;
      }
      if (nextIdx >= 0) {
        e.preventDefault();
        buttons[nextIdx]?.focus();
      }
    });

    buttons.push(btn);
    el.appendChild(btn);
  });

  el.appendChild(customBadge);
  sync();

  return {
    el,
    setRange: (min: number, max: number) => {
      curMin = min;
      curMax = max;
      sync();
    },
  };
}
