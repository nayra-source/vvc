import { icon } from '../icons/sprite';

export interface SelectOption {
  value: string;
  label: string;
}

export interface SelectOptions {
  label: string;
  options: SelectOption[];
  value: string;
  includeAuto?: boolean;
  onChange?: (value: string) => void;
}

export interface SelectHandle {
  el: HTMLElement;
  getValue: () => string;
  setValue: (value: string) => void;
}

let selectCounter = 0;

export function createSelect(opts: SelectOptions): SelectHandle {
  const triggerId = `vvc-select-${++selectCounter}`;
  const allOptions: SelectOption[] = opts.includeAuto
    ? [{ value: 'auto', label: 'Auto (Detect)' }, ...opts.options.filter((o) => o.value !== 'auto')]
    : [...opts.options];

  let current = opts.value;
  let open = false;

  const el = document.createElement('div');
  el.className = 'vvc-select';

  const labelEl = document.createElement('label');
  labelEl.className = 'vvc-field-label';
  labelEl.htmlFor = triggerId;
  labelEl.textContent = opts.label;

  const trigger = document.createElement('button');
  trigger.id = triggerId;
  trigger.type = 'button';
  trigger.className = 'vvc-select-trigger';
  trigger.setAttribute('aria-haspopup', 'listbox');
  trigger.setAttribute('aria-label', opts.label);

  const labelSpan = document.createElement('span');
  labelSpan.className = 'vvc-select-value';
  const chev = icon('chevrons', 14);
  trigger.append(labelSpan, chev);

  const panel = document.createElement('div');
  panel.className = 'vvc-select-panel';
  panel.hidden = true;

  const search = document.createElement('input');
  search.type = 'search';
  search.className = 'vvc-input vvc-select-search';
  search.placeholder = 'Search…';
  search.setAttribute('aria-label', `Search ${opts.label}`);

  const list = document.createElement('div');
  list.className = 'vvc-select-list';
  list.setAttribute('role', 'listbox');

  panel.append(search, list);
  el.append(labelEl, trigger, panel);

  const syncLabel = (): void => {
    const found = allOptions.find((o) => o.value === current);
    labelSpan.textContent = found ? found.label : current;
  };

  const close = (): void => {
    open = false;
    panel.hidden = true;
    trigger.setAttribute('aria-expanded', 'false');
  };

  const renderList = (query: string): void => {
    const q = query.trim().toLowerCase();
    const filtered = q ? allOptions.filter((o) => o.label.toLowerCase().includes(q) || o.value.toLowerCase().includes(q)) : allOptions;
    list.replaceChildren();
    filtered.forEach((opt) => {
      const item = document.createElement('button');
      item.type = 'button';
      item.className = `vvc-select-item ${opt.value === current ? 'is-selected' : ''}`;
      item.setAttribute('role', 'option');
      item.setAttribute('aria-selected', opt.value === current ? 'true' : 'false');
      item.textContent = opt.label;
      item.addEventListener('click', () => {
        current = opt.value;
        syncLabel();
        close();
        trigger.focus();
        opts.onChange?.(current);
      });
      list.appendChild(item);
    });
  };

  trigger.addEventListener('click', () => {
    open = !open;
    panel.hidden = !open;
    trigger.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) {
      search.value = '';
      renderList('');
      search.focus();
    }
  });

  search.addEventListener('input', () => renderList(search.value));
  panel.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      close();
      trigger.focus();
    }
  });

  document.addEventListener('click', (e) => {
    if (open && !el.contains(e.target as Node)) {
      close();
    }
  });

  syncLabel();
  return {
    el,
    getValue: () => current,
    setValue: (v: string) => {
      current = v;
      syncLabel();
    },
  };
}
