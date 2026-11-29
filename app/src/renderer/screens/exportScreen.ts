import { client } from '../api/client';
import type { ConflictPolicy, ExportPreflightItem, ExportSettings } from '../api/types';
import { icon, type IconName } from '../icons/sprite';
import { store, type AppStoreState, type ExportQueueItem } from '../state/store';
import { plural } from '../utils/format';
import {
  createBadge,
  createButton,
  createCard,
  createOutputFolderPicker,
  createSegmentedControl,
  createSwitch,
  ToastManager,
} from '../ui';
import { showConflictModal } from './export/conflictModal';
import { createNamingCard, formatNamingExample, saveUiPrefs } from './export/namingCard';
import { buildQueuePanel, updateQueuePanel } from './export/queuePanel';

export { updateQueuePanel as updateExportQueue };

interface PreviewCacheEntry {
  key: string;
  specText: string;
  faceHidden: boolean;
  faceClass: string;
  faceText: string;
  frames: Array<{ dataUrl: string; width: number; height: number; outW: number; outH: number } | null>;
}

let previewClipIdx = 0;
let previewDebounce: ReturnType<typeof setTimeout> | null = null;
let previewGen = 0;
let previewCache: PreviewCacheEntry | null = null;

function aspectIcon(key: string): IconName {
  if (key.includes('9:16')) return 'aspect-916';
  if (key.includes('4:5')) return 'aspect-45';
  if (key.includes('1:1')) return 'aspect-11';
  if (key.includes('16:9')) return 'aspect-169';
  return 'crop';
}

function canEnableFaceAware(exp: ExportSettings): boolean {
  const vertOrSq = exp.aspect === '9:16 Vertical' || exp.aspect === '4:5 Vertical' || exp.aspect === '1:1 Square';
  return vertOrSq && exp.fit === 'Crop to fill';
}

async function saveExportPatch(patch: Partial<ExportSettings>): Promise<void> {
  const cur = store.getState().settings;
  if (!cur) {
    return;
  }
  const next = structuredClone(cur);
  next.export = { ...next.export, ...patch };
  const inMemoryOutDir = next.export.output_dir;
  store.setSettings(next);
  const saved = await client.setSettings(next);
  saved.export.output_dir = inMemoryOutDir;
  store.setSettings(saved);
}

function fmtTimecode(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, '0')}`;
}

function buildInitialQueue(state: AppStoreState): ExportQueueItem[] {
  const exp = state.settings?.export;
  const stem = (state.video?.path.split(/[/\\]/).pop() ?? 'source.mp4').replace(/\.[^.]+$/, '');
  const approved = state.clips.filter((c) => c.approved);
  const ext = exp?.ext ?? '.mp4';
  const naming = state.uiPrefs.naming;
  const width = Math.max(2, String(Math.max(1, approved.length)).length);

  return approved.map((c, idx) => {
    const rank = idx + 1;
    let filename: string;
    if (naming.advanced_enabled) {
      const tpl = naming.advanced_template.trim() || 'score_{score}_{stem}_{rank:02d}';
      filename =
        tpl
          .replace(/\{score(?::[^}]*)?\}/g, String(c.final_score).padStart(2, '0'))
          .replace(/\{stem\}/g, stem)
          .replace(/\{rank:0*(\d+)d\}/g, (_m, w) => String(rank).padStart(Number(w), '0'))
          .replace(/\{rank\}/g, String(rank))
          .replace(/\{id\}/g, String(c.id)) + ext;
    } else {
      const parts: string[] = [];
      if (naming.add_score_prefix) parts.push(`score_${String(c.final_score).padStart(2, '0')}`);
      parts.push(naming.base_name.trim() || 'Clip');
      if (naming.add_source_stem) parts.push(stem);
      parts.push(String(rank).padStart(width, '0'));
      filename = `${parts.join('_')}${ext}`;
    }
    return {
      clipId: c.id,
      rank,
      filename,
      duration: Math.max(0.1, c.end - c.start),
      status: 'pending',
      encoder: '',
      seconds: null,
      error: null,
      notes: [],
      path: null,
    };
  });
}

export function renderExportScreen(container: HTMLElement, state: AppStoreState, toasts: ToastManager): void {
  const prevLeft = container.querySelector<HTMLElement>('#export-left-col')?.scrollTop ?? 0;
  const prevRight = container.querySelector<HTMLElement>('#export-right-col')?.scrollTop ?? 0;

  const exp = state.settings?.export;
  const catalog = state.catalog;
  if (!exp || !catalog) {
    return;
  }

  const busy = state.activeTask !== null;
  const approved = state.clips.filter((c) => c.approved);
  const layout = document.createElement('div');
  layout.className = 'an-two-col';

  // ================= LEFT COLUMN (Settings) =================
  const left = document.createElement('div');
  left.className = 'an-col';
  left.id = 'export-left-col';
  left.tabIndex = 0;
  left.setAttribute('aria-label', 'Export settings');

  // 1. Destination
  const cardDest = createCard({ title: 'Destination' });
  const folderPicker = createOutputFolderPicker({
    state,
    toasts,
    inputId: 'exp-output-input',
    browseBtnId: 'exp-browse-output',
    readoutId: 'exp-disk-readout',
  });
  cardDest.body.appendChild(folderPicker);

  // 1b. File Name Card (R9) + Preflight (R10)
  let latestPreflight: ExportPreflightItem[] = [];
  const namingCard = createNamingCard(state, (items) => {
    latestPreflight = items;
  });
  // Keep helper reference used for future extensions
  void formatNamingExample;

  // 2. Format, Quality & Mode
  const cardFmt = createCard({ title: 'Format & Quality' });
  const segFmt = createSegmentedControl({
    label: 'Container Format',
    options: catalog.formats.map((f) => ({ value: f.ext, label: f.label })),
    value: exp.ext,
    onChange: (val) => void saveExportPatch({ ext: val }),
  });
  const fmtDesc = document.createElement('div');
  fmtDesc.className = 'vvc-field-helper';
  fmtDesc.textContent = catalog.formats.find((f) => f.ext === exp.ext)?.desc ?? '';

  const segQual = createSegmentedControl({
    label: 'Quality',
    options: catalog.quality_levels.map((lbl, idx) => ({ value: String(idx), label: lbl.split(' - ')[0] ?? lbl })),
    value: String(exp.quality),
    onChange: (val) => void saveExportPatch({ quality: Number(val) }),
  });
  const qualDesc = document.createElement('div');
  qualDesc.className = 'vvc-field-helper';
  qualDesc.textContent = 'Higher quality increases file size and encode time.';

  const segMode = createSegmentedControl({
    label: 'Cut mode',
    options: [
      { value: 'precise', label: 'Precise (Re-encode)' },
      { value: 'copy', label: 'Fast copy' },
    ],
    value: exp.fast_copy ? 'copy' : 'precise',
    onChange: (val) => void saveExportPatch({ fast_copy: val === 'copy' }),
  });
  const modeDesc = document.createElement('div');
  modeDesc.className = 'vvc-field-helper';
  modeDesc.textContent = 'Precise re-encodes for frame-accurate cuts; Fast copy is instant but keyframe-aligned.';

  const needsReencode = exp.aspect !== 'Original' || exp.captions;
  if (exp.fast_copy && needsReencode) {
    const modeNote = document.createElement('div');
    modeNote.className = 'vvc-switch-reason';
    modeNote.textContent = exp.captions
      ? 'Burning captions requires re-encoding; Precise mode will be used.'
      : 'Reframing aspect ratio requires re-encoding; Precise mode will be used.';
    cardFmt.body.append(segFmt.el, fmtDesc, segQual.el, qualDesc, segMode.el, modeDesc, modeNote);
  } else {
    cardFmt.body.append(segFmt.el, fmtDesc, segQual.el, qualDesc, segMode.el, modeDesc);
  }

  const encName = state.hardware?.h264_encoder.name ?? 'libx264';
  const swHw = createSwitch({
    label: `Hardware Encoder (${encName})`,
    helper: state.hardware?.h264_encoder.hardware ? 'GPU-accelerated encoding available' : 'Software CPU encoding',
    checked: exp.use_hw_encoder,
    onChange: (checked) => void saveExportPatch({ use_hw_encoder: checked }),
  });
  cardFmt.body.appendChild(swHw.el);

  // 3. Framing
  const cardFrame = createCard({ title: 'Framing & Aspect Ratio' });
  const aspectGrid = document.createElement('div');
  aspectGrid.className = 'exp-aspect-grid';
  catalog.aspects.forEach((a) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `exp-aspect-btn ${exp.aspect === a.key ? 'is-selected' : ''}`;
    btn.dataset.aspectKey = a.key;
    btn.title = a.hint;
    const lbl = document.createElement('span');
    lbl.textContent = a.key.split(' ')[0] ?? a.key;
    btn.append(icon(aspectIcon(a.key), 18), lbl);
    btn.addEventListener('click', () => void saveExportPatch({ aspect: a.key }));
    aspectGrid.appendChild(btn);
  });

  const segFit = createSegmentedControl({
    label: 'Fit Mode',
    options: catalog.fit_modes.map((m) => ({ value: m.key, label: m.key })),
    value: exp.fit,
    onChange: (val) => void saveExportPatch({ fit: val }),
  });

  const segRes = createSegmentedControl({
    label: 'Output Resolution',
    options: catalog.resolution_presets.map((r) => ({ value: String(r.height), label: r.label })),
    value: String(exp.output_height),
    onChange: (val) => void saveExportPatch({ output_height: Number(val) }),
  });

  const faceAllowed = canEnableFaceAware(exp);
  const faceBackend = state.analysis?.signals.face_track.face_backend ?? 'none';
  let faceReason = '';
  if (!faceAllowed) {
    faceReason = 'Needs vertical/square + Crop to fill';
  } else if (state.analysis && faceBackend === 'none') {
    faceReason = 'No face detector found';
  }

  const swFace = createSwitch({
    label: 'Smart Face Tracking',
    helper: 'Follows speaker face smoothly across the frame',
    checked: exp.face_aware,
    disabled: !faceAllowed,
    disabledReason: faceReason,
    onChange: (checked) => void saveExportPatch({ face_aware: checked }),
  });
  swFace.el.id = 'exp-face-switch';
  cardFrame.body.append(aspectGrid, segFit.el, segRes.el, swFace.el);

  // 4. Captions Summary (read-only; customisation lives in Review -> Captions)
  const cardCap = createCard({ title: 'Captions' });
  const hasSubs = state.hardware?.has_subtitles_filter ?? true;
  const capRow = document.createElement('div');
  capRow.className = 'ks-row';
  const posCap = exp.caption_style.position.charAt(0).toUpperCase() + exp.caption_style.position.slice(1).toLowerCase();
  const sizePct = `${(exp.caption_style.size_ratio * 100).toFixed(1)}%`;
  const capSummaryText = !hasSubs
    ? 'Captions unavailable on this system'
    : exp.captions
      ? `On · ${posCap} · ${sizePct} · ${exp.caption_style.uppercase ? 'Uppercase' : 'Mixed case'}`
      : 'Off';
  const capBadge = createBadge(capSummaryText, !hasSubs ? 'warn' : exp.captions ? 'accent' : 'neutral');
  capBadge.id = 'exp-captions-summary';
  const customizeBtn = createButton({
    label: 'Customize in Review',
    variant: 'ghost',
    size: 'sm',
    onClick: () => {
      store.update({ reviewInspectorTab: 'captions' });
      store.setWorkspace('review');
    },
  });
  customizeBtn.el.id = 'exp-customize-captions';
  capRow.append(capBadge, customizeBtn.el);
  cardCap.body.appendChild(capRow);

  // Existing files policy card (R10)
  const cardConflict = createCard({ title: 'Existing Files' });
  const segConflict = createSegmentedControl({
    label: 'When files already exist',
    options: [
      { value: 'ask', label: 'Ask every time' },
      { value: 'replace', label: 'Replace' },
      { value: 'keep_both', label: 'Keep both' },
      { value: 'skip', label: 'Skip' },
    ],
    value: state.uiPrefs.conflict_policy,
    onChange: (val) => saveUiPrefs({ conflict_policy: val as ConflictPolicy }),
  });
  cardConflict.body.appendChild(segConflict.el);

  left.append(cardDest.el, namingCard, cardFmt.el, cardFrame.el, cardCap.el, cardConflict.el);

  // ================= RIGHT COLUMN (Preview, Action, Queue, Summary) =================
  const right = document.createElement('div');
  right.className = 'an-col exp-right';
  right.id = 'export-right-col';
  right.tabIndex = 0;
  right.setAttribute('aria-label', 'Export preview and queue');

  // 1. Live Output Preview (R17, R18)
  const cardPrev = createCard({ title: 'Live Output Preview' });
  const prevClips = approved.length > 0 ? approved : state.clips;
  if (previewClipIdx >= prevClips.length) previewClipIdx = 0;
  const activeClip = prevClips[previewClipIdx];

  const navRow = document.createElement('div');
  navRow.className = 'ks-row';
  const prevBtn = createButton({
    label: '',
    ariaLabel: 'Previous clip',
    iconName: 'step-back',
    variant: 'ghost',
    size: 'sm',
    disabled: prevClips.length <= 1,
    onClick: () => {
      previewClipIdx = (previewClipIdx - 1 + prevClips.length) % prevClips.length;
      renderExportScreen(container, store.getState(), toasts);
    },
  });
  prevBtn.el.id = 'exp-prev-clip';
  const clipCountLbl = document.createElement('span');
  clipCountLbl.className = 'vvc-field-helper mono';
  clipCountLbl.id = 'exp-clip-counter';
  clipCountLbl.textContent = prevClips.length > 0 ? `Clip ${previewClipIdx + 1} of ${prevClips.length}` : 'No clips';
  const nextBtn = createButton({
    label: '',
    ariaLabel: 'Next clip',
    iconName: 'step-forward',
    variant: 'ghost',
    size: 'sm',
    disabled: prevClips.length <= 1,
    onClick: () => {
      previewClipIdx = (previewClipIdx + 1) % prevClips.length;
      renderExportScreen(container, store.getState(), toasts);
    },
  });
  nextBtn.el.id = 'exp-next-clip';
  const specChip = createBadge('Calculating…', 'accent');
  specChip.id = 'exp-preview-spec';
  navRow.append(prevBtn.el, clipCountLbl, nextBtn.el, specChip);

  cardPrev.el.tabIndex = 0;
  cardPrev.el.addEventListener('keydown', (ev) => {
    if (prevClips.length <= 1) return;
    if (ev.key === 'ArrowLeft') {
      ev.preventDefault();
      previewClipIdx = (previewClipIdx - 1 + prevClips.length) % prevClips.length;
      renderExportScreen(container, store.getState(), toasts);
    } else if (ev.key === 'ArrowRight') {
      ev.preventDefault();
      previewClipIdx = (previewClipIdx + 1) % prevClips.length;
      renderExportScreen(container, store.getState(), toasts);
    }
  });

  const faceReasonEl = document.createElement('div');
  faceReasonEl.id = 'exp-face-reason';
  faceReasonEl.className = 'exp-face-reason exp-face-reason--ok';
  faceReasonEl.hidden = true;

  const strip = document.createElement('div');
  strip.className = 'exp-preview-strip';
  const frameImgs: HTMLImageElement[] = [];
  const frameCaps: HTMLElement[] = [];
  const timesForClip = activeClip
    ? [activeClip.start, (activeClip.start + activeClip.end) / 2, Math.max(activeClip.start, activeClip.end - 0.2)]
    : [0, 0, 0];
  ['Start', 'Middle', 'End'].forEach((lbl, idx) => {
    const cell = document.createElement('div');
    cell.className = 'exp-preview-cell';
    const cap = document.createElement('span');
    cap.className = 'vvc-field-helper mono';
    cap.textContent = activeClip ? `${lbl} · ${fmtTimecode(timesForClip[idx] ?? 0)}` : lbl;
    frameCaps.push(cap);
    const img = document.createElement('img');
    img.alt = `${lbl} preview frame`;
    frameImgs.push(img);
    cell.append(cap, img);
    strip.appendChild(cell);
  });
  cardPrev.body.append(navRow, faceReasonEl, strip);

  if (activeClip && state.video) {
    const cacheKey = `${state.video.path}|${activeClip.id}|${activeClip.start}|${activeClip.end}|${exp.aspect}|${exp.fit}|${exp.face_aware}|${exp.output_height}|${encName}`;
    if (previewCache && previewCache.key === cacheKey) {
      specChip.textContent = previewCache.specText;
      faceReasonEl.hidden = previewCache.faceHidden;
      faceReasonEl.className = previewCache.faceClass;
      faceReasonEl.textContent = previewCache.faceText;
      previewCache.frames.forEach((f, i) => {
        const img = frameImgs[i];
        if (f && img) {
          img.src = f.dataUrl;
          img.dataset.w = String(f.width);
          img.dataset.h = String(f.height);
          if (f.outW > 0 && f.outH > 0) {
            img.style.aspectRatio = `${f.outW} / ${f.outH}`;
          }
        }
      });
    } else {
      if (previewDebounce) clearTimeout(previewDebounce);
      const gen = ++previewGen;
      previewDebounce = setTimeout(() => {
        void (async () => {
          try {
            const ref = await client.reframePreview({
              aspect: exp.aspect,
              fit: exp.fit,
              face_aware: exp.face_aware,
              output_height: exp.output_height,
              t0: activeClip.start,
              t1: activeClip.end,
            });
            if (gen !== previewGen) return;
            const specText = `${ref.out_w}×${ref.out_h} · ${exp.aspect} · ${exp.fit} · ${encName}`;
            specChip.textContent = specText;

            let faceHidden = true;
            let faceClass = 'exp-face-reason exp-face-reason--ok';
            let faceText = '';
            if (exp.face_aware && canEnableFaceAware(exp) && ref.face_presence_pct !== null) {
              faceHidden = false;
              if (ref.face_presence_pct < 10) {
                faceClass = 'exp-face-reason exp-face-reason--warn';
                faceText = `Faces found in only ${ref.face_presence_pct}% of this clip. A centred crop will be used.`;
              } else {
                faceClass = 'exp-face-reason exp-face-reason--ok';
                faceText = `Face tracking on · faces in ${ref.face_presence_pct}% of this clip`;
              }
            }
            faceReasonEl.hidden = faceHidden;
            faceReasonEl.className = faceClass;
            faceReasonEl.textContent = faceText;

            const cachedFrames: PreviewCacheEntry['frames'] = [null, null, null];
            const times = [activeClip.start, (activeClip.start + activeClip.end) / 2, Math.max(activeClip.start, activeClip.end - 0.2)];
            for (let i = 0; i < times.length; i += 1) {
              const res = await client.frameGet({ path: state.video!.path, t: times[i]!, max_width: 360, vf_prefix: ref.vf_prefix });
              if (gen !== previewGen) return;
              if (res.data_url && frameImgs[i]) {
                frameImgs[i]!.src = res.data_url;
                frameImgs[i]!.dataset.w = String(res.width);
                frameImgs[i]!.dataset.h = String(res.height);
                if (ref.out_w > 0 && ref.out_h > 0) {
                  frameImgs[i]!.style.aspectRatio = `${ref.out_w} / ${ref.out_h}`;
                }
                cachedFrames[i] = {
                  dataUrl: res.data_url,
                  width: res.width,
                  height: res.height,
                  outW: ref.out_w,
                  outH: ref.out_h,
                };
              }
            }
            previewCache = {
              key: cacheKey,
              specText,
              faceHidden,
              faceClass,
              faceText,
              frames: cachedFrames,
            };
          } catch {
            // Ignore preview errors
          }
        })();
      }, 180);
    }
  }

  // 2. Export Action Card + Summary Strip
  const cardAct = createCard({ title: 'Batch Export' });
  const totalSec = approved.reduce((acc, c) => acc + Math.max(0.1, c.end - c.start), 0);
  const videoBitrate = state.video?.bit_rate && state.video.bit_rate > 0 ? state.video.bit_rate : 5_000_000;
  const qualityMult = exp.quality === 2 ? 1.4 : exp.quality === 0 ? 0.75 : 1.0;
  const estMb = Math.max(1, Math.round((totalSec * (videoBitrate / 8) * qualityMult) / (1024 * 1024)));
  const speedRatio = state.uiPrefs.last_export_mb_per_s && state.uiPrefs.last_export_mb_per_s > 0
    ? state.uiPrefs.last_export_mb_per_s
    : 4.0;
  const estMin = Math.max(1, Math.round(estMb / speedRatio / 60));

  const summaryStrip = document.createElement('div');
  summaryStrip.className = 'exp-summary-strip mono';
  summaryStrip.id = 'exp-summary-strip';
  summaryStrip.textContent = `${plural(approved.length, 'clip')} · ${fmtTimecode(totalSec)} total · ≈ ${estMb} MB (est.) · ≈ ${estMin} min (est.)`;
  cardAct.body.appendChild(summaryStrip);

  const canExport = approved.length > 0 && Boolean(exp.output_dir) && !busy;
  const reason = !exp.output_dir ? 'Choose an output folder' : approved.length === 0 ? 'Approve at least 1 clip in Review' : busy ? 'Task running' : '';
  const exportBtn = createButton({
    label: `Export ${plural(approved.length, 'clip')}`,
    variant: 'primary',
    size: 'lg',
    iconName: 'export',
    disabled: !canExport,
    disabledReason: reason,
    onClick: () => {
      void (async () => {
        const curState = store.getState();
        const curExp = curState.settings?.export;
        if (!curExp || !curExp.output_dir) return;

        let conflictMode: string = curState.uiPrefs.conflict_policy;
        let preflightItems = latestPreflight;
        if (preflightItems.length === 0) {
          const pf = await client.exportPreflight(curExp, curState.uiPrefs.naming);
          preflightItems = pf.items;
        }
        const conflicts = preflightItems.filter((i) => i.exists);
        if (conflicts.length > 0 && conflictMode === 'ask') {
          const { decision, remember } = await showConflictModal(conflicts);
          if (decision === 'cancel') {
            return;
          }
          conflictMode = decision;
          if (remember) {
            saveUiPrefs({ conflict_policy: decision });
          }
        } else if (conflictMode === 'ask') {
          conflictMode = 'replace';
        }

        const queue = buildInitialQueue(store.getState());
        store.update({
          exportQueue: queue,
          results: [],
          activeTask: { kind: 'export', stage: 'export', fraction: 0, message: `Exporting ${plural(queue.length, 'clip')}…`, eta_s: null },
          statusMessage: 'Exporting clips…',
        });
        const overridesStr: Record<string, { captions: boolean; caption_style: typeof curExp.caption_style }> = {};
        for (const [cid, ov] of Object.entries(curState.clipCaptionOverrides)) {
          overridesStr[cid] = ov;
        }
        void client.exportStart(structuredClone(curExp), {
          naming: curState.uiPrefs.naming,
          conflict_mode: conflictMode,
          ...(Object.keys(overridesStr).length > 0 ? { clip_caption_overrides: overridesStr } : {}),
          ...(Object.keys(curState.wordEdits).length > 0 ? { word_edits: curState.wordEdits } : {}),
        }).catch((err) => {
          store.update({ activeTask: null });
          toasts.show(err instanceof Error ? err.message : String(err), 'danger');
        });
      })();
    },
  });
  exportBtn.el.id = 'exp-start-btn';
  cardAct.body.appendChild(exportBtn.el);

  // 3. Export Queue
  const cardQueueEl = buildQueuePanel(state, toasts);

  // 4. Finish Summary
  if (state.results.length > 0 && !busy) {
    const okCount = state.results.filter((r) => r.ok && r.mode !== 'skipped').length;
    const skipCount = state.results.filter((r) => r.mode === 'skipped').length;
    const failCount = state.results.filter((r) => !r.ok).length;
    const parts = [`${okCount} exported`];
    if (skipCount > 0) parts.push(`${skipCount} skipped`);
    if (failCount > 0) parts.push(`${failCount} failed`);
    const cardSum = createCard({
      title: 'Export Complete',
      subtitle: parts.join(' · '),
    });
    const sumBtns = document.createElement('div');
    sumBtns.className = 'ks-row';
    sumBtns.append(
      createButton({
        label: 'Open Folder',
        variant: 'secondary',
        size: 'sm',
        onClick: () => {
          if (exp.output_dir) void client.api().openPath(exp.output_dir);
        },
      }).el,
      createButton({
        label: 'Open Report',
        variant: 'ghost',
        size: 'sm',
        onClick: () => {
          void client.reportOpen(exp.output_dir ?? undefined).then((r) => {
            if (r.csv_path) void client.api().openPath(r.csv_path);
          });
        },
      }).el,
    );
    cardSum.body.appendChild(sumBtns);
    right.append(cardPrev.el, cardAct.el, cardSum.el, cardQueueEl);
  } else {
    right.append(cardPrev.el, cardAct.el, cardQueueEl);
  }

  layout.append(left, right);
  container.replaceChildren(layout);
  left.scrollTop = prevLeft;
  right.scrollTop = prevRight;
}
