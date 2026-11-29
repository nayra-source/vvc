export interface SplitPaneOptions {
  direction?: 'horizontal' | 'vertical';
  defaultRatio?: number;
  storageKey?: string;
  first: HTMLElement;
  second: HTMLElement;
}

export function createSplitPane(opts: SplitPaneOptions): HTMLElement {
  const dir = opts.direction ?? 'horizontal';
  const defaultRatio = opts.defaultRatio ?? 0.5;
  let ratio = defaultRatio;

  if (opts.storageKey) {
    try {
      const saved = window.localStorage.getItem(opts.storageKey);
      if (saved) {
        const parsed = Number.parseFloat(saved);
        if (!Number.isNaN(parsed) && parsed >= 0.15 && parsed <= 0.85) {
          ratio = parsed;
        }
      }
    } catch {
      // Ignore storage errors
    }
  }

  const el = document.createElement('div');
  el.className = `vvc-split vvc-split--${dir}`;

  const paneA = document.createElement('div');
  paneA.className = 'vvc-split-pane';
  paneA.appendChild(opts.first);

  const handle = document.createElement('div');
  handle.className = 'vvc-split-handle';
  handle.setAttribute('role', 'separator');
  handle.setAttribute('aria-orientation', dir === 'horizontal' ? 'vertical' : 'horizontal');
  handle.tabIndex = 0;

  const paneB = document.createElement('div');
  paneB.className = 'vvc-split-pane';
  paneB.appendChild(opts.second);

  el.append(paneA, handle, paneB);

  const applyRatio = (next: number): void => {
    ratio = Math.max(0.15, Math.min(0.85, next));
    const pct = `${(ratio * 100).toFixed(2)}%`;
    paneA.style.flexBasis = pct;
    if (opts.storageKey) {
      try {
        window.localStorage.setItem(opts.storageKey, String(ratio));
      } catch {
        // Ignore storage errors
      }
    }
  };

  applyRatio(ratio);

  handle.addEventListener('dblclick', () => applyRatio(defaultRatio));

  handle.addEventListener('mousedown', (downEvt) => {
    downEvt.preventDefault();
    const rect = el.getBoundingClientRect();
    const onMove = (moveEvt: MouseEvent): void => {
      const pos = dir === 'horizontal' ? moveEvt.clientX - rect.left : moveEvt.clientY - rect.top;
      const total = dir === 'horizontal' ? rect.width : rect.height;
      if (total > 0) {
        applyRatio(pos / total);
      }
    };
    const onUp = (): void => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  });

  return el;
}
