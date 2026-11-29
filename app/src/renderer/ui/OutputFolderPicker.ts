import { client } from '../api/client';
import { store, type AppStoreState } from '../state/store';
import { createButton } from './Button';
import { createField } from './Field';
import type { ToastManager } from './Toast';

export interface OutputFolderPickerOptions {
  state: AppStoreState;
  toasts: ToastManager;
  inputId: string;
  browseBtnId?: string;
  readoutId?: string;
}

function fmtBytes(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export async function setOutputFolder(nextDir: string): Promise<void> {
  const cur = store.getState().settings;
  if (!cur) return;
  const trimmed = nextDir.trim();
  const updated = structuredClone(cur);
  updated.export.output_dir = trimmed || null;
  store.setSettings(updated);
  if (trimmed) {
    const disk = await client.api().diskSpace(trimmed);
    store.update({
      outputDirExists: disk.exists,
      outputDirWritable: disk.writable,
      outputFreeBytes: disk.freeBytes,
    });
  } else {
    store.update({
      outputDirExists: false,
      outputDirWritable: false,
      outputFreeBytes: null,
    });
  }
}

export function createOutputFolderPicker(opts: OutputFolderPickerOptions): HTMLElement {
  const { state, toasts } = opts;
  const outDir = state.settings?.export.output_dir ?? '';
  const hasDir = Boolean(outDir);

  const wrap = document.createElement('div');
  wrap.className = 'vvc-folder-picker';

  const row = document.createElement('div');
  row.className = 'src-path-row';

  const field = createField({
    label: 'Output folder',
    value: outDir,
    placeholder: 'Choose where to save your clips',
  });
  field.input.id = opts.inputId;
  field.input.addEventListener('change', () => {
    void setOutputFolder(field.input.value);
  });

  const chooseBtn = createButton({
    label: hasDir ? 'Change' : 'Choose folder',
    variant: hasDir ? 'secondary' : 'primary',
    iconName: 'folder-open',
    onClick: () => {
      void (async () => {
        const picked = await client.api().chooseFolderDialog(outDir || undefined);
        if (picked) {
          field.setValue(picked);
          await setOutputFolder(picked);
        }
      })();
    },
  });
  if (opts.browseBtnId) {
    chooseBtn.el.id = opts.browseBtnId;
  }

  const openBtn = createButton({
    label: 'Open',
    variant: 'ghost',
    size: 'sm',
    iconName: 'external-link',
    disabled: !hasDir || !state.outputDirExists,
    disabledReason: !hasDir ? 'Choose an output folder first' : 'Folder does not exist yet',
    onClick: () => {
      if (outDir) {
        void client.api().openPath(outDir);
      }
    },
  });

  row.append(field.el, chooseBtn.el, openBtn.el);

  const metaRow = document.createElement('div');
  metaRow.className = 'ks-row';

  const readout = document.createElement('span');
  readout.className = 'vvc-field-helper';
  if (opts.readoutId) {
    readout.id = opts.readoutId;
  }

  if (!hasDir) {
    readout.textContent = 'No output folder selected.';
    metaRow.appendChild(readout);
  } else if (!state.outputDirExists) {
    readout.textContent = 'Folder does not exist yet.';
    const mkBtn = createButton({
      label: 'Create Folder',
      variant: 'secondary',
      size: 'sm',
      onClick: () => {
        void (async () => {
          await client.api().mkdir(outDir);
          await setOutputFolder(outDir);
          toasts.show('Output folder created', 'ok');
        })();
      },
    });
    metaRow.append(readout, mkBtn.el);
  } else if (!state.outputDirWritable) {
    readout.textContent = 'Folder is not writable. Choose another location.';
    readout.style.color = 'var(--danger)';
    metaRow.appendChild(readout);
  } else {
    const freeStr = state.outputFreeBytes !== null ? `${fmtBytes(state.outputFreeBytes)} free` : 'Ready';
    readout.textContent = freeStr;
    metaRow.appendChild(readout);
  }

  wrap.append(row, metaRow);
  return wrap;
}
