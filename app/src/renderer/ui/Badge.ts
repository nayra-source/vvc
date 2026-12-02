export type BadgeRating = 'great' | 'good';

export function createBadge(rating: BadgeRating): HTMLSpanElement {
  const span = document.createElement('span');
  span.className = `vvc-badge vvc-badge--${rating}`;
  span.textContent = rating === 'great' ? 'Great' : 'Good';
  return span;
}
