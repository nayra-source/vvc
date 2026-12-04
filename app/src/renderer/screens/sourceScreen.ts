import { client, toMediaUrl } from '../api/client';
import type { CachedVideoEntry, VideoInfo } from '../api/types';
import { store, type AppStoreState } from '../state/store';
import { createButton, openConfirmModal, type ToastManager } from '../ui';
import { clearExportCaches } from './exportScreen';
import { openDownloadModal } from './sourceDownload';

const recentThumbCache = new Map<string, string>();
const recentDurationCache = new Map<string, number>();
let cachedAnalyzedVideos: CachedVideoEntry[] = [];

async function openCachedExports(videoPath: string, toasts: ToastManager): Promise<void> {
  try {
    store.update({ statusMessage: 'Loading clips…' });
    const loaded = await client.analysisLoadCached(videoPath);
    recentDurationCache.set(loaded.video.path, loaded.video.duration);
    store.update({
      video: loaded.video,
      videoOrigin: { kind: 'file' },
      analysis: loaded.analysis,
      clips: loaded.clips,
      removedClips: [],
      results: [],
      activeTask: null,
      videoThumbPath: recentThumbCache.get(loaded.video.path) ?? null,
      statusMessage: `Loaded ${loaded.clips.length} clips`,
    });
    if (!recentThumbCache.has(loaded.video.path)) {
      const tThumb = Math.min(1.0, loaded.video.duration / 2);
      void client.thumbsGet(loaded.video.path, [tThumb], 480).then((thumbs) => {
        if (thumbs[0]?.path) {
          recentThumbCache.set(loaded.video.path, thumbs[0].path);
          store.update({ videoThumbPath: thumbs[0].path });
        }
      }).catch(() => undefined);
    }
    store.setWorkspace('export');
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    store.update({ statusMessage: 'Ready' });
    toasts.show(`Could not open clips: ${msg}`, 'danger');
  }
}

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

function triggerCreateClips(_toasts: ToastManager): void {
  const curState = store.getState();
  const v = curState.video;
  if (!v || curState.activeTask !== null) return;
  store.update({ analysisError: null });
  store.setWorkspace('analyze');
}

export async function probeAndLoadVideo(
  videoPath: string,
  toasts: ToastManager,
  origin: { kind: 'file' | 'link'; site?: string; url?: string } = { kind: 'file' },
): Promise<VideoInfo | null> {
  const curState = store.getState();
  const existingPath = curState.video?.path;
  if (origin.kind === 'file' && existingPath && existingPath === videoPath) {
    const fileName = existingPath.split(/[/\\]/).pop() ?? 'This video';
    const hasClips = curState.analysis?.video.path === existingPath && curState.clips.length > 0;
    openConfirmModal({
      title: 'Video already added',
      message: `"${fileName}" is already loaded and ready. Would you like to go ahead and create your clips?`,
      confirmLabel: 'Go to clips',
      cancelLabel: 'Stay here',
      variant: 'primary',
      onConfirm: () => {
        if (hasClips) {
          store.setWorkspace('export');
        } else {
          void client.analysisIsCached(existingPath).then((isCached) => {
            if (isCached) {
              void openCachedExports(existingPath, toasts);
            } else {
              void triggerCreateClips(toasts);
            }
          });
        }
      },
    });
    return curState.video;
  }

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

const SETUP_MOTIVATION_MESSAGES: readonly string[] = [
  'Get ready to turn long videos into scroll-stopping YouTube Shorts, Instagram Reels & Facebook Reels.',
  'Almost set. Your next viral YouTube Short or Instagram Reel is just moments away.',
  'Preparing your local AI studio so you can grow faster on YouTube, Instagram & Facebook.',
  'One-time setup. Soon you will clip, caption & post viral moments across YouTube, Instagram & Facebook.',
];

let setupMotivationTimer: number | null = null;
let setupLiveTimer: number | null = null;
let setupDisplayedFrac = 0;

export function renderSourceScreen(container: HTMLElement, state: AppStoreState, toasts: ToastManager): void {
  const hasLoadedWork = state.video !== null || state.analysis !== null || state.clips.length > 0;
  const setupSt = state.assetProvisioning.status;
  if ((setupSt === 'running' || setupSt === 'completed' || setupSt === 'error') && !hasLoadedWork) {
    const setupScreen = document.createElement('div');
    setupScreen.className = 'screen-setup';

    const card = document.createElement('div');
    card.className = 'vvc-card setup-card';
    card.dataset.testid = 'asset-provisioning-banner';

    const isError = setupSt === 'error';
    const isCompleted = setupSt === 'completed';

    if (isCompleted) {
      card.classList.add('setup-card--completed');
      const badge = document.createElement('div');
      badge.className = 'setup-card__done-icon';
      badge.dataset.testid = 'asset-done-tick';
      badge.setAttribute('aria-hidden', 'true');
      badge.innerHTML = `
        <svg width="48" height="48" viewBox="0 0 48 48" fill="none" xmlns="http://www.w3.org/2000/svg">
          <circle cx="24" cy="24" r="21.5" stroke="var(--select-blue)" stroke-width="2.5" fill="rgba(78, 168, 222, 0.14)"/>
          <path d="M14.5 24.5L21 31L33.5 18" stroke="var(--select-blue)" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
      `;
      card.appendChild(badge);
    }

    const title = document.createElement('h1');
    title.className = 't-section-title setup-card__title';
    title.textContent = isError
      ? 'Internet connection needed to finish first-time setup'
      : isCompleted
        ? 'Setup complete'
        : 'Setting up Viral Video Clipper';

    const msg = document.createElement('p');
    msg.className = 'setup-card__msg';
    msg.dataset.testid = 'asset-provisioning-msg';
    msg.textContent = isError
      ? 'Connect to the internet and click Retry to continue.'
      : isCompleted
        ? 'Everything is ready. You can start creating viral clips now.'
        : (state.assetProvisioning.message || 'Preparing smart speech & caption tools…');

    card.append(title, msg);

    if (isCompleted) {
      if (setupLiveTimer !== null) {
        window.clearInterval(setupLiveTimer);
        setupLiveTimer = null;
      }
      if (setupMotivationTimer !== null) {
        window.clearInterval(setupMotivationTimer);
        setupMotivationTimer = null;
      }
      const actions = document.createElement('div');
      actions.className = 'setup-card__actions setup-card__actions--center';
      const closeBtn = createButton({
        label: 'Close',
        variant: 'sm',
        id: 'btn-asset-close',
        onClick: () => {
          store.update({
            assetProvisioning: {
              status: 'ready',
              fraction: 1,
              message: 'All components ready',
              error: null,
            },
          });
        },
      });
      closeBtn.el.dataset.testid = 'asset-close-btn';
      actions.appendChild(closeBtn.el);
      card.appendChild(actions);
    } else if (!isError) {
      setupDisplayedFrac = Math.max(setupDisplayedFrac, state.assetProvisioning.fraction);
      const pct = Math.max(0, Math.min(100, Math.round(setupDisplayedFrac * 100)));
      const track = document.createElement('div');
      track.className = 'setup-card__track';
      const fill = document.createElement('div');
      fill.className = 'setup-card__fill';
      fill.dataset.testid = 'asset-provisioning-fill';
      fill.style.width = `${pct}%`;
      track.appendChild(fill);

      const meta = document.createElement('div');
      meta.className = 'setup-card__meta';
      const note = document.createElement('span');
      note.textContent = 'This only happens once on first launch.';
      const pctEl = document.createElement('span');
      pctEl.dataset.testid = 'asset-provisioning-pct';
      pctEl.textContent = `${pct}%`;
      meta.append(note, pctEl);

      if (setupLiveTimer !== null) {
        window.clearInterval(setupLiveTimer);
        setupLiveTimer = null;
      }
      setupLiveTimer = window.setInterval(() => {
        if (!fill.isConnected || !pctEl.isConnected) {
          if (setupLiveTimer !== null) {
            window.clearInterval(setupLiveTimer);
            setupLiveTimer = null;
          }
          return;
        }
        const cur = store.getState().assetProvisioning;
        if (cur.status !== 'running') return;
        const target = Math.max(setupDisplayedFrac, cur.fraction);
        if (setupDisplayedFrac < target) {
          setupDisplayedFrac = Math.min(target, setupDisplayedFrac + Math.max(0.005, (target - setupDisplayedFrac) * 0.35));
        } else if (setupDisplayedFrac < 0.94) {
          // Gentle live heartbeat while large chunks download so the bar feels responsive
          setupDisplayedFrac = Math.min(0.94, setupDisplayedFrac + 0.002);
        }
        const livePct = Math.max(0, Math.min(100, Math.round(setupDisplayedFrac * 100)));
        fill.style.width = `${livePct}%`;
        pctEl.textContent = `${livePct}%`;
      }, 250);

      if (setupMotivationTimer !== null) {
        window.clearInterval(setupMotivationTimer);
        setupMotivationTimer = null;
      }

      const motivationEl = document.createElement('p');
      motivationEl.className = 'setup-card__motivation';
      motivationEl.setAttribute('aria-live', 'polite');
      let motIdx = 0;
      motivationEl.textContent = SETUP_MOTIVATION_MESSAGES[motIdx] ?? '';
      setupMotivationTimer = window.setInterval(() => {
        if (!motivationEl.isConnected) {
          if (setupMotivationTimer !== null) {
            window.clearInterval(setupMotivationTimer);
            setupMotivationTimer = null;
          }
          return;
        }
        motIdx = (motIdx + 1) % SETUP_MOTIVATION_MESSAGES.length;
        motivationEl.textContent = SETUP_MOTIVATION_MESSAGES[motIdx] ?? '';
      }, 4500);

      card.append(track, meta, motivationEl);
    } else {
      const actions = document.createElement('div');
      actions.className = 'setup-card__actions';
      const retryBtn = createButton({
        label: 'Retry',
        variant: 'sm',
        id: 'btn-asset-retry',
        onClick: () => {
          setupDisplayedFrac = 0;
          store.update({
            assetProvisioning: { status: 'running', fraction: 0, message: 'Retrying setup…', error: null },
          });
          void client.assetsEnsure().catch((err) => {
            const errMsg = err instanceof Error ? err.message : 'Connect to the internet and try again.';
            store.update({
              assetProvisioning: {
                status: 'error',
                fraction: 0,
                message: 'Internet connection needed to finish first-time setup',
                error: errMsg,
              },
            });
          });
        },
      });
      retryBtn.el.dataset.testid = 'asset-retry-btn';
      actions.appendChild(retryBtn.el);
      card.appendChild(actions);
    }

    setupScreen.appendChild(card);
    container.replaceChildren(setupScreen);
    return;
  }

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
    if (e.dataTransfer) {
      e.dataTransfer.dropEffect = 'copy';
    }
    dropZone.classList.add('is-dragover');
  });
  dropZone.addEventListener('dragleave', (e) => {
    const related = e.relatedTarget as Node | null;
    if (!related || !dropZone.contains(related)) {
      dropZone.classList.remove('is-dragover');
    }
  });
  dropZone.addEventListener('drop', (e) => {
    e.preventDefault();
    e.stopPropagation();
    dropZone.classList.remove('is-dragover');
    if (store.getState().activeTask !== null) return;
    const file = e.dataTransfer?.files?.[0] as (File & { path?: string }) | undefined;
    if (!file) return;
    let filePath = '';
    try {
      filePath = client.api().getPathForFile?.(file) || file.path || '';
    } catch {
      filePath = file.path || '';
    }
    if (filePath) {
      void probeAndLoadVideo(filePath, toasts);
    } else {
      toasts.show('Could not read dropped file path.', 'warn');
    }
  });

  // 2. Primary CTA (UI_SPEC.md section 4.2)
  const ctaWrap = document.createElement('div');
  ctaWrap.className = 'add-cta-wrap';
  const createBtn = createButton({
    label: 'Create Viral Clips',
    variant: 'primary',
    id: 'btn-create-clips',
    disabled: !state.video || state.activeTask !== null,
    onClick: () => {
      void triggerCreateClips(toasts);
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

    const recentHeader = document.createElement('div');
    recentHeader.className = 'recent-section__header';

    const recentHeading = document.createElement('h2');
    recentHeading.className = 'recent-section__heading';
    recentHeading.textContent = 'Recent videos';

    const clearRecentBtn = createButton({
      label: 'Clear recent',
      variant: 'link',
      id: 'btn-clear-recent',
      onClick: () => {
        openConfirmModal({
          title: 'Clear recent videos?',
          message: 'This will remove all items from your recent videos list. Your video files on disk will not be deleted.',
          confirmLabel: 'Clear recent',
          cancelLabel: 'Keep',
          onConfirm: () => {
            const s = store.getState().settings;
            if (!s) return;
            const next = structuredClone(s);
            next.recent_videos = [];
            store.setSettings(next);
            void client.setSettings(next).then(() => {
              toasts.show('Recent videos cleared', 'info');
            }).catch((err) => {
              const msg = err instanceof Error ? err.message : String(err);
              toasts.show(`Could not clear recent videos: ${msg}`, 'danger');
            });
          },
        });
      },
    });
    clearRecentBtn.el.classList.add('recent-section__clear');

    recentHeader.append(recentHeading, clearRecentBtn.el);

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

    recentSection.append(recentHeader, grid);
    screen.appendChild(recentSection);
  }

  // 4. Previously analyzed videos (direct jump to Export tab)
  const analyzedSection = document.createElement('section');
  analyzedSection.className = 'recent-section';
  analyzedSection.id = 'analyzed-history-section';
  analyzedSection.setAttribute('aria-label', 'Previously analyzed');

  const renderAnalyzedList = (items: CachedVideoEntry[]): void => {
    analyzedSection.replaceChildren();
    if (items.length === 0) {
      analyzedSection.hidden = true;
      return;
    }
    analyzedSection.hidden = false;

    const analyzedHeader = document.createElement('div');
    analyzedHeader.className = 'recent-section__header';
    const analyzedHeading = document.createElement('h2');
    analyzedHeading.className = 'recent-section__heading';
    analyzedHeading.textContent = 'Previously analyzed';

    const clearAnalyzedBtn = createButton({
      label: 'Clear cache',
      variant: 'link',
      id: 'btn-clear-analyzed',
      onClick: () => {
        openConfirmModal({
          title: 'Clear all video cache?',
          message: 'This will delete all cached analysis data and clip history. Your original videos and exported files on disk will not be deleted.',
          confirmLabel: 'Clear cache',
          cancelLabel: 'Keep',
          onConfirm: () => {
            void client.cacheClear().then(() => {
              cachedAnalyzedVideos = [];
              recentThumbCache.clear();
              recentDurationCache.clear();
              clearExportCaches();
              store.resetSessionState();
              renderAnalyzedList([]);
              toasts.show('Video cache cleared', 'info');
            }).catch((err) => {
              const msg = err instanceof Error ? err.message : String(err);
              toasts.show(`Could not clear cache: ${msg}`, 'danger');
            });
          },
        });
      },
    });
    clearAnalyzedBtn.el.classList.add('recent-section__clear');

    void client.cacheInfo().then((info) => {
      if (clearAnalyzedBtn.el.isConnected && info.size_bytes > 0) {
        const mb = (info.size_bytes / (1024 * 1024)).toFixed(1);
        clearAnalyzedBtn.setLabel(`Clear cache (${mb} MB)`);
      }
    }).catch(() => undefined);

    analyzedHeader.append(analyzedHeading, clearAnalyzedBtn.el);

    const aGrid = document.createElement('div');
    aGrid.className = 'recent-grid';

    items.slice(0, 3).forEach((item) => {
      const card = document.createElement('div');
      card.className = 'recent-card';
      card.tabIndex = 0;
      card.setAttribute('role', 'button');
      card.setAttribute('aria-label', `View clips for ${item.title}`);

      const cachedThumb = recentThumbCache.get(item.path);
      if (cachedThumb) {
        const img = document.createElement('img');
        img.className = 'recent-card__img';
        img.src = toMediaUrl(cachedThumb);
        img.alt = item.title;
        card.appendChild(img);
      } else {
        const ph = document.createElement('div');
        ph.className = 'recent-card__placeholder';
        card.appendChild(ph);

        void client.thumbsGet(item.path, [1.0], 480).then((thumbs) => {
          if (thumbs[0]?.path) {
            recentThumbCache.set(item.path, thumbs[0].path);
            const img = document.createElement('img');
            img.className = 'recent-card__img';
            img.src = toMediaUrl(thumbs[0].path);
            img.alt = item.title;
            ph.replaceWith(img);
          }
        }).catch(() => undefined);
      }

      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'recent-card__delete';
      delBtn.setAttribute('aria-label', `Delete cache for ${item.title}`);
      delBtn.title = 'Delete cached analysis';
      delBtn.textContent = '×';
      delBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        openConfirmModal({
          title: 'Delete cached analysis?',
          message: `Remove cached clips and analysis for "${item.title}"? Your original video and exported files on disk will not be deleted.`,
          confirmLabel: 'Delete cache',
          cancelLabel: 'Keep',
          onConfirm: () => {
            void client.cacheDeleteVideo(item.path).then(() => {
              cachedAnalyzedVideos = cachedAnalyzedVideos.filter((v) => v.path !== item.path);
              recentThumbCache.delete(item.path);
              const cur = store.getState();
              if (cur.analysis?.video.path === item.path) {
                clearExportCaches();
                store.update({
                  analysis: null,
                  clips: [],
                  removedClips: [],
                  results: [],
                  lastRankedParams: null,
                });
              }
              renderAnalyzedList(cachedAnalyzedVideos);
              toasts.show('Cached analysis deleted', 'info');
            }).catch((err) => {
              const msg = err instanceof Error ? err.message : String(err);
              toasts.show(`Could not delete cache: ${msg}`, 'danger');
            });
          },
        });
      });

      const overlay = document.createElement('div');
      overlay.className = 'recent-card__overlay';

      const cardTitle = document.createElement('div');
      cardTitle.className = 'recent-card__title';
      cardTitle.textContent = videoDisplayTitle(item.path, item.duration);

      const cardAction = document.createElement('div');
      cardAction.className = 'recent-card__action';
      cardAction.textContent = item.clip_count > 0 ? `View ${item.clip_count} clips →` : 'View clips →';

      overlay.append(cardTitle, cardAction);
      card.append(delBtn, overlay);

      card.addEventListener('click', () => {
        void openCachedExports(item.path, toasts);
      });
      card.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          void openCachedExports(item.path, toasts);
        }
      });

      aGrid.appendChild(card);
    });

    analyzedSection.append(analyzedHeader, aGrid);
  };

  renderAnalyzedList(cachedAnalyzedVideos);
  screen.appendChild(analyzedSection);

  void client.analysisListCached().then((items) => {
    cachedAnalyzedVideos = items;
    if (analyzedSection.isConnected) {
      renderAnalyzedList(items);
    }
  }).catch(() => undefined);

  container.replaceChildren(screen);
}
