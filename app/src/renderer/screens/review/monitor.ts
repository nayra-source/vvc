import { client, toMediaUrl } from '../../api/client';
import type { CaptionEventsResult, ExportSettings, ReframePlanResult } from '../../api/types';
import { icon } from '../../icons/sprite';
import { reviewModel } from '../../state/reviewModel';
import { store } from '../../state/store';
import { createBadge, createButton, createSegmentedControl, createSelect } from '../../ui';
import { getEffectiveCaptionConfig } from './captionsTab';

function fmtClipTime(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, '0')}`;
}

function interpolateKeyframes(
  keyframes: Array<[number, number, number, number, number]>,
  tRel: number,
): [number, number, number, number] | null {
  if (keyframes.length === 0) return null;
  if (keyframes.length === 1 || tRel <= keyframes[0]![0]) {
    const k = keyframes[0]!;
    return [k[1], k[2], k[3], k[4]];
  }
  const last = keyframes[keyframes.length - 1]!;
  if (tRel >= last[0]) {
    return [last[1], last[2], last[3], last[4]];
  }
  for (let i = 0; i < keyframes.length - 1; i += 1) {
    const a = keyframes[i]!;
    const b = keyframes[i + 1]!;
    if (tRel >= a[0] && tRel <= b[0]) {
      const span = Math.max(1e-6, b[0] - a[0]);
      const alpha = (tRel - a[0]) / span;
      return [
        a[1] + (b[1] - a[1]) * alpha,
        a[2] + (b[2] - a[2]) * alpha,
        a[3] + (b[3] - a[3]) * alpha,
        a[4] + (b[4] - a[4]) * alpha,
      ];
    }
  }
  return [last[1], last[2], last[3], last[4]];
}

async function saveExportPatchFromReview(patch: Partial<ExportSettings>): Promise<void> {
  const cur = store.getState().settings;
  if (!cur) return;
  const next = structuredClone(cur);
  next.export = { ...next.export, ...patch };
  const inMemoryOutDir = next.export.output_dir;
  store.setSettings(next);
  const saved = await client.setSettings(next);
  saved.export.output_dir = inMemoryOutDir;
  store.setSettings(saved);
}

export function mountMonitor(host: HTMLElement): () => void {
  host.className = 'rev-pane rev-monitor';

  // Header: Output|Source toggle, Safe zones, compact Aspect + Fit controls, More in Export
  const hdr = document.createElement('div');
  hdr.className = 'rev-mon-hdr';

  const modeSeg = createSegmentedControl({
    label: 'Preview mode',
    options: [
      { value: 'output', label: 'Output' },
      { value: 'source', label: 'Source' },
    ],
    value: reviewModel.getState().previewAsOutput ? 'output' : 'source',
    onChange: (v) => reviewModel.updateState({ previewAsOutput: v === 'output' }, 'overlay'),
  });
  modeSeg.el.id = 'rev-preview-mode-seg';

  const safeBtn = createButton({
    label: 'Safe zones',
    iconName: 'safe-zone',
    variant: 'ghost',
    size: 'sm',
    onClick: () => reviewModel.updateState({ showSafeZones: !reviewModel.getState().showSafeZones }, 'overlay'),
  });
  safeBtn.el.id = 'rev-safe-zones-btn';

  const exp = store.getState().settings?.export;
  const aspectSelect = createSelect({
    label: 'Aspect',
    value: exp?.aspect ?? 'Original',
    options: [
      { value: 'Original', label: 'Original' },
      { value: '9:16 Vertical', label: '9:16' },
      { value: '4:5 Vertical', label: '4:5' },
      { value: '1:1 Square', label: '1:1' },
      { value: '16:9 Landscape', label: '16:9' },
    ],
    onChange: (val) => void saveExportPatchFromReview({ aspect: val }),
  });
  aspectSelect.el.id = 'rev-aspect-select';

  const fitSelect = createSelect({
    label: 'Fit',
    value: exp?.fit ?? 'Crop to fill',
    options: [
      { value: 'Crop to fill', label: 'Crop' },
      { value: 'Fit with bars', label: 'Bars' },
      { value: 'Blur background', label: 'Blur' },
    ],
    onChange: (val) => void saveExportPatchFromReview({ fit: val }),
  });
  fitSelect.el.id = 'rev-fit-select';

  const moreExportBtn = createButton({
    label: 'More in Export',
    variant: 'ghost',
    size: 'sm',
    iconName: 'external-link',
    onClick: () => store.setWorkspace('export'),
  });

  const specChip = createBadge('Output', 'accent');
  specChip.id = 'rev-spec-chip';

  hdr.append(modeSeg.el, safeBtn.el, aspectSelect.el, fitSelect.el, moreExportBtn.el, specChip);

  // Fallback reason banner
  const fallbackBanner = document.createElement('div');
  fallbackBanner.className = 'rev-fallback-banner';
  fallbackBanner.id = 'rev-fallback-reason';
  fallbackBanner.hidden = true;

  // Stage with phone-style rounded output frame + hidden/offscreen <video> + synced <canvas>
  const stage = document.createElement('div');
  stage.className = 'rev-stage';

  const frameBox = document.createElement('div');
  frameBox.className = 'rev-output-frame';
  frameBox.id = 'rev-output-frame';

  const video = document.createElement('video');
  video.className = 'rev-hidden-video';
  video.preload = 'auto';
  video.playsInline = true;
  video.style.position = 'absolute';
  video.style.width = '1px';
  video.style.height = '1px';
  video.style.opacity = '0';
  video.style.pointerEvents = 'none';

  const canvas = document.createElement('canvas');
  canvas.id = 'rev-preview-canvas';
  canvas.className = 'rev-preview-canvas';

  const capOverlay = document.createElement('div');
  capOverlay.id = 'rev-caption-overlay';
  capOverlay.className = 'rev-caption-overlay';
  capOverlay.hidden = true;

  frameBox.append(video, canvas, capOverlay);
  stage.appendChild(frameBox);

  // Clip-scoped seek bar + transport
  const seekWrap = document.createElement('div');
  seekWrap.className = 'rev-seek-wrap';
  const seekBar = document.createElement('input');
  seekBar.type = 'range';
  seekBar.id = 'rev-seek-bar';
  seekBar.className = 'vvc-range';
  seekBar.min = '0';
  seekBar.max = '1';
  seekBar.step = '0.02';
  seekBar.value = '0';
  seekBar.setAttribute('aria-label', 'Clip playback position');
  seekWrap.appendChild(seekBar);

  const transport = document.createElement('div');
  transport.className = 'rev-transport';

  const playBtn = createButton({
    label: '',
    ariaLabel: 'Play / Pause',
    iconName: 'play',
    variant: 'primary',
    size: 'sm',
    onClick: () => {
      if (video.paused) {
        const clip = reviewModel.selectedClip();
        if (clip && (video.currentTime < clip.start || video.currentTime >= clip.end - 0.05)) {
          video.currentTime = clip.start;
        }
        void video.play().catch(() => undefined);
      } else {
        video.pause();
      }
    },
  });
  playBtn.el.id = 'rev-play-btn';

  const back1sBtn = createButton({
    label: '-1s',
    iconName: 'step-back',
    variant: 'ghost',
    size: 'sm',
    onClick: () => reviewModel.setPlayhead(reviewModel.getState().playhead - 1, 'ui'),
  });
  const fwd1sBtn = createButton({
    label: '+1s',
    iconName: 'step-forward',
    variant: 'ghost',
    size: 'sm',
    onClick: () => reviewModel.setPlayhead(reviewModel.getState().playhead + 1, 'ui'),
  });

  const loopBtn = createButton({
    label: 'Loop',
    iconName: 'loop',
    variant: 'ghost',
    size: 'sm',
    onClick: () => reviewModel.updateState({ loop: !reviewModel.getState().loop }, 'ui'),
  });
  loopBtn.el.id = 'rev-loop-btn';

  const muteBtn = createButton({
    label: '',
    ariaLabel: 'Mute / Unmute',
    iconName: 'volume',
    variant: 'ghost',
    size: 'sm',
    onClick: () => {
      const nextMuted = !reviewModel.getState().muted;
      video.muted = nextMuted;
      reviewModel.updateState({ muted: nextMuted }, 'ui');
    },
  });

  const timeReadout = document.createElement('span');
  timeReadout.className = 'rev-timecode mono';
  timeReadout.id = 'rev-time-readout';
  timeReadout.textContent = '0:00 / 0:00';

  transport.append(playBtn.el, back1sBtn.el, fwd1sBtn.el, loopBtn.el, muteBtn.el, timeReadout);
  host.replaceChildren(hdr, fallbackBanner, stage, seekWrap, transport);

  let currentPlan: ReframePlanResult | null = null;
  let currentCapEvents: CaptionEventsResult | null = null;
  let lastCapKey = '';
  let capTimer: number | undefined;
  let lastLoadedVideo = '';
  let planGen = 0;

  const renderCaptionOverlay = (): void => {
    const clip = reviewModel.selectedClip();
    const curExp = store.getState().settings?.export;
    const asOutput = reviewModel.getState().previewAsOutput;
    if (!clip || !curExp || !asOutput) {
      capOverlay.hidden = true;
      return;
    }
    const eff = getEffectiveCaptionConfig(clip.id, curExp);
    const hasLibass = store.getState().hardware?.has_subtitles_filter ?? true;
    if (!eff.captions || !hasLibass || !currentCapEvents) {
      capOverlay.hidden = true;
      return;
    }

    const tRel = Math.max(0, (reviewModel.getState().playhead || clip.start) - clip.start);
    const ev = currentCapEvents.events.find((e) => tRel >= e.start && tRel <= e.end) ?? null;
    if (!ev) {
      capOverlay.hidden = true;
      return;
    }

    const ch = canvas.height || 360;
    const style = eff.style;
    const fontSizePx = Math.max(10, Math.round(style.size_ratio * ch));
    const marginVPx = Math.max(6, Math.round(style.margin_v_ratio * ch));
    const outlinePx = Math.max(0, style.outline * (ch / (currentCapEvents.out_h || 1080)));
    const pos = style.position.toLowerCase();

    capOverlay.hidden = false;
    capOverlay.style.fontFamily = `${currentCapEvents.font_family}, sans-serif`;
    capOverlay.style.fontSize = `${fontSizePx}px`;
    capOverlay.style.fontWeight = '700';
    capOverlay.style.lineHeight = '1.15';
    capOverlay.style.top = pos === 'top' ? `${marginVPx}px` : pos === 'middle' ? '50%' : 'auto';
    capOverlay.style.bottom = pos === 'bottom' ? `${marginVPx}px` : 'auto';
    capOverlay.style.transform = pos === 'middle' ? 'translateY(-50%)' : 'none';
    const oc = style.outline_color || '#000000';
    const r = outlinePx.toFixed(1);
    capOverlay.style.textShadow =
      outlinePx > 0
        ? `-${r}px -${r}px 0 ${oc}, ${r}px -${r}px 0 ${oc}, -${r}px ${r}px 0 ${oc}, ${r}px ${r}px 0 ${oc}`
        : 'none';

    const lineEl = document.createElement('div');
    lineEl.className = 'rev-cap-line';
    ev.words.forEach((w, idx) => {
      if (idx > 0) lineEl.appendChild(document.createTextNode(' '));
      const span = document.createElement('span');
      span.textContent = style.uppercase ? w.text.toUpperCase() : w.text;
      span.style.color = w.active ? style.highlight_color : style.primary_color;
      lineEl.appendChild(span);
    });
    const tag = document.createElement('span');
    tag.className = 'rev-cap-preview-tag';
    tag.textContent = 'Preview';
    capOverlay.replaceChildren(lineEl, tag);
  };

  const refreshCaptionEvents = (force = false): void => {
    const clip = reviewModel.selectedClip();
    const curExp = store.getState().settings?.export;
    if (!clip || !curExp) return;
    const eff = getEffectiveCaptionConfig(clip.id, curExp);
    const key = JSON.stringify({
      id: clip.id,
      s: clip.start,
      e: clip.end,
      wpl: eff.style.words_per_line,
      up: eff.style.uppercase,
      hi: eff.style.highlight_active_word,
      ed: store.getState().wordEdits,
    });
    if (!force && key === lastCapKey) {
      renderCaptionOverlay();
      return;
    }
    lastCapKey = key;
    window.clearTimeout(capTimer);
    capTimer = window.setTimeout(() => {
      void client
        .captionsEvents({
          clip_id: clip.id,
          t0: clip.start,
          t1: clip.end,
          aspect: curExp.aspect,
          fit: curExp.fit,
          output_height: curExp.output_height,
          style: eff.style,
          word_edits: store.getState().wordEdits,
        })
        .then((res) => {
          currentCapEvents = res;
          renderCaptionOverlay();
        })
        .catch(() => undefined);
    }, 150);
  };

  const updateSeekSlider = (clipStart: number, clipEnd: number, curTime: number): void => {
    const dur = Math.max(0.1, clipEnd - clipStart);
    const rel = Math.max(0, Math.min(dur, curTime - clipStart));
    seekBar.max = String(dur);
    seekBar.value = String(rel);
    const pct = Math.max(0, Math.min(100, (rel / dur) * 100));
    seekBar.style.setProperty('--slider-pct', `${pct}%`);
    timeReadout.textContent = `${fmtClipTime(rel)} / ${fmtClipTime(dur)}`;
  };

  const drawFrame = (): void => {
    const clip = reviewModel.selectedClip();
    const vInfo = store.getState().video;
    if (!vInfo) return;

    const rState = reviewModel.getState();
    const asOutput = rState.previewAsOutput;
    const plan = currentPlan;
    const outW = asOutput && plan ? plan.out_w : vInfo.width || 640;
    const outH = asOutput && plan ? plan.out_h : vInfo.height || 360;

    // Fit canvas within stage bounds while preserving true aspect ratio
    const stageRect = stage.getBoundingClientRect();
    const maxW = Math.max(200, stageRect.width - 24);
    const maxH = Math.max(160, stageRect.height - 24);
    const ratio = outW / Math.max(1, outH);
    let dispW = maxW;
    let dispH = dispW / ratio;
    if (dispH > maxH) {
      dispH = maxH;
      dispW = dispH * ratio;
    }
    const cw = Math.max(120, Math.round(dispW));
    const ch = Math.max(120, Math.round(dispH));
    if (canvas.width !== cw || canvas.height !== ch) {
      canvas.width = cw;
      canvas.height = ch;
    }
    frameBox.style.width = `${cw}px`;
    frameBox.style.height = `${ch}px`;
    canvas.dataset.outAspect = `${outW}:${outH}`;
    canvas.dataset.mode = plan?.mode ?? 'original';

    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, cw, ch);
    ctx.fillStyle = '#0F2237';
    ctx.fillRect(0, 0, cw, ch);

    const vw = video.videoWidth || vInfo.width;
    const vh = video.videoHeight || vInfo.height;
    const tRel = clip ? Math.max(0, (video.currentTime || clip.start) - clip.start) : 0;
    const cropRect = plan && plan.keyframes.length > 0 ? interpolateKeyframes(plan.keyframes, tRel) : null;
    if (cropRect) {
      canvas.dataset.cropRect = JSON.stringify({
        x: Math.round(cropRect[0]),
        y: Math.round(cropRect[1]),
        w: Math.round(cropRect[2]),
        h: Math.round(cropRect[3]),
      });
    }

    if (video.readyState >= 2 && vw > 0 && vh > 0) {
      if (asOutput && plan) {
        if (plan.mode === 'crop' && cropRect) {
          ctx.drawImage(video, cropRect[0], cropRect[1], cropRect[2], cropRect[3], 0, 0, cw, ch);
          canvas.dataset.blurLayers = '0';
        } else if (plan.mode === 'blur') {
          ctx.save();
          ctx.filter = 'blur(18px)';
          const coverScale = Math.max(cw / vw, ch / vh);
          const bw = vw * coverScale;
          const bh = vh * coverScale;
          ctx.drawImage(video, (cw - bw) / 2, (ch - bh) / 2, bw, bh);
          ctx.restore();
          const fitScale = Math.min(cw / vw, ch / vh);
          const fw = vw * fitScale;
          const fh = vh * fitScale;
          ctx.drawImage(video, (cw - fw) / 2, (ch - fh) / 2, fw, fh);
          canvas.dataset.blurLayers = '2';
        } else if (plan.mode === 'bars') {
          const fitScale = Math.min(cw / vw, ch / vh);
          const fw = vw * fitScale;
          const fh = vh * fitScale;
          ctx.drawImage(video, (cw - fw) / 2, (ch - fh) / 2, fw, fh);
          canvas.dataset.blurLayers = '0';
        } else {
          ctx.drawImage(video, 0, 0, cw, ch);
          canvas.dataset.blurLayers = '0';
        }
      } else {
        // Source view: draw full frame + dim outside cropRect + outline cropRect
        ctx.drawImage(video, 0, 0, cw, ch);
        if (cropRect) {
          const sx = (cropRect[0] / vw) * cw;
          const sy = (cropRect[1] / vh) * ch;
          const sw = (cropRect[2] / vw) * cw;
          const sh = (cropRect[3] / vh) * ch;
          ctx.save();
          ctx.fillStyle = 'rgba(15, 34, 55, 0.52)';
          ctx.fillRect(0, 0, cw, sy);
          ctx.fillRect(0, sy + sh, cw, ch - (sy + sh));
          ctx.fillRect(0, sy, sx, sh);
          ctx.fillRect(sx + sw, sy, cw - (sx + sw), sh);
          ctx.strokeStyle = '#00ABE4';
          ctx.lineWidth = 2;
          ctx.strokeRect(sx, sy, sw, sh);
          ctx.restore();
        }
      }
    }

    if (rState.showSafeZones) {
      ctx.save();
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.55)';
      ctx.setLineDash([4, 4]);
      ctx.lineWidth = 1;
      const topY = ch * 0.14;
      const botY = ch * 0.78;
      const rightX = cw * 0.88;
      ctx.strokeRect(cw * 0.05, topY, rightX - cw * 0.05, botY - topY);
      ctx.restore();
    }
  };

  const refreshPlan = (): void => {
    const clip = reviewModel.selectedClip();
    const curExp = store.getState().settings?.export;
    const vInfo = store.getState().video;
    if (!clip || !curExp || !vInfo) return;

    aspectSelect.setValue(curExp.aspect);
    fitSelect.setValue(curExp.fit);

    const gen = ++planGen;
    void client
      .reframePlan({
        clip_id: clip.id,
        t0: clip.start,
        t1: clip.end,
        aspect: curExp.aspect,
        fit: curExp.fit,
        face_aware: curExp.face_aware,
        output_height: curExp.output_height,
      })
      .then((plan) => {
        if (gen !== planGen) return;
        currentPlan = plan;
        specChip.textContent = `${plan.out_w}×${plan.out_h} · ${plan.aspect} · ${plan.mode}`;
        if (plan.fallback_reason) {
          fallbackBanner.hidden = false;
          fallbackBanner.textContent = plan.fallback_reason;
        } else {
          fallbackBanner.hidden = true;
          fallbackBanner.textContent = '';
        }
        drawFrame();
        renderCaptionOverlay();
      })
      .catch(() => undefined);
  };

  const syncVideoSource = (): void => {
    const vPath = store.getState().video?.path ?? '';
    if (vPath && vPath !== lastLoadedVideo) {
      lastLoadedVideo = vPath;
      video.src = toMediaUrl(vPath);
    }
  };

  seekBar.addEventListener('input', () => {
    const clip = reviewModel.selectedClip();
    if (!clip) return;
    const target = clip.start + Number(seekBar.value);
    reviewModel.setPlayhead(target, 'ui');
  });

  // Synced frame loop
  let destroyed = false;
  const onFrame = (): void => {
    if (destroyed) return;
    const clip = reviewModel.selectedClip();
    if (clip && !video.paused) {
      if (video.currentTime >= clip.end) {
        if (reviewModel.getState().loop) {
          video.currentTime = clip.start;
        } else {
          video.pause();
          video.currentTime = clip.end;
        }
      }
      reviewModel.setPlayhead(video.currentTime, 'player');
      updateSeekSlider(clip.start, clip.end, video.currentTime);
    }
    drawFrame();
    renderCaptionOverlay();
    const rvfc = (video as unknown as { requestVideoFrameCallback?: (cb: () => void) => number }).requestVideoFrameCallback;
    if (typeof rvfc === 'function' && !video.paused) {
      rvfc.call(video, onFrame);
    } else if (!video.paused) {
      requestAnimationFrame(onFrame);
    }
  };

  video.addEventListener('play', () => {
    playBtn.el.replaceChildren(icon('pause', 16));
    reviewModel.updateState({ isPlaying: true }, 'transport');
    onFrame();
  });
  video.addEventListener('pause', () => {
    playBtn.el.replaceChildren(icon('play', 16));
    reviewModel.updateState({ isPlaying: false }, 'transport');
    drawFrame();
  });
  video.addEventListener('loadeddata', drawFrame);
  video.addEventListener('seeked', drawFrame);

  const unsubModel = reviewModel.subscribe((rState, ev) => {
    const clip = reviewModel.selectedClip();
    loopBtn.el.classList.toggle('is-active', rState.loop);
    safeBtn.el.classList.toggle('is-active', rState.showSafeZones);
    if (ev === 'playhead') {
      if (Math.abs(video.currentTime - rState.playhead) > 0.04) {
        video.currentTime = rState.playhead;
      }
      if (clip) updateSeekSlider(clip.start, clip.end, rState.playhead);
      drawFrame();
      renderCaptionOverlay();
    } else if (ev === 'select' || ev === 'clips' || ev === 'edit') {
      syncVideoSource();
      if (clip) {
        if (video.currentTime < clip.start || video.currentTime > clip.end) {
          video.currentTime = clip.start;
        }
        updateSeekSlider(clip.start, clip.end, video.currentTime || clip.start);
      }
      refreshPlan();
  refreshCaptionEvents(true);
      refreshCaptionEvents(true);
    } else if (ev === 'overlay') {
      drawFrame();
      refreshCaptionEvents(false);
    }
  });

  const unsubStore = store.subscribe(() => {
    syncVideoSource();
    refreshPlan();
  refreshCaptionEvents(true);
    refreshCaptionEvents(false);
  });

  const ro = new ResizeObserver(() => drawFrame());
  ro.observe(stage);

  syncVideoSource();
  const initClip = reviewModel.selectedClip();
  if (initClip) {
    video.currentTime = initClip.start;
    updateSeekSlider(initClip.start, initClip.end, initClip.start);
  }
  refreshPlan();
  refreshCaptionEvents(true);

  return () => {
    destroyed = true;
    video.pause();
    ro.disconnect();
    unsubModel();
    unsubStore();
  };
}
