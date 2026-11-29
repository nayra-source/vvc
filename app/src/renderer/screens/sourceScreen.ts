import { client, toMediaUrl } from '../api/client';
import type { VideoInfo } from '../api/types';
import type { AppStoreState } from '../state/store';
import { store } from '../state/store';
import {
  createBadge,
  createButton,
  createCard,
  createEmptyState,
  createField,
  createMiddleEllipsis,
  createModal,
  createSegmentedControl,
  ToastManager,
} from '../ui';
import { renderPasteLinkMode, updatePasteLinkMode } from './sourceDownload';

function fmtDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, '0')}`;
}

function fmtBytes(bytes: number): string {
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  if (bytes < 1024 * 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export async function probeAndLoadVideo(
  videoPath: string,
  toasts: ToastManager,
  origin: { kind: 'file' | 'link'; site?: string; url?: string } = { kind: 'file' },
): Promise<VideoInfo | null> {
  try {
    store.update({ statusMessage: 'Checking video…' });
    const info = await client.videoProbe(videoPath);
    store.setVideo(info, origin);

    const refreshedSettings = await client.getSettings();
    refreshedSettings.export.output_dir = null;
    store.setSettings(refreshedSettings);
    store.update({ outputDirExists: false, outputDirWritable: false, outputFreeBytes: null });

    const tThumb = Math.min(1.0, info.duration / 2);
    const thumbs = await client.thumbsGet(info.path, [tThumb], 320);
    if (thumbs[0]?.path) {
      store.update({ videoThumbPath: thumbs[0].path });
    }
    toasts.show(`Loaded ${info.path.split(/[/\\]/).pop() ?? 'video'}`, 'ok');
    return info;
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    store.update({ statusMessage: 'Probe failed' });
    toasts.show(`Probe failed: ${msg}`, 'danger');
    return null;
  }
}

export function renderSourceScreen(container: HTMLElement, state: AppStoreState, toasts: ToastManager): void {
  const prevScroll = container.scrollTop;
  const wrap = document.createElement('div');
  wrap.className = 'src-layout';

  const modeSwitch = createSegmentedControl({
    label: 'Source mode',
    options: [
      { value: 'file', label: 'Open file' },
      { value: 'link', label: 'Paste link' },
    ],
    value: state.download.sourceMode,
    onChange: (val) => {
      const next = val === 'link' ? 'link' : 'file';
      store.updateDownload({ sourceMode: next });
      void client.api().setUiPrefs({ download_source_mode: next });
    },
  });
  modeSwitch.el.id = 'src-mode-switch';
  wrap.append(modeSwitch.el);

  if (state.download.sourceMode === 'link') {
    if (updatePasteLinkMode(container, state, toasts)) {
      return;
    }
    const linkWrap = document.createElement('div');
    linkWrap.className = 'stack-md';
    renderPasteLinkMode(linkWrap, state, toasts);
    wrap.append(linkWrap);
    container.replaceChildren(wrap);
    container.scrollTop = prevScroll;
    return;
  }

  if (!state.video) {
    const emptyCard = createCard({ className: 'src-empty-card' });
    const empty = createEmptyState({
      iconName: 'file-video',
      title: 'Open a video to get started',
      description: 'Select an MP4, MOV, MKV, AVI, or WebM file. Everything runs locally on your machine.',
      actionLabel: 'Open Video…',
      onAction: () => {
        void (async () => {
          const picked = await client.api().openVideoDialog();
          if (picked) {
            await probeAndLoadVideo(picked, toasts);
          }
        })();
      },
    });

    const pathRow = document.createElement('div');
    pathRow.className = 'src-path-row';
    const pathField = createField({
      label: 'Or enter video file path',
      placeholder: '/path/to/video.mp4',
    });
    pathField.input.id = 'src-path-input';
    const loadBtn = createButton({
      label: 'Load',
      variant: 'secondary',
      onClick: () => {
        const val = pathField.input.value.trim();
        if (!val) {
          pathField.setError('Enter a valid file path');
        } else if (/^https?:\/\//i.test(val)) {
          pathField.setError('This looks like a web link — use the Paste link tab to download it.');
        } else {
          void probeAndLoadVideo(val, toasts);
        }
      },
    });
    pathField.input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        loadBtn.el.click();
      }
    });
    pathRow.append(pathField.el, loadBtn.el);
    emptyCard.body.append(empty, pathRow);

    const recentsCard = createCard({ title: 'Recent Videos', subtitle: 'Up to 8 recently opened files' });
    const recents = (state.settings?.recent_videos ?? []).slice(0, 8);
    if (recents.length === 0) {
      const none = document.createElement('p');
      none.className = 'vvc-field-helper';
      none.textContent = 'No recent videos yet.';
      recentsCard.body.appendChild(none);
    } else {
      recents.forEach((p) => {
        const row = document.createElement('div');
        row.className = 'src-recent-row';
        const name = p.split(/[/\\]/).pop() ?? p;
        const label = createMiddleEllipsis(name, 48);
        label.title = p;
        const openBtn = createButton({
          label: 'Open',
          variant: 'ghost',
          size: 'sm',
          onClick: () => void probeAndLoadVideo(p, toasts),
        });
        row.append(label, openBtn.el);
        recentsCard.body.appendChild(row);
      });
    }

    wrap.append(emptyCard.el, recentsCard.el);
    container.replaceChildren(wrap);
    container.scrollTop = prevScroll;
    return;
  }

  // Probed view
  const v = state.video;
  const filename = v.path.split(/[/\\]/).pop() ?? v.path;

  const mediaCard = createCard({ title: 'Selected Video', subtitle: 'Inspected container & stream metadata' });
  const mediaGrid = document.createElement('div');
  mediaGrid.className = 'src-media-grid';

  const thumbBox = document.createElement('div');
  thumbBox.className = 'src-thumb-box';
  if (state.videoThumbPath) {
    const img = document.createElement('img');
    img.src = toMediaUrl(state.videoThumbPath);
    img.alt = filename;
    thumbBox.appendChild(img);
  } else {
    thumbBox.textContent = 'Preview';
  }

  const metaCol = document.createElement('div');
  metaCol.className = 'src-meta-col';

  const topRow = document.createElement('div');
  topRow.className = 'src-meta-top';
  const nameEl = createMiddleEllipsis(filename, 44, 'src-video-name');
  nameEl.id = 'src-video-name';
  const changeBtn = createButton({
    label: 'Change Video…',
    variant: 'secondary',
    size: 'sm',
    iconName: 'folder',
    onClick: () => {
      void (async () => {
        const picked = await client.api().openVideoDialog();
        if (picked) {
          await probeAndLoadVideo(picked, toasts);
        }
      })();
    },
  });
  topRow.append(nameEl, changeBtn.el);

  const badges = document.createElement('div');
  badges.className = 'ks-row';
  badges.append(
    createBadge(fmtDuration(v.duration), 'accent'),
    createBadge(`${v.width}×${v.height}`, 'neutral'),
    createBadge(`${v.fps.toFixed(1)} fps`, 'neutral'),
    createBadge(fmtBytes(v.size_bytes), 'neutral'),
  );
  badges.id = 'src-meta-badges';

  const codecLine = document.createElement('div');
  codecLine.className = 'vvc-field-helper mono';
  const audioPart = v.has_audio ? (v.audio_codec ?? 'audio') : 'no audio';
  const rotPart = v.rotation ? ` · ${v.rotation}°` : '';
  codecLine.textContent = `${v.video_codec.toUpperCase()} · ${audioPart}${rotPart}`;

  metaCol.append(topRow, badges, codecLine);
  mediaGrid.append(thumbBox, metaCol);
  mediaCard.body.appendChild(mediaGrid);

  // Hardware Summary Card
  const hwCard = createCard({ title: 'Hardware & Diagnostics' });
  const hwText = document.createElement('p');
  hwText.className = 'vvc-field-helper';
  hwText.textContent = state.hardware
    ? `Video Export: ${state.hardware.h264_encoder.name} (${state.hardware.h264_encoder.hardware ? 'Hardware' : 'CPU'}) · Whisper: ${state.hardware.whisper_device} (${state.hardware.whisper_compute})`
    : 'Checking hardware…';

  const hwActions = document.createElement('div');
  hwActions.className = 'ks-row';
  const selfTestBtn = createButton({
    label: 'Run Self-Test',
    variant: 'secondary',
    size: 'sm',
    iconName: 'sliders',
    onClick: () => {
      void (async () => {
        const rep = await client.runSelfTest();
        const pre = document.createElement('pre');
        pre.className = 'mono src-selftest-pre';
        pre.textContent = rep.formatted;
        const modal = createModal({
          title: rep.ok ? 'System Check Passed' : 'System Check Issues',
          body: pre,
          actions: [
            createButton({
              label: 'Copy Report',
              variant: 'secondary',
              iconName: 'copy',
              onClick: () => {
                void client.api().clipboardWrite(rep.formatted);
                toasts.show('Report copied', 'ok');
              },
            }).el,
            createButton({ label: 'Close', variant: 'primary', onClick: () => modal.close() }).el,
          ],
        });
        modal.open();
      })();
    },
  });
  const logsBtn = createButton({
    label: 'Open Logs',
    variant: 'ghost',
    size: 'sm',
    iconName: 'external-link',
    onClick: () => {
      if (state.dirs?.logs) {
        void client.api().openPath(state.dirs.logs);
      }
    },
  });
  hwActions.append(selfTestBtn.el, logsBtn.el);
  hwCard.body.append(hwText, hwActions);

  // Footer CTA
  const footer = document.createElement('div');
  footer.className = 'src-footer';
  const canContinue = Boolean(state.video);
  const contBtn = createButton({
    label: 'Continue to Analyze →',
    variant: 'primary',
    size: 'lg',
    disabled: !canContinue,
    disabledReason: 'Open a video first',
    onClick: () => store.setWorkspace('analyze'),
  });
  contBtn.el.id = 'src-continue-analyze';
  footer.appendChild(contBtn.el);

  wrap.append(mediaCard.el, hwCard.el, footer);
  container.replaceChildren(wrap);
  container.scrollTop = prevScroll;
}
