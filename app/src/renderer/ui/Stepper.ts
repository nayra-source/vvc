export type StepId = 1 | 2 | 3;
export type StepStatus = 'active' | 'completed' | 'disabled' | 'error';

export interface StepperOptions {
  currentStep: StepId;
  maxReachableStep: StepId;
  stepStatus?: Record<StepId, StepStatus> | undefined;
  onSelectStep: (step: StepId) => void;
}

const STEPS: Array<{ id: StepId; label: string }> = [
  { id: 1, label: 'Add video' },
  { id: 2, label: 'Creating' },
  { id: 3, label: 'Export' },
];

export function createStepper(opts: StepperOptions): HTMLElement {
  const nav = document.createElement('nav');
  nav.className = 'stepper';
  nav.setAttribute('aria-label', 'Workflow steps');

  const update = (currentStep: StepId, maxReachableStep: StepId, stepStatus?: Record<StepId, StepStatus>): void => {
    nav.replaceChildren();
    STEPS.forEach((step, idx) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      const derivedStatus: StepStatus =
        stepStatus?.[step.id] ??
        (step.id === currentStep ? 'active' : step.id <= maxReachableStep ? 'completed' : 'disabled');
      const isActive = derivedStatus === 'active' || derivedStatus === 'error';
      const isDisabled = derivedStatus === 'disabled' || step.id > maxReachableStep;
      const isClickable = !isDisabled && !isActive && step.id <= maxReachableStep;

      const stateClass =
        derivedStatus === 'error'
          ? ' is-active is-error'
          : isActive
            ? ' is-active'
            : isDisabled
              ? ' is-disabled'
              : ' is-completed';
      btn.className = `stepper__step${stateClass}`;
      btn.disabled = isDisabled;
      if (isDisabled) {
        btn.setAttribute('aria-disabled', 'true');
      }
      if (isActive) {
        btn.setAttribute('aria-current', 'step');
      }
      btn.setAttribute('aria-label', `Step ${step.id}: ${step.label}`);
      btn.addEventListener('click', () => {
        if (isClickable) {
          opts.onSelectStep(step.id);
        }
      });

      const circle = document.createElement('span');
      circle.className = 'stepper__circle';
      circle.textContent = String(step.id);

      const label = document.createElement('span');
      label.className = 'stepper__label';
      label.textContent = step.label;

      btn.append(circle, label);
      nav.appendChild(btn);

      if (idx < STEPS.length - 1) {
        const connector = document.createElement('span');
        connector.className = 'stepper__connector';
        connector.setAttribute('aria-hidden', 'true');
        nav.appendChild(connector);
      }
    });
  };

  update(opts.currentStep, opts.maxReachableStep, opts.stepStatus);
  return nav;
}
