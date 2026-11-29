export function createSkeleton(width = '100%', height = '16px'): HTMLDivElement {
  const div = document.createElement('div');
  div.className = 'vvc-skeleton';
  div.style.width = width;
  div.style.height = height;
  div.setAttribute('aria-hidden', 'true');
  return div;
}
