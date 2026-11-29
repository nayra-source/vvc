export interface MenuItem {
  id: string;
  label: string;
  onSelect: () => void;
}

export interface MenuOptions {
  anchor: HTMLElement;
  items: MenuItem[];
  label: string;
}

export function createMenu(opts: MenuOptions): { el: HTMLElement; close: () => void } {
  let isOpen = false;
  const el = document.createElement('div');
  el.className = 'vvc-menu';
  el.setAttribute('role', 'menu');
  el.setAttribute('aria-label', opts.label);
  el.hidden = true;

  const buttons: HTMLButtonElement[] = [];

  const close = (): void => {
    isOpen = false;
    el.hidden = true;
    opts.anchor.setAttribute('aria-expanded', 'false');
  };

  opts.items.forEach((item, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'vvc-menu-item';
    btn.setAttribute('role', 'menuitem');
    btn.tabIndex = idx === 0 ? 0 : -1;
    btn.textContent = item.label;
    btn.addEventListener('click', () => {
      close();
      item.onSelect();
    });
    btn.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        buttons[(idx + 1) % buttons.length]?.focus();
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        buttons[(idx - 1 + buttons.length) % buttons.length]?.focus();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        close();
        opts.anchor.focus();
      }
    });
    buttons.push(btn);
    el.appendChild(btn);
  });

  opts.anchor.setAttribute('aria-haspopup', 'menu');
  opts.anchor.setAttribute('aria-expanded', 'false');
  opts.anchor.addEventListener('click', (e) => {
    e.stopPropagation();
    isOpen = !isOpen;
    el.hidden = !isOpen;
    opts.anchor.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    if (isOpen) {
      buttons[0]?.focus();
    }
  });

  document.addEventListener('click', (e) => {
    if (isOpen && !el.contains(e.target as Node) && !opts.anchor.contains(e.target as Node)) {
      close();
    }
  });

  return { el, close };
}

export function openContextMenu(x: number, y: number, label: string, items: MenuItem[]): () => void {
  document.querySelectorAll('.vvc-context-menu').forEach((n) => n.remove());

  const el = document.createElement('div');
  el.className = 'vvc-menu vvc-context-menu';
  el.setAttribute('role', 'menu');
  el.setAttribute('aria-label', label);
  el.style.position = 'fixed';
  el.style.left = `${Math.max(8, Math.min(window.innerWidth - 200, x))}px`;
  el.style.top = `${Math.max(8, Math.min(window.innerHeight - 140, y))}px`;
  el.style.zIndex = '1000';

  const close = (): void => {
    el.remove();
    document.removeEventListener('click', onDocClick);
    document.removeEventListener('keydown', onDocKey);
  };
  const onDocClick = (ev: MouseEvent): void => {
    if (!el.contains(ev.target as Node)) close();
  };
  const onDocKey = (ev: KeyboardEvent): void => {
    if (ev.key === 'Escape') close();
  };

  items.forEach((item) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'vvc-menu-item';
    btn.setAttribute('role', 'menuitem');
    btn.textContent = item.label;
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      close();
      item.onSelect();
    });
    el.appendChild(btn);
  });

  document.body.appendChild(el);
  setTimeout(() => {
    document.addEventListener('click', onDocClick);
    document.addEventListener('keydown', onDocKey);
  }, 0);
  return close;
}
