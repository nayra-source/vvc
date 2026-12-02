import { client, toMediaUrl } from '../api/client';
import type { VideoInfo } from '../api/types';
import { store, type AppStoreState } from '../state/store';
import { createButton, type ToastManager } from '../ui';
import { openDownloadModal } from './sourceDownload';

const recentThumbCache = new Map<string, string>();
const recentDurationCache = new Map<string, number>();

function fmtDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, '0')}`;
}

function videoDisplayTitle(filePath: string, duration?: number): string {
  const base = (filePath.split(/[/\\]/).pop() ?? filePath).replace(/\.[^.]+$/, '');
  const clean = base.replace(/[_-]+/g, ' ').trim() || 'Untitled video';
  return duration && duration > 0 ? `${clean} - ${fmtDuration(duration)}` : clean;
}

export async function probeAndLoadVideo(
  videoPath: string,
  toasts: ToastManager,
  origin: { kind: 'file' | 'link'; site?: string; url?: string } = { kind: 'file' },
): Promise<VideoInfo | null> {
  try {
    store.update({ statusMessage: 'Checking video…' });
    const info = await client.videoProbe(videoPath);
    recentDurationCache.set(info.path, info.duration);
    store.setVideo(info, origin);
    void client.getSettings().then((s) => store.setSettings(s)).catch(() => undefined);

    const tThumb = Math.min(1.0, info.duration / 2);
    const thumbs = await client.thumbsGet(info.path, [tThumb], 480);
    if (thumbs[0]?.path) {
      recentThumbCache.set(info.path, thumbs[0].path);
      store.update({ videoThumbPath: thumbs[0].path });
    }
    toasts.show(`Loaded ${info.path.split(/[/\\]/).pop() ?? 'video'}`, 'ok');
    return info;
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    store.update({ statusMessage: 'Probe failed' });
    toasts.show(`Could not open video: ${msg}`, 'danger');
    return null;
  }
}

export function renderSourceScreen(container: HTMLElement, state: AppStoreState, toasts: ToastManager): void {
  const screen = document.createElement('div');
  screen.className = 'screen-add';

  // 1. Dashed Drop Zone (UI_SPEC.md section 4.1)
  const modKey = document.documentElement.classList.contains('platform-darwin') ? 'Cmd' : 'Ctrl';
  const dropZone = document.createElement('div');
  dropZone.className = 'drop-zone';
  dropZone.setAttribute('role', 'region');
  dropZone.setAttribute('aria-label', 'Drop a video here or paste a link');
  dropZone.title = `Click to choose a video (${modKey}+O)`;

  const uploadIcon = document.createElement('div');
  uploadIcon.className = 'drop-zone__icon';
  uploadIcon.innerHTML = `
    <svg viewBox="0 0 80 80" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <path d="M40 50V16M40 16L26 30M40 16L54 30" stroke="currentColor" stroke-width="5.5" stroke-linecap="round" stroke-linejoin="round"/>
      <path d="M16 48V58C16 61.3137 18.6863 64 22 64H58C61.3137 64 64 61.3137 64 58V48" stroke="currentColor" stroke-width="5.5" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>
  `;

  const title = document.createElement('h1');
  title.className = 't-hero drop-zone__title';
  title.textContent = 'Drop a video here';

  const subtitle = document.createElement('p');
  subtitle.className = 't-subtitle drop-zone__subtitle';
  subtitle.textContent = 'or paste a link from YouTube, TikTok or Instagram';

  // Link input bar
  const linkBar = document.createElement('div');
  linkBar.className = 'link-bar';
  linkBar.addEventListener('click', (e) => e.stopPropagation());

  const urlInput = document.createElement('input');
  urlInput.type = 'url';
  urlInput.id = 'dl-url-input';
  urlInput.className = 'link-bar__input';
  urlInput.placeholder = 'Paste a link to your video...';
  urlInput.value = state.download.url;
  urlInput.setAttribute('aria-label', 'Video link URL');
  urlInput.addEventListener('input', () => {
    store.updateDownload({ url: urlInput.value });
  });
  urlInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && urlInput.value.trim()) {
      e.preventDefault();
      void openDownloadModal(urlInput.value.trim(), toasts);
    }
  });

  const pasteBtn = createButton({
    label: 'Paste',
    variant: 'sm',
    id: 'btn-paste-link',
    onClick: () => {
      void (async () => {
        let text = '';
        try {
          text = (await client.api().clipboardRead()).trim();
        } catch {
          try {
            text = (await navigator.clipboard.readText()).trim();
          } catch {
            text = '';
          }
        }
        if (text) {
          urlInput.value = text;
          store.updateDownload({ url: text });
          urlInput.focus();
        } else {
          toasts.show('Clipboard is empty', 'info');
        }
      })();
    },
  });

  const downloadBtn = createButton({
    label: 'Download',
    variant: 'sm',
    id: 'btn-download-link',
    onClick: () => {
      const target = urlInput.value.trim();
      if (!target) {
        toasts.show('Paste a video link first', 'warn');
        urlInput.focus();
        return;
      }
      void openDownloadModal(target, toasts);
    },
  });

  linkBar.append(urlInput, pasteBtn.el, downloadBtn.el);
  dropZone.append(uploadIcon, title, subtitle, linkBar);

  if (state.video) {
    const selectedNote = document.createElement('div');
    selectedNote.className = 'drop-zone__selected';
    const selectedText = document.createElement('span');
    selectedText.className = 'drop-zone__selected-text';
    selectedText.textContent = `Selected: ${videoDisplayTitle(state.video.path, state.video.duration)}`;
    selectedNote.appendChild(selectedText);
    dropZone.appendChild(selectedNote);
  }

  // Click drop zone to choose a local file
  dropZone.addEventListener('click', () => {
    void (async () => {
      const picked = await client.api().openVideoDialog();
      if (picked) {
        await probeAndLoadVideo(picked, toasts);
      }
    })();
  });

  // Drag & drop support
  dropZone.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropZone.classList.add('is-dragover');
  });
  dropZone.addEventListener('dragleave', () => {
    dropZone.classList.remove('is-dragover');
  });
  dropZone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropZone.classList.remove('is-dragover');
    const file = e.dataTransfer?.files?.[0] as (File & { path?: string }) | undefined;
    if (file?.path) {
      void probeAndLoadVideo(file.path, toasts);
    }
  });

  // 2. Primary CTA (UI_SPEC.md section 4.2)
  const ctaWrap = document.createElement('div');
  ctaWrap.className = 'add-cta-wrap';
  const createBtn = createButton({
    label: 'Create my clips',
    variant: 'primary',
    id: 'btn-create-clips',
    disabled: !state.video || state.activeTask !== null,
    onClick: () => {
      const v = store.getState().video;
      if (!v) return;
      store.setWorkspace('analyze');
      void client.analysisStart(v.path).catch((err) => {
        const msg = err instanceof Error ? err.message : String(err);
        toasts.show(`Could not start analysis: ${msg}`, 'danger');
      });
    },
  });
  ctaWrap.appendChild(createBtn.el);

  screen.append(dropZone, ctaWrap);

  // 3. Recent videos (UI_SPEC.md section 4.3)
  const recentPaths = (state.settings?.recent_videos ?? []).slice(0, 3);
  if (recentPaths.length > 0) {
    const recentSection = document.createElement('section');
    recentSection.className = 'recent-section';
    recentSection.setAttribute('aria-label', 'Recent videos');

    const recentHeading = document.createElement('h2');
    recentHeading.className = 'recent-section__heading';
    recentHeading.textContent = 'Recent videos';

    const grid = document.createElement('div');
    grid.className = 'recent-grid';

    recentPaths.forEach((videoPath) => {
      const card = document.createElement('button');
      card.type = 'button';
      const isSelected = state.video?.path === videoPath;
      card.className = `recent-card${isSelected ? ' is-selected' : ''}`;

      const cachedThumb = recentThumbCache.get(videoPath);
      if (cachedThumb) {
        const img = document.createElement('img');
        img.className = 'recent-card__img';
        img.src = toMediaUrl(cachedThumb);
        img.alt = videoDisplayTitle(videoPath);
        card.appendChild(img);
      } else {
        const ph = document.createElement('div');
        ph.className = 'recent-card__placeholder';
        card.appendChild(ph);

        void client.thumbsGet(videoPath, [1.0], 480).then((thumbs) => {
          if (thumbs[0]?.path) {
            recentThumbCache.set(videoPath, thumbs[0].path);
            const img = document.createElement('img');
            img.className = 'recent-card__img';
            img.src = toMediaUrl(thumbs[0].path);
            img.alt = videoDisplayTitle(videoPath);
            ph.replaceWith(img);
          }
        }).catch(() => undefined);
      }

      const overlay = document.createElement('div');
      overlay.className = 'recent-card__overlay';

      const cardTitle = document.createElement('div');
      cardTitle.className = 'recent-card__title';
      cardTitle.textContent = videoDisplayTitle(videoPath, recentDurationCache.get(videoPath));

      const cardAction = document.createElement('div');
      cardAction.className = 'recent-card__action';
      cardAction.textContent = isSelected ? 'Selected' : 'Open';

      overlay.append(cardTitle, cardAction);
      card.appendChild(overlay);

      card.addEventListener('click', () => {
        void probeAndLoadVideo(videoPath, toasts);
      });

      grid.appendChild(card);
    });

    recentSection.append(recentHeading, grid);
    screen.appendChild(recentSection);
  }

  container.replaceChildren(screen);
}
