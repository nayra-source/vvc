export interface ProgressRingHandle {
  el: HTMLDivElement;
  setProgress: (percent: number) => void;
}

let ringGradCounter = 0;

export function createProgressRing(initialPercent = 0): ProgressRingHandle {
  ringGradCounter += 1;
  const gradId = `vvc-ring-grad-${ringGradCounter}`;

  const wrap = document.createElement('div');
  wrap.className = 'progress-ring';

  const size = 148;
  const strokeWidth = 10;
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;

  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', `0 0 ${size} ${size}`);
  svg.setAttribute('class', 'progress-ring__svg');
  svg.setAttribute('aria-hidden', 'true');

  const defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs');
  const grad = document.createElementNS('http://www.w3.org/2000/svg', 'linearGradient');
  grad.setAttribute('id', gradId);
  grad.setAttribute('x1', '0%');
  grad.setAttribute('y1', '0%');
  grad.setAttribute('x2', '100%');
  grad.setAttribute('y2', '100%');

  const stop1 = document.createElementNS('http://www.w3.org/2000/svg', 'stop');
  stop1.setAttribute('offset', '0%');
  stop1.setAttribute('stop-color', 'var(--accent-hi)');

  const stop2 = document.createElementNS('http://www.w3.org/2000/svg', 'stop');
  stop2.setAttribute('offset', '100%');
  stop2.setAttribute('stop-color', 'var(--accent-lo)');

  grad.append(stop1, stop2);
  defs.appendChild(grad);

  const track = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
  track.setAttribute('cx', String(size / 2));
  track.setAttribute('cy', String(size / 2));
  track.setAttribute('r', String(radius));
  track.setAttribute('class', 'progress-ring__track');

  const fill = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
  fill.setAttribute('cx', String(size / 2));
  fill.setAttribute('cy', String(size / 2));
  fill.setAttribute('r', String(radius));
  fill.setAttribute('class', 'progress-ring__fill');
  fill.setAttribute('stroke', `url(#${gradId})`);
  fill.setAttribute('stroke-dasharray', String(circumference));

  svg.append(defs, track, fill);

  const label = document.createElement('div');
  label.className = 'progress-ring__text';
  label.setAttribute('aria-live', 'polite');

  wrap.append(svg, label);

  const setProgress = (percent: number): void => {
    const clamped = Math.max(0, Math.min(100, Math.round(percent)));
    const offset = circumference * (1 - clamped / 100);
    fill.style.strokeDashoffset = String(offset);
    fill.setAttribute('stroke-dashoffset', String(offset));
    label.textContent = `${clamped}%`;
  };

  setProgress(initialPercent);

  return { el: wrap, setProgress };
}
