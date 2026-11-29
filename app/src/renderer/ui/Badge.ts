export type BadgeKind = 'neutral' | 'accent' | 'ok' | 'warn' | 'danger';

export function createBadge(text: string, kind: BadgeKind = 'neutral'): HTMLSpanElement {
  const span = document.createElement('span');
  span.className = `vvc-badge vvc-badge--${kind}`;
  span.textContent = text;
  return span;
}
