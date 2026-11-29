export interface ProgressBarHandle {
  el: HTMLElement;
  setFraction: (fraction: number) => void;
}

export function createProgressBar(initial = 0, label = 'Progress'): ProgressBarHandle {
  const el = document.createElement('div');
  el.className = 'vvc-progress-bar';
  el.setAttribute('role', 'progressbar');
  el.setAttribute('aria-label', label);
  el.setAttribute('aria-valuemin', '0');
  el.setAttribute('aria-valuemax', '100');

  const fill = document.createElement('div');
  fill.className = 'vvc-progress-fill';
  el.appendChild(fill);

  const setFraction = (fraction: number): void => {
    const clamped = Math.max(0, Math.min(1, fraction));
    const pct = Math.round(clamped * 100);
    fill.style.width = `${pct}%`;
    el.setAttribute('aria-valuenow', String(pct));
  };

  setFraction(initial);
  return { el, setFraction };
}

export function createProgressRing(initial = 0, size = 28): { el: SVGSVGElement; setFraction: (f: number) => void } {
  const ns = 'http://www.w3.org/2000/svg';
  const r = 10;
  const circ = 2 * Math.PI * r;

  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('width', String(size));
  svg.setAttribute('height', String(size));
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.classList.add('vvc-progress-ring');

  const track = document.createElementNS(ns, 'circle');
  track.setAttribute('cx', '12');
  track.setAttribute('cy', '12');
  track.setAttribute('r', String(r));
  track.setAttribute('fill', 'none');
  track.setAttribute('stroke', 'var(--line)');
  track.setAttribute('stroke-width', '2.5');

  const arc = document.createElementNS(ns, 'circle');
  arc.setAttribute('cx', '12');
  arc.setAttribute('cy', '12');
  arc.setAttribute('r', String(r));
  arc.setAttribute('fill', 'none');
  arc.setAttribute('stroke', 'var(--accent)');
  arc.setAttribute('stroke-width', '2.5');
  arc.setAttribute('stroke-linecap', 'round');
  arc.setAttribute('stroke-dasharray', String(circ));
  arc.setAttribute('transform', 'rotate(-90 12 12)');

  svg.append(track, arc);

  const setFraction = (f: number): void => {
    const clamped = Math.max(0, Math.min(1, f));
    arc.setAttribute('stroke-dashoffset', String(circ * (1 - clamped)));
  };

  setFraction(initial);
  return { el: svg, setFraction };
}

export interface TaskProgressHudHandle {
  el: HTMLElement;
  update: (opts: { active: boolean; label: string; fraction: number; etaText: string }) => void;
}

export function createTaskProgressHud(onCancel: () => void): TaskProgressHudHandle {
  const el = document.createElement('div');
  el.className = 'vvc-task-hud';
  el.id = 'vvc-task-hud';
  el.hidden = true;
  el.setAttribute('aria-live', 'polite');

  const ringWrap = document.createElement('div');
  ringWrap.className = 'vvc-task-ring-wrap';
  ringWrap.setAttribute('role', 'progressbar');
  ringWrap.setAttribute('aria-label', 'Task progress');
  ringWrap.setAttribute('aria-valuemin', '0');
  ringWrap.setAttribute('aria-valuemax', '100');
  ringWrap.setAttribute('aria-valuenow', '0');

  const ns = 'http://www.w3.org/2000/svg';
  const r = 15;
  const circ = 2 * Math.PI * r;

  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('width', '38');
  svg.setAttribute('height', '38');
  svg.setAttribute('viewBox', '0 0 38 38');
  svg.classList.add('vvc-task-ring');

  const track = document.createElementNS(ns, 'circle');
  track.setAttribute('cx', '19');
  track.setAttribute('cy', '19');
  track.setAttribute('r', String(r));
  track.setAttribute('fill', 'none');
  track.setAttribute('stroke', 'var(--line)');
  track.setAttribute('stroke-width', '3');

  const arc = document.createElementNS(ns, 'circle');
  arc.setAttribute('cx', '19');
  arc.setAttribute('cy', '19');
  arc.setAttribute('r', String(r));
  arc.setAttribute('fill', 'none');
  arc.setAttribute('stroke', 'var(--accent)');
  arc.setAttribute('stroke-width', '3');
  arc.setAttribute('stroke-linecap', 'round');
  arc.setAttribute('stroke-dasharray', String(circ));
  arc.setAttribute('stroke-dashoffset', String(circ));
  arc.setAttribute('transform', 'rotate(-90 19 19)');
  arc.classList.add('vvc-task-ring-arc');

  svg.append(track, arc);

  const pctEl = document.createElement('span');
  pctEl.className = 'vvc-task-pct mono';
  pctEl.textContent = '0%';

  ringWrap.append(svg, pctEl);

  const meta = document.createElement('div');
  meta.className = 'vvc-task-meta';

  const labelEl = document.createElement('div');
  labelEl.className = 'vvc-task-label';
  labelEl.id = 'vvc-task-label';

  const subEl = document.createElement('div');
  subEl.className = 'vvc-task-sub mono';
  subEl.id = 'vvc-task-sub';

  meta.append(labelEl, subEl);

  const cancelBtn = document.createElement('button');
  cancelBtn.type = 'button';
  cancelBtn.className = 'vvc-task-cancel';
  cancelBtn.id = 'task-cancel-btn';
  cancelBtn.title = 'Cancel current task (Esc)';
  cancelBtn.setAttribute('aria-label', 'Cancel current task');
  cancelBtn.innerHTML =
    '<svg class="vvc-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 6l12 12"/><path d="M18 6L6 18"/></svg><span>Cancel</span>';
  cancelBtn.addEventListener('click', onCancel);

  el.append(ringWrap, meta, cancelBtn);

  const update = (opts: { active: boolean; label: string; fraction: number; etaText: string }): void => {
    el.hidden = !opts.active;
    if (!opts.active) return;

    const clamped = Math.max(0, Math.min(1, opts.fraction));
    const pct = Math.round(clamped * 100);
    const indeterminate = clamped <= 0.005;

    ringWrap.classList.toggle('is-indeterminate', indeterminate);
    ringWrap.setAttribute('aria-valuenow', String(pct));
    arc.setAttribute('stroke-dashoffset', String(indeterminate ? circ * 0.72 : circ * (1 - clamped)));
    pctEl.textContent = indeterminate ? '••' : `${pct}%`;

    labelEl.textContent = opts.label;
    labelEl.title = opts.label;
    subEl.textContent = opts.etaText || 'Processing…';
  };

  return { el, update };
}
