import { client, toMediaUrl } from '../api/client';
import type { ScoredClip, VideoInfo } from '../api/types';
import { store } from '../state/store';
import { createButton, createModal, type ModalHandle, type ToastManager } from './index';

function fmtSec(sec: number): string {
  return `${sec.toFixed(1)}s`;
}

export function openTrimModal(clip: ScoredClip, video: VideoInfo, toasts: ToastManager): void {
  let start = clip.start;
  let end = clip.end;
  const maxDur = Math.max(1, video.duration);

  const body = document.createElement('div');
  body.className = 'vvc-modal__body';

  const previewWrap = document.createElement('div');
  previewWrap.className = 'trim-preview-wrap';
  const vid = document.createElement('video');
  vid.className = 'trim-preview-video';
  vid.src = toMediaUrl(video.path);
  vid.controls = true;
  vid.preload = 'metadata';
  vid.addEventListener('loadedmetadata', () => {
    vid.currentTime = start;
  });
  vid.addEventListener('timeupdate', () => {
    if (vid.currentTime >= end) {
      vid.pause();
      vid.currentTime = start;
    }
  });
  previewWrap.appendChild(vid);

  const controls = document.createElement('div');
  controls.className = 'trim-controls';

  const startField = document.createElement('div');
  startField.className = 'vvc-field';
  const startLabel = document.createElement('label');
  startLabel.className = 'vvc-field__label';
  startLabel.htmlFor = 'trim-start-input';
  startLabel.textContent = `Start (${fmtSec(start)})`;
  const startInput = document.createElement('input');
  startInput.id = 'trim-start-input';
  startInput.type = 'number';
  startInput.step = '0.5';
  startInput.min = '0';
  startInput.max = String(Math.max(0, maxDur - 1));
  startInput.value = start.toFixed(1);
  startInput.className = 'vvc-input';

  const endField = document.createElement('div');
  endField.className = 'vvc-field';
  const endLabel = document.createElement('label');
  endLabel.className = 'vvc-field__label';
  endLabel.htmlFor = 'trim-end-input';
  endLabel.textContent = `End (${fmtSec(end)})`;
  const endInput = document.createElement('input');
  endInput.id = 'trim-end-input';
  endInput.type = 'number';
  endInput.step = '0.5';
  endInput.min = '1';
  endInput.max = String(maxDur);
  endInput.value = end.toFixed(1);
  endInput.className = 'vvc-input';

  const durationNote = document.createElement('div');
  durationNote.className = 't-helper';
  const updateNote = (): void => {
    startLabel.textContent = `Start (${fmtSec(start)})`;
    endLabel.textContent = `End (${fmtSec(end)})`;
    durationNote.textContent = `Clip duration: ${Math.max(0, end - start).toFixed(1)}s`;
  };
  updateNote();

  startInput.addEventListener('change', () => {
    const val = Number(startInput.value);
    if (Number.isFinite(val)) {
      start = Math.max(0, Math.min(val, end - 1));
      startInput.value = start.toFixed(1);
      vid.currentTime = start;
      updateNote();
    }
  });

  endInput.addEventListener('change', () => {
    const val = Number(endInput.value);
    if (Number.isFinite(val)) {
      end = Math.min(maxDur, Math.max(val, start + 1));
      endInput.value = end.toFixed(1);
      vid.currentTime = Math.max(start, end - 2);
      updateNote();
    }
  });

  startField.append(startLabel, startInput);
  endField.append(endLabel, endInput);
  controls.append(startField, endField);

  body.append(previewWrap, controls, durationNote);

  const footer = document.createElement('div');
  footer.className = 'vvc-modal__footer';

  let modal: ModalHandle | null = null;

  const cancelBtn = createButton({
    label: 'Cancel',
    variant: 'ghost',
    onClick: () => modal?.close(),
  });

  const saveBtn = createButton({
    label: 'Save',
    variant: 'sm',
    onClick: () => {
      const updated = store.getState().clips.map((c) =>
        c.id === clip.id ? { ...c, start, end } : c,
      );
      store.update({ clips: updated });
      void client.clipsUpdate(updated).then(() => {
        toasts.show('Trim saved', 'ok');
      }).catch((err) => {
        const msg = err instanceof Error ? err.message : String(err);
        toasts.show(`Could not save trim: ${msg}`, 'danger');
      });
      modal?.close();
    },
  });

  footer.append(cancelBtn.el, saveBtn.el);

  modal = createModal({
    title: `Trim clip ${clip.rank}`,
    body,
    footer,
    onClose: () => {
      vid.pause();
      vid.src = '';
    },
  });
}
