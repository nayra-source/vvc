import { createPopover } from './Popover';

const DEFAULT_SWATCHES = ['#FFD400', '#00ABE4', '#FFFFFF', '#1E9E6A', '#D64550', '#0F2237'];

export interface ColorSwatchPickerOptions {
  label: string;
  value: string;
  swatches?: string[];
  onChange?: (hex: string) => void;
}

export interface ColorSwatchPickerHandle {
  el: HTMLElement;
  setValue: (hex: string) => void;
}

export function createColorSwatchPicker(opts: ColorSwatchPickerOptions): ColorSwatchPickerHandle {
  let current = opts.value;
  const swatches = opts.swatches ?? DEFAULT_SWATCHES;

  const el = document.createElement('div');
  el.className = 'vvc-color-picker';

  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.className = 'btn btn--secondary btn--sm vvc-color-trigger';
  trigger.setAttribute('aria-label', opts.label);

  const dot = document.createElement('span');
  dot.className = 'vvc-color-dot';
  dot.style.backgroundColor = current;

  const text = document.createElement('span');
  text.className = 'mono';
  text.textContent = current.toUpperCase();

  trigger.append(dot, text);

  const popBody = document.createElement('div');
  popBody.className = 'vvc-swatch-grid';

  const pop = createPopover({ anchor: trigger, content: popBody, label: opts.label });

  const setColor = (hex: string, notify: boolean): void => {
    current = hex;
    dot.style.backgroundColor = hex;
    text.textContent = hex.toUpperCase();
    if (notify) {
      opts.onChange?.(hex);
    }
  };

  swatches.forEach((hex) => {
    const sw = document.createElement('button');
    sw.type = 'button';
    sw.className = 'vvc-swatch-btn';
    sw.style.backgroundColor = hex;
    sw.setAttribute('aria-label', `Select color ${hex}`);
    sw.addEventListener('click', () => {
      setColor(hex, true);
      pop.close();
      trigger.focus();
    });
    popBody.appendChild(sw);
  });

  el.append(trigger, pop.el);
  return {
    el,
    setValue: (hex: string) => setColor(hex, false),
  };
}
