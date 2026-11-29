import { icon, type IconName } from '../icons/sprite';
import { createButton } from './Button';

export interface EmptyStateOptions {
  iconName?: IconName;
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
}

export function createEmptyState(opts: EmptyStateOptions): HTMLElement {
  const el = document.createElement('div');
  el.className = 'vvc-empty-state';

  if (opts.iconName) {
    const ico = icon(opts.iconName, 36);
    ico.classList.add('vvc-empty-icon');
    el.appendChild(ico);
  }

  const title = document.createElement('h3');
  title.className = 'vvc-empty-title';
  title.textContent = opts.title;

  const desc = document.createElement('p');
  desc.className = 'vvc-empty-desc';
  desc.textContent = opts.description;

  el.append(title, desc);

  if (opts.actionLabel && opts.onAction) {
    const btn = createButton({
      label: opts.actionLabel,
      variant: 'primary',
      onClick: opts.onAction,
    });
    el.appendChild(btn.el);
  }

  return el;
}
