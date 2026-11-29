import { icon } from '../icons/sprite';

export type StageState = 'pending' | 'active' | 'done';

export interface StageItem {
  key: string;
  label: string;
  state: StageState;
}

export interface StageStepperHandle {
  el: HTMLElement;
  update: (stages: StageItem[]) => void;
}

export function createStageStepper(initial: StageItem[]): StageStepperHandle {
  const el = document.createElement('ol');
  el.className = 'vvc-stage-stepper';

  const update = (stages: StageItem[]): void => {
    el.replaceChildren();
    stages.forEach((st) => {
      const li = document.createElement('li');
      li.className = `vvc-stage-item is-${st.state}`;
      const glyph = st.state === 'done' ? 'state-done' : st.state === 'active' ? 'state-active' : 'state-ready';
      const ico = icon(glyph, 14);
      const lbl = document.createElement('span');
      lbl.textContent = st.label;
      li.append(ico, lbl);
      el.appendChild(li);
    });
  };

  update(initial);
  return { el, update };
}
