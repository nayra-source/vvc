import { createStepper, type StepId } from './Stepper';

export interface AppHeaderHandle {
  el: HTMLElement;
  update: (currentStep: StepId, maxReachableStep: StepId) => void;
}

export function createAppHeader(onSelectStep: (step: StepId) => void): AppHeaderHandle {
  const header = document.createElement('header');
  header.className = 'app-header';

  const logo = document.createElement('div');
  logo.className = 'app-header__logo';
  logo.textContent = 'Viral Video Clipper';

  const stepperSlot = document.createElement('div');
  stepperSlot.className = 'app-header__stepper';

  const avatar = document.createElement('div');
  avatar.className = 'app-header__avatar';
  avatar.setAttribute('aria-label', 'User profile');
  avatar.innerHTML = `
    <svg viewBox="0 0 40 40" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <circle cx="20" cy="20" r="20" fill="var(--bg-step-inactive)"/>
      <circle cx="20" cy="15.5" r="6.5" fill="var(--text-muted)"/>
      <path d="M8.5 34.5C10.8 28.6 15 26 20 26C25 26 29.2 28.6 31.5 34.5" fill="var(--text-muted)"/>
    </svg>
  `;

  header.append(logo, stepperSlot, avatar);

  const update = (currentStep: StepId, maxReachableStep: StepId): void => {
    const stepper = createStepper({
      currentStep,
      maxReachableStep,
      onSelectStep,
    });
    stepperSlot.replaceChildren(stepper);
  };

  update(1, 1);

  return { el: header, update };
}
