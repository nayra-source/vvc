export interface SliderOptions {
  label: string;
  min: number;
  max: number;
  step?: number;
  value: number;
  unit?: string;
  onChange?: (value: number) => void;
}

export interface SliderHandle {
  el: HTMLElement;
  getValue: () => number;
  setValue: (value: number) => void;
}

let sliderCounter = 0;

export function createSlider(opts: SliderOptions): SliderHandle {
  const id = `vvc-slider-${++sliderCounter}`;
  const el = document.createElement('div');
  el.className = 'vvc-slider';

  const top = document.createElement('div');
  top.className = 'vvc-slider-top';

  const label = document.createElement('label');
  label.htmlFor = id;
  label.className = 'vvc-slider-label';
  label.textContent = opts.label;

  const readout = document.createElement('span');
  readout.className = 'vvc-slider-val mono';

  top.append(label, readout);

  const input = document.createElement('input');
  input.id = id;
  input.type = 'range';
  input.className = 'vvc-range';
  input.min = String(opts.min);
  input.max = String(opts.max);
  input.step = String(opts.step ?? 1);
  input.value = String(opts.value);

  const updateReadout = (val: number): void => {
    readout.textContent = opts.unit ? `${val}${opts.unit}` : String(val);
    const span = opts.max - opts.min;
    const pct = span > 0 ? Math.max(0, Math.min(100, ((val - opts.min) / span) * 100)) : 0;
    input.style.setProperty('--slider-pct', `${pct}%`);
  };
  updateReadout(opts.value);

  input.addEventListener('input', () => {
    const num = Number(input.value);
    updateReadout(num);
    opts.onChange?.(num);
  });

  el.append(top, input);

  return {
    el,
    getValue: () => Number(input.value),
    setValue: (val: number) => {
      input.value = String(val);
      updateReadout(val);
    },
  };
}
