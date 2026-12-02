export interface CheckboxOptions {
  checked: boolean;
  ariaLabel: string;
  onChange: (checked: boolean) => void;
}

export interface CheckboxHandle {
  el: HTMLButtonElement;
  setChecked: (checked: boolean) => void;
}

export function createCheckbox(opts: CheckboxOptions): CheckboxHandle {
  let isChecked = opts.checked;
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.setAttribute('role', 'checkbox');
  btn.setAttribute('aria-label', opts.ariaLabel);

  const sync = (): void => {
    btn.setAttribute('aria-checked', String(isChecked));
    btn.className = `vvc-checkbox${isChecked ? ' is-checked' : ''}`;
    if (isChecked) {
      btn.innerHTML = `
        <svg viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
          <path d="M4 9.5L7.5 13L14 5.5" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
      `;
    } else {
      btn.replaceChildren();
    }
  };

  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    isChecked = !isChecked;
    sync();
    opts.onChange(isChecked);
  });

  sync();

  return {
    el: btn,
    setChecked: (checked: boolean) => {
      isChecked = checked;
      sync();
    },
  };
}
