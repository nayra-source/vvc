import { client, toMediaUrl } from '../api/client';
import type { ScoredClip } from '../api/types';
import { store, type AppStoreState } from '../state/store';
import { createBadge, createButton, createCheckbox, openCaptionModal, type ToastManager } from '../ui';
import { openTrimModal } from '../ui/TrimModal';
import { plural } from '../utils/format';

let focusedClipId: number | null = null;
const clipThumbCache = new Map<string, string>();

function fmtDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, '0')}`;
}

function splitHookWords(clip: ScoredClip): { lead: string; accent: string } {
  const raw = (clip.hook_text || clip.text || 'WATCH THIS').trim();
  const words = raw.split(/\s+/).slice(0, 6);
  if (words.length <= 1) {
    return { lead: '', accent: words[0] ?? 'THIS' };
  }
  const last = words[words.length - 1] ?? '';
  return { lead: words.slice(0, -1).join(' '), accent: last };
}

function buildHookMarkup(lead: string, accent: string, accentClass: string): DocumentFragment {
  const frag = document.createDocumentFragment();
  if (lead) {
    frag.appendChild(document.createTextNode(`${lead} `));
  }
  const span = document.createElement('span');
  span.className = accentClass;
  span.textContent = accent;
  frag.appendChild(span);
  return frag;
}

async function resolveDefaultExportDir(state: AppStoreState): Promise<string | null> {
  const existing = state.settings?.export.output_dir;
  if (existing) {
    return existing;
  }
  let targetDir = '';
  try {
    const paths = await client.api().appPaths();
    const sep = paths.platform === 'win32' ? '\\' : '/';
    const base = paths.videos || paths.home;
    if (base) {
      targetDir = `${base.replace(/[/\\]+$/, '')}${sep}Viral Clips`;
      await client.api().mkdir(targetDir);
      const check = await client.api().diskSpace(targetDir);
      if (check.exists && check.writable) {
        return targetDir;
      }
    }
  } catch {
    // Fall back to folder dialog below
  }
  const picked = await client.api().chooseFolderDialog(targetDir || undefined);
  return picked;
}

export function renderExportScreen(container: HTMLElement, state: AppStoreState, toasts: ToastManager): void {
  const prevLeftScroll = container.querySelector<HTMLElement>('.export-left')?.scrollTop ?? 0;
  const clips = state.clips;
  if (focusedClipId === null || !clips.some((c) => c.id === focusedClipId)) {
    focusedClipId = clips[0]?.id ?? null;
  }

  const screen = document.createElement('div');
  screen.className = 'screen-export';

  const body = document.createElement('div');
  body.className = 'export-body';

  // Left column: Heading + 2-column clip grid
  const left = document.createElement('div');
  left.className = 'export-left';

  const heading = document.createElement('h1');
  heading.className = 't-page-title export-heading';
  heading.textContent = `${clips.length} ${clips.length === 1 ? 'clip is' : 'clips are'} ready`;

  const subtitleRow = document.createElement('div');
  subtitleRow.className = 'export-subtitle-row';

  const subtitle = document.createElement('p');
  subtitle.className = 't-subtitle export-subtitle';
  subtitle.textContent = 'We found the most shareable moments for you';

  const customizeCapsBtn = document.createElement('button');
  customizeCapsBtn.type = 'button';
  customizeCapsBtn.className = 'export-status__reveal';
  customizeCapsBtn.textContent = 'Customize captions';
  customizeCapsBtn.addEventListener('click', () => openCaptionModal(toasts));

  subtitleRow.append(subtitle, customizeCapsBtn);

  const grid = document.createElement('div');
  grid.className = 'clip-grid';

  clips.forEach((clip) => {
    const card = document.createElement('div');
    card.className = `clip-card${clip.id === focusedClipId ? ' is-focused' : ''}`;
    card.tabIndex = 0;
    card.setAttribute('role', 'button');
    card.setAttribute('aria-label', `Preview clip ${clip.rank}`);

    // Thumbnail (9:16)
    const thumbWrap = document.createElement('div');
    thumbWrap.className = 'clip-card__thumb';

    const thumbKey = `${state.video?.path ?? ''}:${clip.id}:${clip.start.toFixed(1)}`;
    const cachedThumb = clipThumbCache.get(thumbKey);
    if (cachedThumb) {
      const img = document.createElement('img');
      img.className = 'clip-card__thumb-img';
      img.src = toMediaUrl(cachedThumb);
      img.alt = `Clip ${clip.rank}`;
      thumbWrap.appendChild(img);
    } else if (state.video) {
      const mid = clip.start + (clip.end - clip.start) / 2;
      void client.thumbsGet(state.video.path, [mid], 320).then((res) => {
        if (res[0]?.path) {
          clipThumbCache.set(thumbKey, res[0].path);
          const img = document.createElement('img');
          img.className = 'clip-card__thumb-img';
          img.src = toMediaUrl(res[0].path);
          img.alt = `Clip ${clip.rank}`;
          thumbWrap.prepend(img);
        }
      }).catch(() => undefined);
    }

    const thumbOverlay = document.createElement('div');
    thumbOverlay.className = 'clip-card__thumb-overlay';
    const hookEl = document.createElement('div');
    hookEl.className = 'clip-card__hook';
    const { lead, accent } = splitHookWords(clip);
    hookEl.appendChild(buildHookMarkup(lead, accent, 'clip-card__hook-accent'));
    thumbOverlay.appendChild(hookEl);
    thumbWrap.appendChild(thumbOverlay);

    // Right column: duration, badge, checkbox, Trim
    const meta = document.createElement('div');
    meta.className = 'clip-card__meta';

    const dur = document.createElement('div');
    dur.className = 'clip-card__duration';
    dur.textContent = fmtDuration(clip.end - clip.start);

    const badge = createBadge(clip.final_score >= 70 ? 'great' : 'good');

    const cb = createCheckbox({
      checked: clip.approved,
      ariaLabel: `Select clip ${clip.rank} for download`,
      onChange: (checked) => {
        const nextClips = store.getState().clips.map((c) =>
          c.id === clip.id ? { ...c, approved: checked } : c,
        );
        store.update({ clips: nextClips });
        void client.clipsUpdate(nextClips).catch(() => undefined);
      },
    });

    const actionsRow = document.createElement('div');
    actionsRow.className = 'clip-card__actions';

    const trimBtn = document.createElement('button');
    trimBtn.type = 'button';
    trimBtn.className = 'clip-card__trim';
    trimBtn.textContent = 'Trim';
    trimBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const v = store.getState().video;
      if (v) {
        openTrimModal(clip, v, toasts);
      }
    });

    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'clip-card__delete';
    deleteBtn.setAttribute('aria-label', `Delete clip ${clip.rank}`);
    deleteBtn.textContent = 'Delete';
    deleteBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      void client.clipsRemove([clip.id]).then((res) => {
        if (focusedClipId === clip.id) {
          focusedClipId = res.clips[0]?.id ?? null;
        }
        store.update({ clips: res.clips, removedClips: res.removed_clips });
        toasts.show(`Clip ${clip.rank} deleted`, 'info', 5000, {
          label: 'Undo',
          onClick: () => {
            void client.clipsRestore([clip.id]).then((restored) => {
              store.update({ clips: restored.clips, removedClips: restored.removed_clips });
            }).catch(() => undefined);
          },
        });
      }).catch((err) => {
        const msg = err instanceof Error ? err.message : String(err);
        toasts.show(`Could not delete clip: ${msg}`, 'danger');
      });
    });

    actionsRow.append(trimBtn, deleteBtn);
    meta.append(dur, badge, cb.el, actionsRow);
    card.append(thumbWrap, meta);

    const focusClip = (): void => {
      if (focusedClipId !== clip.id) {
        focusedClipId = clip.id;
        renderExportScreen(container, store.getState(), toasts);
      }
    };
    card.addEventListener('click', focusClip);
    card.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        focusClip();
      }
    });

    grid.appendChild(card);
  });

  left.append(heading, subtitleRow, grid);

  // Right column: Phone preview (UI_SPEC.md section 6.3)
  const right = document.createElement('div');
  right.className = 'export-right';

  const focusedClip = clips.find((c) => c.id === focusedClipId) ?? clips[0] ?? null;
  const phone = document.createElement('div');
  phone.className = 'phone-frame';

  const notch = document.createElement('div');
  notch.className = 'phone-frame__notch';
  notch.setAttribute('aria-hidden', 'true');

  const phoneScreen = document.createElement('div');
  phoneScreen.className = 'phone-frame__screen';

  if (focusedClip && state.video) {
    const vid = document.createElement('video');
    vid.className = 'phone-frame__media';
    vid.src = toMediaUrl(state.video.path);
    vid.preload = 'metadata';
    vid.playsInline = true;
    vid.addEventListener('loadedmetadata', () => {
      vid.currentTime = focusedClip.start;
    });
    const exp = state.settings?.export;
    void client.reframePreview({
      aspect: exp?.aspect ?? '9:16 Vertical',
      fit: exp?.fit ?? 'Crop to fill',
      face_aware: exp?.face_aware ?? true,
      output_height: exp?.output_height ?? 0,
      t0: focusedClip.start,
      t1: focusedClip.end,
      t: focusedClip.start + (focusedClip.end - focusedClip.start) * 0.5,
    }).then((ref) => {
      const vw = state.video?.width ?? 0;
      const vh = state.video?.height ?? 0;
      if (vw > 0 && vh > 0 && ref.crop_rect.w > 0 && ref.crop_rect.h > 0) {
        const cxPct = ((ref.crop_rect.x + ref.crop_rect.w * 0.5) / vw) * 100;
        const cyPct = ((ref.crop_rect.y + ref.crop_rect.h * 0.5) / vh) * 100;
        vid.style.objectPosition = `${cxPct.toFixed(1)}% ${cyPct.toFixed(1)}%`;
      }
    }).catch(() => undefined);
    vid.addEventListener('timeupdate', () => {
      if (vid.currentTime >= focusedClip.end) {
        vid.pause();
        vid.currentTime = focusedClip.start;
        playBtn.setAttribute('aria-label', 'Play clip preview');
        playBtn.textContent = '▶';
      }
    });

    const phoneOverlay = document.createElement('div');
    phoneOverlay.className = 'phone-frame__overlay';
    const phoneHook = document.createElement('div');
    phoneHook.className = 'phone-frame__hook';
    const { lead, accent } = splitHookWords(focusedClip);
    phoneHook.appendChild(buildHookMarkup(lead, accent, 'phone-frame__hook-accent'));
    phoneOverlay.appendChild(phoneHook);

    const playBtn = document.createElement('button');
    playBtn.type = 'button';
    playBtn.className = 'phone-frame__play-btn';
    playBtn.setAttribute('aria-label', 'Play clip preview');
    playBtn.textContent = '▶';
    playBtn.addEventListener('click', () => {
      if (vid.paused) {
        if (vid.currentTime < focusedClip.start || vid.currentTime >= focusedClip.end) {
          vid.currentTime = focusedClip.start;
        }
        void vid.play();
        playBtn.setAttribute('aria-label', 'Pause clip preview');
        playBtn.textContent = '❚❚';
      } else {
        vid.pause();
        playBtn.setAttribute('aria-label', 'Play clip preview');
        playBtn.textContent = '▶';
      }
    });

    phoneScreen.append(vid, phoneOverlay, playBtn);
  }

  phone.append(notch, phoneScreen);
  const previewBox = document.createElement('div');
  previewBox.className = 'export-preview-box';
  previewBox.appendChild(phone);
  right.appendChild(previewBox);

  body.append(left, right);

  // Bottom action bar (UI_SPEC.md section 6.4)
  const footer = document.createElement('footer');
  footer.className = 'export-footer';
  const footerInner = document.createElement('div');
  footerInner.className = 'export-footer__inner';

  const selectedCount = clips.filter((c) => c.approved).length;
  const isExporting = state.activeTask?.kind === 'export';
  const exportPct = isExporting ? Math.round((state.activeTask?.fraction ?? 0) * 100) : 0;

  const downloadBtn = createButton({
    label: isExporting ? `Downloading… ${exportPct}%` : `Download ${plural(selectedCount, 'clip')}`,
    variant: 'export',
    id: 'btn-export-download',
    disabled: selectedCount === 0 || isExporting,
    onClick: () => {
      void (async () => {
        const curState = store.getState();
        const curSettings = curState.settings;
        if (!curSettings) return;

        const outDir = await resolveDefaultExportDir(curState);
        if (!outDir) {
          toasts.show('Choose a folder to save your clips', 'warn');
          return;
        }

        const nextSettings = structuredClone(curSettings);
        nextSettings.export.output_dir = outDir;
        store.setSettings(nextSettings);
        void client.setSettings(nextSettings).catch(() => undefined);

        store.update({
          results: [],
          activeTask: {
            kind: 'export',
            stage: 'export',
            fraction: 0,
            message: 'Exporting clips…',
            eta_s: null,
          },
        });

        try {
          await client.exportStart(nextSettings.export, {
            naming: curState.uiPrefs.naming,
            conflict_mode: 'keep_both',
          });
        } catch (err) {
          const msg = err instanceof Error ? err.message : String(err);
          store.update({ activeTask: null });
          toasts.show(`Export failed: ${msg}`, 'danger');
        }
      })();
    },
  });

  const statusSlot = document.createElement('div');
  statusSlot.className = 'export-status';
  const okResults = state.results.filter((r) => r.ok && r.mode !== 'skipped');
  if (!isExporting && okResults.length > 0) {
    const checkIcon = document.createElement('span');
    checkIcon.innerHTML = `
      <svg width="28" height="28" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
        <circle cx="14" cy="14" r="12.5" stroke="var(--ok)" stroke-width="2"/>
        <path d="M8.5 14.5L12.2 18L19.5 10.5" stroke="var(--ok)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
    `;
    const statusText = document.createElement('span');
    statusText.textContent = 'Saved to your Viral Clips folder';

    const revealBtn = document.createElement('button');
    revealBtn.type = 'button';
    revealBtn.className = 'export-status__reveal';
    revealBtn.textContent = 'Open folder';
    revealBtn.addEventListener('click', () => {
      const firstPath = okResults[0]?.path;
      if (firstPath) {
        void client.api().revealInFolder(firstPath);
      } else if (state.settings?.export.output_dir) {
        void client.api().openPath(state.settings.export.output_dir);
      }
    });

    statusSlot.append(checkIcon, statusText, revealBtn);
  } else {
    statusSlot.hidden = true;
  }

  footerInner.append(downloadBtn.el, statusSlot);
  footer.appendChild(footerInner);

  screen.append(body, footer);
  container.querySelectorAll<HTMLVideoElement>('video').forEach((v) => {
    v.pause();
    v.removeAttribute('src');
    v.load();
  });
  container.replaceChildren(screen);
  if (prevLeftScroll > 0) {
    const nextLeft = container.querySelector<HTMLElement>('.export-left');
    if (nextLeft) {
      nextLeft.scrollTop = prevLeftScroll;
    }
  }
}
