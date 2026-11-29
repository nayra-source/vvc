import { client } from '../../api/client';
import type { CaptionEventsResult, CaptionStyle, ExportSettings, ScoredClip } from '../../api/types';
import { reviewModel } from '../../state/reviewModel';
import { store } from '../../state/store';
import {
  createBadge,
  createButton,
  createCard,
  createColorSwatchPicker,
  createModal,
  createNumberStepper,
  createSegmentedControl,
  createSlider,
  createSwitch,
} from '../../ui';

export function getEffectiveCaptionConfig(
  clipId: number | null,
  exp: ExportSettings,
): { captions: boolean; style: CaptionStyle; isOverride: boolean } {
  const overrides = store.getState().clipCaptionOverrides;
  if (clipId !== null && overrides[clipId]) {
    return {
      captions: overrides[clipId]!.captions,
      style: overrides[clipId]!.caption_style,
      isOverride: true,
    };
  }
  return { captions: exp.captions, style: exp.caption_style, isOverride: false };
}

const CAPTION_PRESETS: Array<{ id: string; label: string; patch: Partial<CaptionStyle> }> = [
  {
    id: 'viral',
    label: 'Viral',
    patch: {
      position: 'bottom',
      size_ratio: 0.055,
      words_per_line: 4,
      uppercase: true,
      primary_color: '#FFFFFF',
      highlight_color: '#FFD400',
      outline_color: '#000000',
      outline: 3,
      highlight_active_word: true,
    },
  },
  {
    id: 'clean',
    label: 'Clean',
    patch: {
      position: 'bottom',
      size_ratio: 0.045,
      words_per_line: 5,
      uppercase: false,
      primary_color: '#FFFFFF',
      highlight_color: '#00ABE4',
      outline_color: '#0F2237',
      outline: 2,
      highlight_active_word: true,
    },
  },
  {
    id: 'bold',
    label: 'Bold',
    patch: {
      position: 'middle',
      size_ratio: 0.065,
      words_per_line: 3,
      uppercase: true,
      primary_color: '#FFFFFF',
      highlight_color: '#FFD400',
      outline_color: '#0F2237',
      outline: 4,
      highlight_active_word: true,
    },
  },
  {
    id: 'subtle',
    label: 'Subtle',
    patch: {
      position: 'bottom',
      size_ratio: 0.04,
      words_per_line: 6,
      uppercase: false,
      primary_color: '#FFFFFF',
      highlight_color: '#FFFFFF',
      outline_color: '#0F2237',
      outline: 1.5,
      highlight_active_word: false,
    },
  },
];

export function renderCaptionsTab(
  container: HTMLElement,
  clip: ScoredClip,
  eventsData: CaptionEventsResult | null,
  onEventsNeeded: () => void,
): void {
  const prevScroll = container.scrollTop;
  const state = store.getState();
  const exp = state.settings?.export;
  if (!exp) return;

  const hasLibass = state.hardware?.has_subtitles_filter ?? true;
  const eff = getEffectiveCaptionConfig(clip.id, exp);
  let scope: 'all' | 'clip' = eff.isOverride ? 'clip' : 'all';

  const applyChange = (nextCap: boolean, nextStyle: CaptionStyle, needsReplan: boolean): void => {
    if (scope === 'clip') {
      const nextOv = {
        ...store.getState().clipCaptionOverrides,
        [clip.id]: { captions: nextCap, caption_style: nextStyle },
      };
      store.update({ clipCaptionOverrides: nextOv });
    } else {
      const cur = store.getState().settings;
      if (cur) {
        const next = structuredClone(cur);
        next.export.captions = nextCap;
        next.export.caption_style = nextStyle;
        const inMemOutDir = next.export.output_dir;
        store.setSettings(next);
        void client.setSettings(next).then((saved) => {
          saved.export.output_dir = inMemOutDir;
          store.setSettings(saved);
        });
      }
    }
    if (needsReplan) {
      onEventsNeeded();
    } else {
      reviewModel.updateState({}, 'overlay');
    }
  };

  // 1. Master + Scope Card
  const cardMaster = createCard({ title: 'Captions' });
  const swBurn = createSwitch({
    label: 'Burn captions',
    checked: hasLibass && eff.captions,
    disabled: !hasLibass,
    onChange: (checked) => applyChange(checked, eff.style, false),
  });
  swBurn.el.id = 'rev-cap-burn-switch';

  const libassNote = !hasLibass
    ? createBadge('Unavailable: FFmpeg lacks libass', 'warn')
    : null;

  const scopeSeg = createSegmentedControl({
    label: 'Apply to',
    options: [
      { value: 'all', label: 'All clips' },
      { value: 'clip', label: 'This clip only' },
    ],
    value: scope,
    onChange: (val) => {
      scope = val as 'all' | 'clip';
      if (scope === 'clip') {
        applyChange(eff.captions, eff.style, false);
      } else {
        const nextOv = { ...store.getState().clipCaptionOverrides };
        delete nextOv[clip.id];
        store.update({ clipCaptionOverrides: nextOv });
        reviewModel.updateState({}, 'overlay');
      }
    },
  });
  scopeSeg.el.id = 'rev-cap-scope';

  const checkExactBtn = createButton({
    label: 'Check exact frame',
    variant: 'secondary',
    size: 'sm',
    disabled: !hasLibass,
    disabledReason: 'FFmpeg lacks libass',
    onClick: () => {
      void (async () => {
        const curExp = store.getState().settings?.export;
        if (!curExp) return;
        const curEff = getEffectiveCaptionConfig(clip.id, curExp);
        const res = await client.captionsExactFrame({
          clip_id: clip.id,
          t0: clip.start,
          t1: clip.end,
          t: reviewModel.getState().playhead,
          aspect: curExp.aspect,
          fit: curExp.fit,
          face_aware: curExp.face_aware,
          output_height: curExp.output_height,
          captions: curEff.captions,
          style: curEff.style,
          word_edits: store.getState().wordEdits,
        });
        if (res.data_url) {
          const pop = document.createElement('div');
          pop.style.display = 'flex';
          pop.style.flexDirection = 'column';
          pop.style.gap = '6px';
          const badge = createBadge('Exact', 'accent');
          const img = document.createElement('img');
          img.src = res.data_url;
          img.alt = 'Exact FFmpeg rendered frame';
          img.style.maxWidth = '280px';
          img.style.borderRadius = '6px';
          pop.append(badge, img);
          const modal = createModal({
            title: 'Exact rendered frame',
            body: pop,
            actions: [createButton({ label: 'Close', variant: 'secondary', onClick: () => modal.close() }).el],
          });
          modal.open();
        }
      })();
    },
  });
  checkExactBtn.el.id = 'rev-cap-exact-btn';

  cardMaster.body.append(swBurn.el);
  if (libassNote) cardMaster.body.append(libassNote);
  cardMaster.body.append(scopeSeg.el, checkExactBtn.el);

  // 2. Style & Presets Card
  const cardStyle = createCard({ title: 'Style & Layout' });
  const matchedPreset =
    CAPTION_PRESETS.find((p) =>
      Object.entries(p.patch).every(([k, v]) => eff.style[k as keyof CaptionStyle] === v),
    )?.id ?? '';
  const presetChips = createSegmentedControl({
    label: 'Presets',
    options: CAPTION_PRESETS.map((p) => ({ value: p.id, label: p.label })),
    value: matchedPreset,
    onChange: (id) => {
      const p = CAPTION_PRESETS.find((x) => x.id === id);
      if (!p) return;
      const nextStyle = { ...eff.style, ...p.patch };
      applyChange(eff.captions, nextStyle, true);
    },
  });

  const segPos = createSegmentedControl({
    label: 'Position',
    options: [
      { value: 'bottom', label: 'Bottom' },
      { value: 'middle', label: 'Middle' },
      { value: 'top', label: 'Top' },
    ],
    value: eff.style.position.toLowerCase(),
    onChange: (val) => applyChange(eff.captions, { ...eff.style, position: val }, false),
  });
  segPos.el.id = 'rev-cap-position';

  const outH = eventsData?.out_h || 1080;
  const pxAtOut = Math.max(12, Math.round(eff.style.size_ratio * outH));
  const sliderSize = createSlider({
    label: `Size (≈ ${pxAtOut} px at output)`,
    min: 3,
    max: 10,
    step: 0.5,
    value: Number((eff.style.size_ratio * 100).toFixed(1)),
    unit: '%',
    onChange: (val) => applyChange(eff.captions, { ...eff.style, size_ratio: val / 100 }, false),
  });

  const stepWords = createNumberStepper({
    label: 'Words per line',
    value: eff.style.words_per_line,
    min: 1,
    max: 10,
    onChange: (val) => applyChange(eff.captions, { ...eff.style, words_per_line: val }, true),
  });

  const swUpper = createSwitch({
    label: 'Uppercase',
    checked: eff.style.uppercase,
    onChange: (checked) => applyChange(eff.captions, { ...eff.style, uppercase: checked }, true),
  });

  const swHighlight = createSwitch({
    label: 'Highlight active word',
    checked: eff.style.highlight_active_word,
    onChange: (checked) => applyChange(eff.captions, { ...eff.style, highlight_active_word: checked }, true),
  });

  const pickText = createColorSwatchPicker({
    label: 'Text colour',
    value: eff.style.primary_color,
    onChange: (hex) => applyChange(eff.captions, { ...eff.style, primary_color: hex }, false),
  });

  const pickHi = createColorSwatchPicker({
    label: 'Highlight colour',
    value: eff.style.highlight_color,
    onChange: (hex) => applyChange(eff.captions, { ...eff.style, highlight_color: hex }, false),
  });

  const pickOut = createColorSwatchPicker({
    label: 'Outline colour',
    value: eff.style.outline_color,
    onChange: (hex) => applyChange(eff.captions, { ...eff.style, outline_color: hex }, false),
  });

  const sliderOutline = createSlider({
    label: 'Outline thickness',
    min: 0,
    max: 6,
    step: 0.5,
    value: eff.style.outline,
    unit: 'px',
    onChange: (val) => applyChange(eff.captions, { ...eff.style, outline: val }, false),
  });

  const sliderMargin = createSlider({
    label: 'Distance from edge',
    min: 2,
    max: 20,
    step: 1,
    value: Math.round(eff.style.margin_v_ratio * 100),
    unit: '%',
    onChange: (val) => applyChange(eff.captions, { ...eff.style, margin_v_ratio: val / 100 }, false),
  });

  cardStyle.body.append(
    presetChips.el,
    segPos.el,
    sliderSize.el,
    stepWords.el,
    swUpper.el,
    swHighlight.el,
    pickText.el,
    pickHi.el,
    pickOut.el,
    sliderOutline.el,
    sliderMargin.el,
  );

  // 3. Caption Text Correction Card
  const cardText = createCard({ title: 'Caption Text', subtitle: 'Click any word to fix spelling without changing timing' });
  const words = reviewModel.wordsForClip(clip);
  const wordsBox = document.createElement('div');
  wordsBox.className = 'rev-trans-box';
  wordsBox.id = 'rev-cap-words-box';

  const curEdits = store.getState().wordEdits;
  for (const w of words) {
    const key = w.start.toFixed(3);
    const displayTxt = curEdits[key] ?? w.text;
    const wb = document.createElement('button');
    wb.type = 'button';
    wb.className = 'rev-word-btn';
    wb.textContent = displayTxt;
    wb.addEventListener('click', () => {
      const inp = document.createElement('input');
      inp.type = 'text';
      inp.className = 'vvc-input';
      inp.style.width = '100px';
      inp.value = store.getState().wordEdits[key] ?? w.text;
      const commit = (): void => {
        const nextVal = inp.value.trim();
        const nextEdits = { ...store.getState().wordEdits };
        if (nextVal && nextVal !== w.text) {
          nextEdits[key] = nextVal;
        } else {
          delete nextEdits[key];
        }
        store.update({ wordEdits: nextEdits });
        onEventsNeeded();
      };
      inp.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') commit();
        else if (ev.key === 'Escape') onEventsNeeded();
      });
      inp.addEventListener('blur', commit);
      wb.replaceWith(inp);
      inp.focus();
      inp.select();
    });
    wordsBox.appendChild(wb);
  }

  const resetTextBtn = createButton({
    label: 'Reset text',
    variant: 'ghost',
    size: 'sm',
    onClick: () => {
      const nextEdits = { ...store.getState().wordEdits };
      for (const w of words) {
        delete nextEdits[w.start.toFixed(3)];
      }
      store.update({ wordEdits: nextEdits });
      onEventsNeeded();
    },
  });
  cardText.body.append(wordsBox, resetTextBtn.el);

  container.replaceChildren(cardMaster.el, cardStyle.el, cardText.el);
  container.scrollTop = prevScroll;
}
