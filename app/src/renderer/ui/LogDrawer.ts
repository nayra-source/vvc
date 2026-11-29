import { createButton } from './Button';

export interface LogEntry {
  level: string;
  text: string;
}

export interface LogDrawerHandle {
  el: HTMLElement;
  setOpen: (open: boolean) => void;
  setLogs: (logs: LogEntry[]) => void;
  append: (entry: LogEntry) => void;
  clear: () => void;
}

const MAX_LINES = 2000;

export function createLogDrawer(onCopy: (text: string) => void): LogDrawerHandle {
  const el = document.createElement('section');
  el.className = 'vvc-log-drawer';
  el.setAttribute('aria-label', 'Activity Log');
  el.hidden = true;

  const header = document.createElement('div');
  header.className = 'vvc-log-header';

  const title = document.createElement('span');
  title.className = 'vvc-log-title';
  title.textContent = 'Activity Log';

  const actions = document.createElement('div');
  actions.className = 'vvc-log-actions';

  const list = document.createElement('div');
  list.className = 'vvc-log-body mono';
  list.tabIndex = 0;
  list.setAttribute('role', 'log');

  let entries: LogEntry[] = [];

  const copyBtn = createButton({
    label: 'Copy',
    variant: 'ghost',
    size: 'sm',
    iconName: 'copy',
    onClick: () => {
      onCopy(entries.map((e) => e.text).join('\n'));
    },
  });

  const clearBtn = createButton({
    label: 'Clear',
    variant: 'ghost',
    size: 'sm',
    iconName: 'trash',
    onClick: () => {
      entries = [];
      list.replaceChildren();
    },
  });

  actions.append(copyBtn.el, clearBtn.el);
  header.append(title, actions);
  el.append(header, list);

  const makeRow = (entry: LogEntry): HTMLDivElement => {
    const row = document.createElement('div');
    const lvl = entry.level.toLowerCase();
    row.className = `vvc-log-line is-${lvl === 'warning' || lvl === 'warn' ? 'warn' : lvl === 'error' ? 'error' : 'info'}`;
    row.textContent = entry.text;
    return row;
  };

  return {
    el,
    setOpen: (open: boolean) => {
      el.hidden = !open;
    },
    setLogs: (next: LogEntry[]) => {
      const prevTop = list.scrollTop;
      entries = next.slice(-MAX_LINES);
      const frag = document.createDocumentFragment();
      entries.forEach((e) => frag.appendChild(makeRow(e)));
      list.replaceChildren(frag);
      list.scrollTop = prevTop;
    },
    append: (entry: LogEntry) => {
      entries.push(entry);
      if (entries.length > MAX_LINES) {
        entries.shift();
        list.firstElementChild?.remove();
      }
      list.appendChild(makeRow(entry));
      list.scrollTop = list.scrollHeight;
    },
    clear: () => {
      entries = [];
      list.replaceChildren();
    },
  };
}
