export type ToastKind = 'info' | 'ok' | 'warn' | 'danger';

export interface ToastAction {
  label: string;
  onClick: () => void;
}

export class ToastManager {
  private host: HTMLDivElement;

  constructor() {
    this.host = document.createElement('div');
    this.host.className = 'vvc-toast-host';
    this.host.setAttribute('aria-live', 'polite');
    document.body.appendChild(this.host);
  }

  public show(message: string, kind: ToastKind = 'info', durationMs = 3500, action?: ToastAction): void {
    const el = document.createElement('div');
    el.className = `vvc-toast vvc-toast--${kind}`;

    const dot = document.createElement('span');
    dot.className = 'vvc-toast__dot';
    dot.setAttribute('aria-hidden', 'true');

    const text = document.createElement('span');
    text.className = 'vvc-toast__text';
    text.textContent = message;
    el.append(dot, text);

    if (action) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'vvc-toast__action';
      btn.textContent = action.label;
      btn.addEventListener('click', () => {
        action.onClick();
        el.remove();
      });
      el.appendChild(btn);
    }

    this.host.appendChild(el);
    window.setTimeout(() => {
      el.remove();
    }, durationMs);
  }
}
