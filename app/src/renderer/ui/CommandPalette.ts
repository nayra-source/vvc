import { createKbd } from './Kbd';

export interface PaletteCommand {
  id: string;
  label: string;
  shortcut?: string;
  run: () => void;
}

export interface CommandPaletteHandle {
  open: () => void;
  close: () => void;
}

function fuzzyMatch(query: string, target: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) {
    return true;
  }
  const t = target.toLowerCase();
  let qi = 0;
  for (let ti = 0; ti < t.length && qi < q.length; ti += 1) {
    if (t[ti] === q[qi]) {
      qi += 1;
    }
  }
  return qi === q.length;
}

export function createCommandPalette(getCommands: () => PaletteCommand[]): CommandPaletteHandle {
  const backdrop = document.createElement('div');
  backdrop.className = 'vvc-modal-backdrop';
  backdrop.hidden = true;

  const box = document.createElement('div');
  box.className = 'vvc-palette';
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-modal', 'true');
  box.setAttribute('aria-label', 'Command Palette');

  const input = document.createElement('input');
  input.type = 'search';
  input.className = 'vvc-input vvc-palette-input';
  input.placeholder = 'Type a command…';
  input.setAttribute('aria-label', 'Search commands');

  const list = document.createElement('div');
  list.className = 'vvc-palette-list';
  list.setAttribute('role', 'listbox');

  box.append(input, list);
  backdrop.appendChild(box);
  document.body.appendChild(backdrop);

  let activeIdx = 0;
  let filtered: PaletteCommand[] = [];

  const close = (): void => {
    backdrop.hidden = true;
  };

  const render = (): void => {
    filtered = getCommands().filter((c) => fuzzyMatch(input.value, c.label));
    if (activeIdx >= filtered.length) {
      activeIdx = 0;
    }
    list.replaceChildren();
    filtered.forEach((cmd, idx) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `vvc-palette-item ${idx === activeIdx ? 'is-active' : ''}`;
      btn.setAttribute('role', 'option');
      btn.setAttribute('aria-selected', idx === activeIdx ? 'true' : 'false');

      const lbl = document.createElement('span');
      lbl.textContent = cmd.label;
      btn.appendChild(lbl);

      if (cmd.shortcut) {
        btn.appendChild(createKbd(cmd.shortcut));
      }

      btn.addEventListener('click', () => {
        close();
        cmd.run();
      });
      list.appendChild(btn);
    });
  };

  const open = (): void => {
    backdrop.hidden = false;
    input.value = '';
    activeIdx = 0;
    render();
    input.focus();
  };

  input.addEventListener('input', () => {
    activeIdx = 0;
    render();
  });

  box.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      close();
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (filtered.length > 0) {
        activeIdx = (activeIdx + 1) % filtered.length;
        render();
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (filtered.length > 0) {
        activeIdx = (activeIdx - 1 + filtered.length) % filtered.length;
        render();
      }
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const cmd = filtered[activeIdx];
      if (cmd) {
        close();
        cmd.run();
      }
    }
  });

  backdrop.addEventListener('click', (e) => {
    if (e.target === backdrop) {
      close();
    }
  });

  return { open, close };
}
