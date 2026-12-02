export interface ProgressBarHandle {
  el: HTMLDivElement;
  setProgress: (percent: number) => void;
}

export function createProgressBar(initialPercent = 0): ProgressBarHandle {
  const track = document.createElement('div');
  track.className = 'progress-bar is-active';
  track.setAttribute('role', 'progressbar');
  track.setAttribute('aria-valuemin', '0');
  track.setAttribute('aria-valuemax', '100');

  const fill = document.createElement('div');
  fill.className = 'progress-bar__fill';

  const sweep = document.createElement('div');
  sweep.className = 'progress-bar__sweep';
  sweep.setAttribute('aria-hidden', 'true');

  track.append(fill, sweep);

  const setProgress = (percent: number): void => {
    const clamped = Math.max(0, Math.min(100, Math.round(percent)));
    fill.style.width = `${clamped}%`;
    track.setAttribute('aria-valuenow', String(clamped));
    track.classList.toggle('is-active', clamped < 100);
  };

  setProgress(initialPercent);

  return { el: track, setProgress };
}
