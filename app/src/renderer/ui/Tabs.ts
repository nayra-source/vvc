export interface TabDef {
  id: string;
  label: string;
}

export function createTabs(
  tabs: TabDef[],
  activeId: string,
  onChange: (id: string) => void,
): { el: HTMLElement; setActive: (id: string) => void } {
  let current = activeId;
  const el = document.createElement('div');
  el.className = 'vvc-tabs';
  el.setAttribute('role', 'tablist');

  const buttons: HTMLButtonElement[] = [];

  const sync = (): void => {
    buttons.forEach((btn, idx) => {
      const sel = btn.dataset.tabId === current;
      btn.classList.toggle('is-active', sel);
      btn.setAttribute('aria-selected', sel ? 'true' : 'false');
      btn.tabIndex = sel || (!tabs.some((t) => t.id === current) && idx === 0) ? 0 : -1;
    });
  };

  tabs.forEach((t, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'vvc-tab-btn';
    btn.setAttribute('role', 'tab');
    btn.dataset.tabId = t.id;
    btn.textContent = t.label;

    btn.addEventListener('click', () => {
      current = t.id;
      sync();
      onChange(t.id);
    });

    btn.addEventListener('keydown', (e) => {
      let nextIdx = -1;
      if (e.key === 'ArrowRight') {
        nextIdx = (idx + 1) % buttons.length;
      } else if (e.key === 'ArrowLeft') {
        nextIdx = (idx - 1 + buttons.length) % buttons.length;
      }
      if (nextIdx >= 0) {
        e.preventDefault();
        const nextBtn = buttons[nextIdx];
        if (nextBtn) {
          nextBtn.focus();
          const nextId = nextBtn.dataset.tabId ?? '';
          current = nextId;
          sync();
          onChange(nextId);
        }
      }
    });

    buttons.push(btn);
    el.appendChild(btn);
  });

  sync();
  return {
    el,
    setActive: (id: string) => {
      current = id;
      sync();
    },
  };
}
