export function createKbd(keys: string): HTMLElement {
  const kbd = document.createElement('kbd');
  kbd.className = 'vvc-kbd mono';
  kbd.textContent = keys;
  return kbd;
}
