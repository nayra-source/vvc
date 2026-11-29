export function createScoreRing(score: number, size = 44): { el: HTMLElement; setScore: (s: number) => void } {
  const el = document.createElement('div');
  el.className = 'vvc-score-ring';
  el.style.width = `${size}px`;
  el.style.height = `${size}px`;

  const ns = 'http://www.w3.org/2000/svg';
  const r = 18;
  const circ = 2 * Math.PI * r;

  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 44 44');
  svg.setAttribute('width', String(size));
  svg.setAttribute('height', String(size));

  const track = document.createElementNS(ns, 'circle');
  track.setAttribute('cx', '22');
  track.setAttribute('cy', '22');
  track.setAttribute('r', String(r));
  track.setAttribute('fill', 'none');
  track.setAttribute('stroke', 'var(--line)');
  track.setAttribute('stroke-width', '3.5');

  const arc = document.createElementNS(ns, 'circle');
  arc.setAttribute('cx', '22');
  arc.setAttribute('cy', '22');
  arc.setAttribute('r', String(r));
  arc.setAttribute('fill', 'none');
  arc.setAttribute('stroke-width', '3.5');
  arc.setAttribute('stroke-linecap', 'round');
  arc.setAttribute('stroke-dasharray', String(circ));
  arc.setAttribute('transform', 'rotate(-90 22 22)');

  const text = document.createElement('span');
  text.className = 'vvc-score-val mono';

  svg.append(track, arc);
  el.append(svg, text);

  const setScore = (val: number): void => {
    const clamped = Math.max(0, Math.min(100, Math.round(val)));
    text.textContent = String(clamped);
    arc.setAttribute('stroke-dashoffset', String(circ * (1 - clamped / 100)));
    const color = clamped >= 70 ? 'var(--ok)' : clamped >= 40 ? 'var(--warn)' : 'var(--ink-3)';
    arc.setAttribute('stroke', color);
  };

  setScore(score);
  return { el, setScore };
}
