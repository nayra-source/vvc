export function attachTooltip(target: HTMLElement, text: string): { setText: (next: string) => void } {
  let current = text;
  if (current) {
    target.setAttribute('title', current);
  }
  return {
    setText(next: string) {
      current = next;
      if (current) {
        target.setAttribute('title', current);
      } else {
        target.removeAttribute('title');
      }
    },
  };
}
