export type ToastKind = 'info' | 'ok' | 'warn' | 'danger';

export class ToastManager {
  private host: HTMLDivElement;

  constructor() {
    this.host = document.createElement('div');
    this.host.className = 'vvc-toast-host';
    this.host.setAttribute('aria-live', 'polite');
    document.body.appendChild(this.host);
  }

  public show(message: string, kind: ToastKind = 'info', durationMs = 3500): void {
    const el = document.createElement('div');
    el.className = `vvc-toast vvc-toast--${kind}`;
    el.textContent = message;
    this.host.appendChild(el);
    window.setTimeout(() => {
      el.remove();
    }, durationMs);
  }
}
