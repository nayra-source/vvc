export interface FieldOptions {
  label: string;
  value?: string;
  placeholder?: string;
  unit?: string;
  helper?: string;
  error?: string;
  onChange?: (value: string) => void;
}

export interface FieldHandle {
  el: HTMLElement;
  input: HTMLInputElement;
  setValue: (value: string) => void;
  setError: (error: string | null) => void;
}

let fieldCounter = 0;

export function createField(opts: FieldOptions): FieldHandle {
  const id = `vvc-field-${++fieldCounter}`;
  const el = document.createElement('div');
  el.className = 'vvc-field';

  const label = document.createElement('label');
  label.className = 'vvc-field-label';
  label.htmlFor = id;
  label.textContent = opts.label;

  const row = document.createElement('div');
  row.className = 'vvc-field-row';

  const input = document.createElement('input');
  input.id = id;
  input.type = 'text';
  input.className = 'vvc-input';
  input.value = opts.value ?? '';
  if (opts.placeholder) {
    input.placeholder = opts.placeholder;
  }
  row.appendChild(input);

  if (opts.unit) {
    const unitEl = document.createElement('span');
    unitEl.className = 'vvc-field-unit';
    unitEl.textContent = opts.unit;
    row.appendChild(unitEl);
  }

  const helperEl = document.createElement('div');
  helperEl.className = 'vvc-field-helper';
  if (opts.helper) {
    helperEl.textContent = opts.helper;
  } else {
    helperEl.hidden = true;
  }

  const errEl = document.createElement('div');
  errEl.className = 'vvc-field-error';
  errEl.setAttribute('role', 'alert');
  if (opts.error) {
    errEl.textContent = opts.error;
    el.classList.add('has-error');
  } else {
    errEl.hidden = true;
  }

  el.append(label, row, helperEl, errEl);

  if (opts.onChange) {
    input.addEventListener('input', () => opts.onChange?.(input.value));
  }

  return {
    el,
    input,
    setValue: (v: string) => {
      input.value = v;
    },
    setError: (err: string | null) => {
      const msg = err ?? '';
      errEl.textContent = msg;
      errEl.hidden = msg.length === 0;
      el.classList.toggle('has-error', msg.length > 0);
    },
  };
}
