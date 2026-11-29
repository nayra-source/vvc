import type { CaptionEventsResult } from '../../api/types';
import { client } from '../../api/client';
import { reviewModel } from '../../state/reviewModel';
import { store } from '../../state/store';
import { createBadge, createButton, createCard, createField, createScoreRing, createTabs } from '../../ui';
import { getEffectiveCaptionConfig, renderCaptionsTab } from './captionsTab';

function fmtHms(sec: number): string {
  const s = Math.max(0, sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${rem.toFixed(3).padStart(6, '0')}`;
}

function parseHms(raw: string): number | null {
  const parts = raw.trim().split(':');
  if (parts.length === 1) {
    const v = Number(parts[0]);
    return Number.isFinite(v) && v >= 0 ? v : null;
  }
  if (parts.length === 2) {
    const m = Number(parts[0]);
    const s = Number(parts[1]);
    return Number.isFinite(m) && Number.isFinite(s) && m >= 0 && s >= 0 ? m * 60 + s : null;
  }
  if (parts.length === 3) {
    const h = Number(parts[0]);
    const m = Number(parts[1]);
    const s = Number(parts[2]);
    return Number.isFinite(h) && Number.isFinite(m) && Number.isFinite(s) && h >= 0 && m >= 0 && s >= 0
      ? h * 3600 + m * 60 + s
      : null;
  }
  return null;
}

function normalizeScorePct(raw: number): number {
  if (!Number.isFinite(raw)) return 0;
  // Backend scoring produces 0–100; unit/mock fixtures may pass 0–1.
  const pct = raw > 0 && raw <= 1 ? raw * 100 : raw;
  return Math.max(0, Math.min(100, Math.round(pct)));
}

function makeScoreBar(label: string, pct: number, reason: string): HTMLElement {
  const row = document.createElement('div');
  row.className = 'rev-score-bar-row';

  const top = document.createElement('div');
  top.className = 'rev-score-bar-top';
  const lbl = document.createElement('span');
  lbl.textContent = label;
  const val = document.createElement('span');
  val.className = 'mono';
  val.textContent = `${Math.round(pct)}%`;
  top.append(lbl, val);

  const track = document.createElement('div');
  track.className = 'rev-score-bar-track';
  const fill = document.createElement('div');
  fill.className = 'rev-score-bar-fill';
  fill.style.width = `${Math.max(0, Math.min(100, pct))}%`;
  track.appendChild(fill);

  const hint = document.createElement('div');
  hint.className = 'vvc-field-helper';
  hint.textContent = reason;

  row.append(top, track, hint);
  return row;
}

export function mountInspector(host: HTMLElement): () => void {
  host.className = 'rev-pane rev-inspector';

  let activeTab: 'clip' | 'captions' = store.getState().reviewInspectorTab;
  let cachedEvents: CaptionEventsResult | null = null;
  let eventsTimer: number | undefined;

  const tabBarHost = document.createElement('div');
  tabBarHost.className = 'rev-insp-tabs';
  const tabs = createTabs(
    [
      { id: 'clip', label: 'Clip' },
      { id: 'captions', label: 'Captions' },
    ],
    activeTab,
    (id) => {
      activeTab = id === 'captions' ? 'captions' : 'clip';
      store.update({ reviewInspectorTab: activeTab });
      renderAll();
    },
  );
  tabBarHost.appendChild(tabs.el);

  const body = document.createElement('div');
  body.className = 'rev-insp-scroll';
  body.id = 'rev-insp-scroll';
  body.tabIndex = 0;

  host.replaceChildren(tabBarHost, body);

  let wordEls: Array<{ start: number; end: number; btn: HTMLButtonElement }> = [];
  let lastClipId: number | null = null;

  const fetchCaptionEvents = (): void => {
    const clip = reviewModel.selectedClip();
    const exp = store.getState().settings?.export;
    if (!clip || !exp) return;
    window.clearTimeout(eventsTimer);
    eventsTimer = window.setTimeout(() => {
      const eff = getEffectiveCaptionConfig(clip.id, exp);
      void client
        .captionsEvents({
          clip_id: clip.id,
          t0: clip.start,
          t1: clip.end,
          aspect: exp.aspect,
          fit: exp.fit,
          output_height: exp.output_height,
          style: eff.style,
          word_edits: store.getState().wordEdits,
        })
        .then((res) => {
          cachedEvents = res;
        })
        .catch(() => undefined);
    }, 150);
  };

  const renderAll = (): void => {
    const clip = reviewModel.selectedClip();
    if (!clip) {
      const empty = document.createElement('div');
      empty.className = 'vvc-field-helper';
      empty.textContent = 'Select a clip to inspect scores, transcript, and trim.';
      body.replaceChildren(empty);
      wordEls = [];
      lastClipId = null;
      return;
    }

    if (activeTab === 'captions') {
      const prevCapScroll = body.scrollTop;
      renderCaptionsTab(body, clip, cachedEvents, () => {
        fetchCaptionEvents();
        reviewModel.updateState({}, 'overlay');
      });
      if (lastClipId === clip.id) {
        body.scrollTop = prevCapScroll;
      } else {
        body.scrollTop = 0;
        lastClipId = clip.id;
      }
      return;
    }

    const prevScroll = body.scrollTop;
    const minD = store.getState().settings?.analysis.min_duration ?? 15;
    const maxD = store.getState().settings?.analysis.max_duration ?? 60;
    const dur = clip.end - clip.start;

    // 1. Scores Card
    const cardScores = createCard({ title: 'Scores' });
    const scoreTop = document.createElement('div');
    scoreTop.className = 'rev-score-top';
    const ring = createScoreRing(clip.final_score, 48);
    const scoreMeta = document.createElement('div');
    scoreMeta.className = 'vvc-field-helper';
    scoreMeta.textContent = `Clip ${clip.rank} · ${clip.hook_mode === 'llm' ? 'AI Hook' : 'Heuristic Hook'}`;
    scoreTop.append(ring.el, scoreMeta);

    const wpmNorm = Math.min(100, Math.round((clip.wpm / 180) * 100));
    const barsWrap = document.createElement('div');
    barsWrap.className = 'rev-score-bars';
    barsWrap.append(
      makeScoreBar('Hook', normalizeScorePct(clip.text_score), clip.hook_text ? 'Strong opening phrase' : 'Opening transcript'),
      makeScoreBar('Audio energy', normalizeScorePct(clip.audio_score), 'Vocal loudness & peak dynamics'),
      makeScoreBar('Visual dynamics', normalizeScorePct(clip.visual_score), 'Motion & face framing'),
      makeScoreBar('Speaking pace', wpmNorm, `${Math.round(clip.wpm)} WPM`),
    );
    cardScores.body.append(scoreTop, barsWrap);

    // 2. Transcript Card
    const cardTrans = createCard({ title: 'Transcript' });
    const transBox = document.createElement('div');
    transBox.className = 'rev-trans-box';
    transBox.id = 'rev-transcript-box';
    const words = reviewModel.wordsForClip(clip);
    wordEls = [];
    if (words.length === 0) {
      const noWords = document.createElement('span');
      noWords.className = 'vvc-field-helper';
      noWords.textContent = clip.text || 'No speech detected in this clip.';
      transBox.appendChild(noWords);
    } else {
      for (const w of words) {
        const wb = document.createElement('button');
        wb.type = 'button';
        wb.className = 'rev-word-btn';
        wb.textContent = w.text;
        wb.title = `${fmtHms(w.start)} (click to seek)`;
        wb.addEventListener('click', () => reviewModel.setPlayhead(w.start, 'transcript'));
        transBox.appendChild(wb);
        wordEls.push({ start: w.start, end: w.end, btn: wb });
      }
    }
    cardTrans.body.appendChild(transBox);

    // 3. Trim Card
    const cardTrim = createCard({ title: 'Trim' });
    const startFld = createField({ label: 'Start (HH:MM:SS.mmm)', value: fmtHms(clip.start) });
    startFld.input.id = 'rev-trim-start';
    startFld.input.classList.add('mono');
    startFld.input.addEventListener('change', () => {
      const parsed = parseHms(startFld.input.value);
      if (parsed === null || parsed >= clip.end - 0.5) {
        startFld.setError('Must be valid time before End');
      } else {
        startFld.setError('');
        reviewModel.updateClipTrim(clip.id, parsed, clip.end);
      }
    });

    const startNudgeRow = document.createElement('div');
    startNudgeRow.className = 'rev-nudge-row';
    for (const d of [-1, -0.25, 0.25, 1]) {
      startNudgeRow.appendChild(
        createButton({
          label: `${d > 0 ? '+' : ''}${d}s`,
          variant: 'ghost',
          size: 'sm',
          onClick: () => reviewModel.nudgeStart(d),
        }).el,
      );
    }
    startNudgeRow.appendChild(
      createButton({
        label: 'Set start to playhead',
        variant: 'secondary',
        size: 'sm',
        onClick: () => reviewModel.updateClipTrim(clip.id, reviewModel.getState().playhead, clip.end),
      }).el,
    );

    const endFld = createField({ label: 'End (HH:MM:SS.mmm)', value: fmtHms(clip.end) });
    endFld.input.id = 'rev-trim-end';
    endFld.input.classList.add('mono');
    endFld.input.addEventListener('change', () => {
      const parsed = parseHms(endFld.input.value);
      if (parsed === null || parsed <= clip.start + 0.5) {
        endFld.setError('Must be valid time after Start');
      } else {
        endFld.setError('');
        reviewModel.updateClipTrim(clip.id, clip.start, parsed);
      }
    });

    const endNudgeRow = document.createElement('div');
    endNudgeRow.className = 'rev-nudge-row';
    for (const d of [-1, -0.25, 0.25, 1]) {
      endNudgeRow.appendChild(
        createButton({
          label: `${d > 0 ? '+' : ''}${d}s`,
          variant: 'ghost',
          size: 'sm',
          onClick: () => reviewModel.nudgeEnd(d),
        }).el,
      );
    }
    endNudgeRow.appendChild(
      createButton({
        label: 'Set end to playhead',
        variant: 'secondary',
        size: 'sm',
        onClick: () => reviewModel.updateClipTrim(clip.id, clip.start, reviewModel.getState().playhead),
      }).el,
    );

    const lenRow = document.createElement('div');
    lenRow.className = 'ks-row';
    const lenStatus = dur < minD ? `Short (< ${minD}s)` : dur > maxD ? `Long (> ${maxD}s)` : 'In range';
    const lenKind = dur < minD || dur > maxD ? 'warn' : 'ok';
    lenRow.append(createBadge(`Length: ${dur.toFixed(1)}s · ${lenStatus}`, lenKind));

    const trimActions = document.createElement('div');
    trimActions.className = 'rev-nudge-row';
    trimActions.append(
      createButton({
        label: 'Snap to sentence',
        variant: 'secondary',
        size: 'sm',
        onClick: () => reviewModel.snapToSentence(clip.id, false),
      }).el,
      createButton({
        label: 'Reset to detected',
        variant: 'ghost',
        size: 'sm',
        onClick: () => reviewModel.revertClip(clip.id),
      }).el,
    );

    cardTrim.body.append(startFld.el, startNudgeRow, endFld.el, endNudgeRow, lenRow, trimActions);

    body.replaceChildren(cardScores.el, cardTrans.el, cardTrim.el);
    if (lastClipId === clip.id) {
      body.scrollTop = prevScroll;
    } else {
      body.scrollTop = 0;
      lastClipId = clip.id;
    }
  };

  const highlightActiveWord = (t: number): void => {
    for (const w of wordEls) {
      w.btn.classList.toggle('is-active', t >= w.start && t <= w.end);
    }
  };

  renderAll();
  fetchCaptionEvents();
  const unsub = reviewModel.subscribe((rState, ev) => {
    if (ev === 'select' || ev === 'clips' || ev === 'edit') {
      renderAll();
      fetchCaptionEvents();
    } else if (ev === 'playhead' || ev === 'playhead-tick') {
      highlightActiveWord(rState.playhead);
    }
  });

  return () => unsub();
}
