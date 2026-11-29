export interface CardOptions {
  title?: string;
  subtitle?: string;
  className?: string;
}

export interface CardHandle {
  el: HTMLElement;
  body: HTMLElement;
}

export function createCard(opts: CardOptions = {}): CardHandle {
  const el = document.createElement('section');
  el.className = `vvc-card ${opts.className ?? ''}`.trim();

  if (opts.title) {
    const header = document.createElement('div');
    header.className = 'vvc-card-header';

    const titleEl = document.createElement('h3');
    titleEl.className = 'vvc-card-title';
    titleEl.textContent = opts.title;
    header.appendChild(titleEl);

    if (opts.subtitle) {
      const subEl = document.createElement('p');
      subEl.className = 'vvc-card-subtitle';
      subEl.textContent = opts.subtitle;
      header.appendChild(subEl);
    }
    el.appendChild(header);
  }

  const body = document.createElement('div');
  body.className = 'vvc-card-body';
  el.appendChild(body);

  return { el, body };
}
