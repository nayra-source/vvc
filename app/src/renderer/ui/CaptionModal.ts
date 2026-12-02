import { client } from '../api/client';
import type { CaptionStyle } from '../api/types';
import { store } from '../state/store';
import { createButton, createModal, type ModalHandle, type ToastManager } from './index';

const DEFAULT_PRIMARY_COLOR = '#FFFFFF';
const DEFAULT_HIGHLIGHT_COLOR = '#FFD400';
const DEFAULT_POSITION = 'bottom';

export function openCaptionModal(toasts: ToastManager): void {
  const curSettings = store.getState().settings;
  if (!curSettings) return;

  const initial = curSettings.export.caption_style;
  let position = initial.position || DEFAULT_POSITION;
  let primaryColor = initial.primary_color || DEFAULT_PRIMARY_COLOR;
  let highlightColor = initial.highlight_color || DEFAULT_HIGHLIGHT_COLOR;

  const body = document.createElement('div');
  body.className = 'vvc-modal__body';

  // Live sample preview
  const preview = document.createElement('div');
  preview.className = 'caption-preview-box';

  const captionLine = document.createElement('div');
  captionLine.className = 'caption-preview-box__line';
  preview.appendChild(captionLine);

  const renderPreview = (): void => {
    preview.dataset.position = position;
    captionLine.replaceChildren();
    const words = ['WAIT', 'UNTIL', 'YOU', 'SEE', 'THIS'];
    words.forEach((word, idx) => {
      const span = document.createElement('span');
      span.textContent = idx === words.length - 1 ? word : `${word} `;
      span.style.color = idx === 2 ? highlightColor : primaryColor;
      captionLine.appendChild(span);
    });
  };

  // Controls
  const posField = document.createElement('div');
  posField.className = 'vvc-field';
  const posLabel = document.createElement('label');
  posLabel.className = 'vvc-field__label';
  posLabel.htmlFor = 'cap-position-select';
  posLabel.textContent = 'Position';
  const posSelect = document.createElement('select');
  posSelect.id = 'cap-position-select';
  posSelect.className = 'vvc-select';
  [
    { value: 'bottom', label: 'Bottom' },
    { value: 'middle', label: 'Middle' },
    { value: 'top', label: 'Top' },
  ].forEach((opt) => {
    const o = document.createElement('option');
    o.value = opt.value;
    o.textContent = opt.label;
    o.selected = opt.value === position;
    posSelect.appendChild(o);
  });
  posSelect.addEventListener('change', () => {
    position = posSelect.value;
    renderPreview();
  });
  posField.append(posLabel, posSelect);

  const colorGrid = document.createElement('div');
  colorGrid.className = 'trim-controls';

  const textField = document.createElement('div');
  textField.className = 'vvc-field';
  const textLabel = document.createElement('label');
  textLabel.className = 'vvc-field__label';
  textLabel.htmlFor = 'cap-primary-color';
  textLabel.textContent = 'Text color';
  const textInput = document.createElement('input');
  textInput.id = 'cap-primary-color';
  textInput.type = 'color';
  textInput.value = primaryColor;
  textInput.className = 'vvc-input caption-color-input';
  textInput.addEventListener('input', () => {
    primaryColor = textInput.value;
    renderPreview();
  });
  textField.append(textLabel, textInput);

  const hiField = document.createElement('div');
  hiField.className = 'vvc-field';
  const hiLabel = document.createElement('label');
  hiLabel.className = 'vvc-field__label';
  hiLabel.htmlFor = 'cap-highlight-color';
  hiLabel.textContent = 'Highlight color';
  const hiInput = document.createElement('input');
  hiInput.id = 'cap-highlight-color';
  hiInput.type = 'color';
  hiInput.value = highlightColor;
  hiInput.className = 'vvc-input caption-color-input';
  hiInput.addEventListener('input', () => {
    highlightColor = hiInput.value;
    renderPreview();
  });
  hiField.append(hiLabel, hiInput);

  colorGrid.append(textField, hiField);
  body.append(preview, posField, colorGrid);
  renderPreview();

  const footer = document.createElement('div');
  footer.className = 'vvc-modal__footer';

  let modal: ModalHandle | null = null;

  const resetBtn = createButton({
    label: 'Reset to default',
    variant: 'ghost',
    onClick: () => {
      position = DEFAULT_POSITION;
      primaryColor = DEFAULT_PRIMARY_COLOR;
      highlightColor = DEFAULT_HIGHLIGHT_COLOR;
      posSelect.value = position;
      textInput.value = primaryColor;
      hiInput.value = highlightColor;
      renderPreview();
    },
  });

  const saveBtn = createButton({
    label: 'Save',
    variant: 'sm',
    onClick: () => {
      const s = store.getState().settings;
      if (!s) return;
      const next = structuredClone(s);
      const nextStyle: CaptionStyle = {
        ...next.export.caption_style,
        position,
        primary_color: primaryColor,
        highlight_color: highlightColor,
        highlight_active_word: true,
      };
      next.export.captions = true;
      next.export.caption_style = nextStyle;
      store.setSettings(next);
      void client.setSettings(next).then((saved) => {
        store.setSettings(saved);
        toasts.show('Caption style saved', 'ok');
      }).catch((err) => {
        const msg = err instanceof Error ? err.message : String(err);
        toasts.show(`Could not save caption style: ${msg}`, 'danger');
      });
      modal?.close();
    },
  });

  footer.append(resetBtn.el, saveBtn.el);

  modal = createModal({
    title: 'Customize captions',
    body,
    footer,
  });
}
