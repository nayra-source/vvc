import { icon, type IconName } from '../icons/sprite';

export type ToastKind = 'ok' | 'warn' | 'danger' | 'info';

export function formatUserErrorMessage(raw: string): string {
  // Remove stack traces and collapse whitespace
  let msg = (raw || '').split(/\r?\n\s*at\s+/)[0]?.trim() ?? '';
  // Strip Electron IPC and JS Error prefixes
  let prev = '';
  while (msg !== prev) {
    prev = msg;
    msg = msg
      .replace(/^Error invoking remote method '[^']+':\s*/i, '')
      .replace(/^Error occurred in handler for '[^']+':\s*/i, '')
      .replace(/^(?:Probe failed|Export failed|Analysis failed|Download failed):\s*/i, (m) => {
        // Keep friendly prefix only if inner message doesn't already explain it
        return m;
      })
      .replace(/^(?:Error|TypeError|RangeError|BridgeError):\s*/i, '')
      .trim();
  }
  // Strip "Probe failed: Error invoking remote method..." inner Error:
  msg = msg
    .replace(/^(Probe failed:\s*)(?:Error invoking remote method '[^']+':\s*|Error:\s*)+/i, '$1')
    .trim();

  // Map common technical errors to clear, user-friendly messages
  if (/https?:\/+/i.test(msg) && /video file not found/i.test(msg)) {
    return 'That looks like a web link — switch to the Paste link tab to download it.';
  }
  const notFoundMatch = msg.match(/video file not found:\s*(.+)$/i);
  if (notFoundMatch) {
    const filePath = notFoundMatch[1]!.trim();
    const name = filePath.split(/[/\\]/).pop() || filePath;
    return `Video file not found: “${name}”. Make sure the file exists.`;
  }
  if (/ENOENT|no such file or directory/i.test(msg)) {
    return 'The selected file or folder could not be found.';
  }
  if (/EACCES|EPERM|permission denied/i.test(msg)) {
    return 'Permission denied. Check file or folder permissions and try again.';
  }
  if (/ENOSPC|no space left/i.test(msg)) {
    return 'Not enough free disk space to complete this operation.';
  }
  if (/timed?\s*out|ETIMEDOUT/i.test(msg)) {
    return 'The operation timed out. Please try again.';
  }
  if (/bridge.*(?:stopped|not running|closed|restart)/i.test(msg)) {
    return 'Background engine is restarting. Please try again in a moment.';
  }

  msg = msg.replace(/\s+/g, ' ').trim();
  if (!msg) return 'Something went wrong. Please try again.';
  if (msg.length > 140) {
    return `${msg.slice(0, 137).trimEnd()}…`;
  }
  return msg;
}

export class ToastManager {
  private readonly host: HTMLElement;

  constructor() {
    this.host = document.createElement('div');
    this.host.className = 'vvc-toast-host';
    this.host.setAttribute('aria-live', 'polite');
    document.body.appendChild(this.host);
  }

  public show(
    message: string,
    kind: ToastKind = 'info',
    durationMs = 4000,
    action?: { label: string; onClick: () => void },
  ): void {
    const iconMap: Record<ToastKind, IconName> = {
      ok: 'check-circle',
      warn: 'alert-triangle',
      danger: 'x-circle',
      info: 'info',
    };

    const toast = document.createElement('div');
    toast.className = `vvc-toast vvc-toast--${kind}`;
    toast.setAttribute('role', 'status');

    const ico = icon(iconMap[kind], 16);
    const msg = document.createElement('span');
    msg.className = 'vvc-toast-msg';
    msg.textContent = kind === 'danger' || kind === 'warn' ? formatUserErrorMessage(message) : message;

    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'btn btn--icon btn--sm';
    closeBtn.setAttribute('aria-label', 'Dismiss notification');
    closeBtn.appendChild(icon('x', 14));

    const dismiss = (): void => {
      toast.remove();
    };
    closeBtn.addEventListener('click', dismiss);

    if (action) {
      const actBtn = document.createElement('button');
      actBtn.type = 'button';
      actBtn.className = 'btn btn--ghost btn--sm vvc-toast-action';
      actBtn.textContent = action.label;
      actBtn.addEventListener('click', () => {
        action.onClick();
        dismiss();
      });
      toast.append(ico, msg, actBtn, closeBtn);
    } else {
      toast.append(ico, msg, closeBtn);
    }
    this.host.appendChild(toast);

    setTimeout(dismiss, durationMs);
  }
}
