export interface VirtualListOptions<T> {
  items: T[];
  estimateRowHeight: number;
  getRowHeight?: (item: T, index: number) => number;
  renderRow: (item: T, index: number) => HTMLElement;
  ariaLabel?: string;
}

export interface VirtualListHandle<T> {
  el: HTMLElement;
  setItems: (items: T[]) => void;
}

export function createVirtualList<T>(opts: VirtualListOptions<T>): VirtualListHandle<T> {
  let items = [...opts.items];

  const scroller = document.createElement('div');
  scroller.className = 'vvc-virtual-list';
  scroller.tabIndex = 0;
  if (opts.ariaLabel) {
    scroller.setAttribute('aria-label', opts.ariaLabel);
  }

  const spacer = document.createElement('div');
  spacer.className = 'vvc-virtual-spacer';
  const viewport = document.createElement('div');
  viewport.className = 'vvc-virtual-viewport';

  spacer.appendChild(viewport);
  scroller.appendChild(spacer);

  const offsets: number[] = [];
  const heights: number[] = [];
  let totalHeight = 0;

  const measureAll = (): void => {
    offsets.length = 0;
    heights.length = 0;
    let y = 0;
    for (let i = 0; i < items.length; i += 1) {
      const h = opts.getRowHeight ? opts.getRowHeight(items[i]!, i) : opts.estimateRowHeight;
      offsets.push(y);
      heights.push(h);
      y += h;
    }
    totalHeight = y;
    spacer.style.height = `${totalHeight}px`;
  };

  const renderVisible = (): void => {
    const scrollTop = scroller.scrollTop;
    const viewH = scroller.clientHeight || 400;
    const overscan = 4;

    let start = 0;
    while (start < items.length && (offsets[start] ?? 0) + (heights[start] ?? 0) < scrollTop) {
      start += 1;
    }
    start = Math.max(0, start - overscan);

    let end = start;
    while (end < items.length && (offsets[end] ?? 0) < scrollTop + viewH) {
      end += 1;
    }
    end = Math.min(items.length, end + overscan);

    viewport.style.transform = `translateY(${offsets[start] ?? 0}px)`;
    const frag = document.createDocumentFragment();
    for (let i = start; i < end; i += 1) {
      frag.appendChild(opts.renderRow(items[i]!, i));
    }
    viewport.replaceChildren(frag);
  };

  scroller.addEventListener('scroll', () => renderVisible(), { passive: true });

  measureAll();
  renderVisible();

  return {
    el: scroller,
    setItems: (next: T[]) => {
      const prevTop = scroller.scrollTop;
      items = [...next];
      measureAll();
      scroller.scrollTop = prevTop;
      renderVisible();
    },
  };
}
