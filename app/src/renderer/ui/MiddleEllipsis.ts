export function middleEllipsisText(full: string, maxChars = 42): string {
  if (full.length <= maxChars) {
    return full;
  }
  const suffixMatch = /(_\d{2}\.[a-zA-Z0-9]+|\.[a-zA-Z0-9]+)$/.exec(full);
  const tailLen = suffixMatch ? Math.max(suffixMatch[0].length + 4, 12) : 12;
  const headLen = Math.max(6, maxChars - tailLen - 1);
  return `${full.slice(0, headLen)}…${full.slice(full.length - tailLen)}`;
}

export function createMiddleEllipsis(fullText: string, maxChars = 42, className = ''): HTMLSpanElement {
  const span = document.createElement('span');
  span.className = `vvc-middle-ellipsis ${className}`.trim();
  span.textContent = middleEllipsisText(fullText, maxChars);
  span.title = fullText;
  span.dataset.fullText = fullText;
  return span;
}
