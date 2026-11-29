import { icon } from '../icons/sprite';

export interface SectionOptions {
  title: string;
  expanded?: boolean;
}

export interface SectionHandle {
  el: HTMLElement;
  body: HTMLElement;
  setExpanded: (expanded: boolean) => void;
}

export function createSection(opts: SectionOptions): SectionHandle {
  const el = document.createElement('section');
  el.className = 'vvc-section';

  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.className = 'vvc-section-header';

  const chev = icon('chevron-down', 14);
  chev.classList.add('vvc-section-chevron');
  const titleEl = document.createElement('span');
  titleEl.className = 'vvc-section-title';
  titleEl.textContent = opts.title;

  trigger.append(chev, titleEl);

  const body = document.createElement('div');
  body.className = 'vvc-section-body';

  el.append(trigger, body);

  let isExpanded = opts.expanded ?? true;
  const setExpanded = (expanded: boolean): void => {
    isExpanded = expanded;
    trigger.setAttribute('aria-expanded', expanded ? 'true' : 'false');
    el.classList.toggle('is-collapsed', !expanded);
    body.hidden = !expanded;
  };

  setExpanded(isExpanded);
  trigger.addEventListener('click', () => setExpanded(!isExpanded));

  return { el, body, setExpanded };
}
