import { createStepper, type StepId } from './Stepper';

export interface AppHeaderHandle {
  el: HTMLElement;
  update: (currentStep: StepId, maxReachableStep: StepId) => void;
}

export function createAppHeader(onSelectStep: (step: StepId) => void): AppHeaderHandle {
  const header = document.createElement('header');
  header.className = 'app-header';

  const brand = document.createElement('div');
  brand.className = 'app-header__brand';

  const emblem = document.createElement('img');
  emblem.className = 'app-header__emblem';
  emblem.src = './assets/brand/vvc-emblem-256.png';
  emblem.alt = 'Viral Video Clipper logo';

  const logo = document.createElement('span');
  logo.className = 'app-header__logo';
  logo.textContent = 'Viral Video Clipper';

  brand.append(emblem, logo);

  const stepperSlot = document.createElement('div');
  stepperSlot.className = 'app-header__stepper';

  header.append(brand, stepperSlot);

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
