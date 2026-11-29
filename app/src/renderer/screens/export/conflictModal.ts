import type { ExportPreflightItem } from '../../api/types';
import { createButton, createModal } from '../../ui';
import { plural } from '../../utils/format';

export type ConflictDecision = 'replace' | 'keep_both' | 'skip' | 'cancel';

function fmtBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function fmtDate(ms: number): string {
  if (!ms) return '';
  return new Date(ms).toLocaleString();
}

export function showConflictModal(
  conflicts: ExportPreflightItem[],
): Promise<{ decision: ConflictDecision; remember: boolean }> {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (decision: ConflictDecision): void => {
      if (settled) return;
      settled = true;
      const remember = rememberInput.checked;
      modal.close();
      resolve({ decision, remember });
    };

    const body = document.createElement('div');
    body.style.display = 'flex';
    body.style.flexDirection = 'column';
    body.style.gap = 'var(--sp-3)';

    const desc = document.createElement('p');
    desc.className = 'vvc-field-helper';
    desc.textContent = 'Choose how to handle existing files in the destination folder.';

    const list = document.createElement('div');
    list.className = 'exp-conflict-list';
    for (const item of conflicts) {
      const row = document.createElement('div');
      row.className = 'exp-conflict-row';
      const name = document.createElement('span');
      name.className = 'mono';
      name.textContent = item.filename;
      const meta = document.createElement('span');
      meta.className = 'vvc-field-helper mono';
      meta.textContent = `${fmtBytes(item.size_bytes)} · ${fmtDate(item.mtime_ms)}`;
      row.append(name, meta);
      list.appendChild(row);
    }

    const rememberRow = document.createElement('label');
    rememberRow.style.display = 'flex';
    rememberRow.style.alignItems = 'center';
    rememberRow.style.gap = 'var(--sp-2)';
    rememberRow.style.fontSize = '12px';
    const rememberInput = document.createElement('input');
    rememberInput.type = 'checkbox';
    rememberInput.id = 'exp-conflict-remember';
    const rememberText = document.createElement('span');
    rememberText.textContent = 'Remember my choice';
    rememberRow.append(rememberInput, rememberText);

    body.append(desc, list, rememberRow);

    const replaceBtn = createButton({
      label: 'Replace existing',
      variant: 'danger',
      onClick: () => finish('replace'),
    });
    replaceBtn.el.id = 'exp-conflict-replace';

    const keepBtn = createButton({
      label: 'Keep both',
      variant: 'secondary',
      onClick: () => finish('keep_both'),
    });
    keepBtn.el.id = 'exp-conflict-keep';

    const skipBtn = createButton({
      label: 'Skip existing',
      variant: 'secondary',
      onClick: () => finish('skip'),
    });
    skipBtn.el.id = 'exp-conflict-skip';

    const cancelBtn = createButton({
      label: 'Cancel',
      variant: 'ghost',
      onClick: () => finish('cancel'),
    });
    cancelBtn.el.id = 'exp-conflict-cancel';

    const modal = createModal({
      title: `${plural(conflicts.length, 'file')} already exist`,
      body,
      actions: [cancelBtn.el, skipBtn.el, keepBtn.el, replaceBtn.el],
      onClose: () => {
        if (!settled) {
          settled = true;
          resolve({ decision: 'cancel', remember: false });
        }
      },
    });
    modal.open();
  });
}
