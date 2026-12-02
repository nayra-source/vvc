export interface CardOptions {
  className?: string;
  id?: string;
}

export function createCard(opts: CardOptions = {}): HTMLDivElement {
  const el = document.createElement('div');
  el.className = opts.className ? `vvc-card ${opts.className}` : 'vvc-card';
  if (opts.id) {
    el.id = opts.id;
  }
  return el;
}
