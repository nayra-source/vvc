import { client } from '../api/client';
import type { AnalysisSettings } from '../api/types';
import { selectNeedsRerank } from '../state/selectors';
import { store, type AppStoreState } from '../state/store';
import { plural } from '../utils/format';
import {
  createBadge,
  createButton,
  createCard,
  createChipGroup,
  createField,
  createModal,
  createNumberStepper,
  createSegmentedControl,
  createSelect,
  createSlider,
  createStageStepper,
  createSwitch,
  ToastManager,
  type StageItem,
} from '../ui';

const DURATION_PRESETS = [
  { id: '15-30', label: '15–30s', min: 15, max: 30 },
  { id: '20-30', label: '20–30s', min: 20, max: 30 },
  { id: '30-50', label: '30–50s', min: 30, max: 50 },
  { id: '45-60', label: '45–60s', min: 45, max: 60 },
  { id: '60-90', label: '60–90s', min: 60, max: 90 },
];

const MODEL_HINTS: Record<string, string> = {
  tiny: 'Fastest · Best for quick previews.',
  base: 'Balanced speed and accuracy (Recommended).',
  small: 'High accuracy · Great for varied accents.',
  medium: 'Very high accuracy · Uses more memory.',
  'large-v3': 'Highest accuracy · Slowest processing.',
};

const LANGUAGES = [
  { value: 'en', label: 'English (en)' },
  { value: 'es', label: 'Spanish (es)' },
  { value: 'fr', label: 'French (fr)' },
  { value: 'de', label: 'German (de)' },
  { value: 'hi', label: 'Hindi (hi)' },
  { value: 'pt', label: 'Portuguese (pt)' },
  { value: 'ja', label: 'Japanese (ja)' },
];

const STAGE_ORDER = ['probe', 'audio_extract', 'transcribe', 'audio_features', 'rank'];

function buildStages(activeTaskStage: string | undefined, hasAnalysis: boolean): StageItem[] {
  const labels: Array<[string, string]> = [
    ['probe', '1. Read video'],
    ['audio_extract', '2. Audio'],
    ['transcribe', '3. Speech & faces'],
    ['audio_features', '4. Energy'],
    ['rank', '5. Rank'],
  ];

  const mappedStage = activeTaskStage === 'visual' ? 'transcribe' : activeTaskStage;
  const activeIdx = mappedStage ? STAGE_ORDER.indexOf(mappedStage) : -1;

  return labels.map(([key, label], idx) => {
    if (hasAnalysis && activeIdx === -1) {
      return { key, label, state: 'done' };
    }
    if (activeIdx === -1) {
      return { key, label, state: 'pending' };
    }
    if (idx < activeIdx) {
      return { key, label, state: 'done' };
    }
    if (idx === activeIdx) {
      return { key, label, state: 'active' };
    }
    return { key, label, state: 'pending' };
  });
}

async function saveAnalysisPatch(patch: Partial<AnalysisSettings>): Promise<void> {
  const cur = store.getState().settings;
  if (!cur) {
    return;
  }
  const next = structuredClone(cur);
  next.analysis = { ...next.analysis, ...patch };
  store.setSettings(next);
  const saved = await client.setSettings(next);
  store.setSettings(saved);
}

export function updateAnalyzeProgress(container: HTMLElement, state: AppStoreState): void {
  const cardStages = container.querySelector<HTMLElement>('#an-stages-card');
  if (!cardStages) return;
  const sub = cardStages.querySelector<HTMLElement>('.vvc-card-subtitle');
  const nextText = state.activeTask?.message || (state.analysis ? 'Scan complete' : 'Ready to scan');
  if (sub && sub.textContent !== nextText) {
    sub.textContent = nextText;
  }
  const stepperEl = cardStages.querySelector<HTMLElement>('#an-stage-stepper');
  const nextStage = state.activeTask?.stage ?? '';
  if (stepperEl && stepperEl.dataset.stage !== nextStage) {
    const nextStepper = createStageStepper(buildStages(state.activeTask?.stage, state.analysis !== null));
    nextStepper.el.id = 'an-stage-stepper';
    nextStepper.el.dataset.stage = nextStage;
    stepperEl.replaceWith(nextStepper.el);
  }
}

export function renderAnalyzeScreen(container: HTMLElement, state: AppStoreState, toasts: ToastManager): void {
  const existingLeft = container.querySelector<HTMLElement>('#analyze-left-col')?.scrollTop ?? 0;
  const existingRight = container.querySelector<HTMLElement>('#analyze-right-col')?.scrollTop ?? 0;

  const settings = state.settings?.analysis;
  if (!settings) {
    return;
  }

  const busy = state.activeTask !== null;
  const hasVideo = state.video !== null;

  const layout = document.createElement('div');
  layout.className = 'an-two-col';

  // ================= LEFT COLUMN (own scroller) =================
  const left = document.createElement('div');
  left.className = 'an-col';
  left.id = 'analyze-left-col';
  left.tabIndex = 0;
  left.setAttribute('aria-label', 'Analysis settings');

  // Card 1: Clip Length
  const cardLen = createCard({ title: 'Clip Length', subtitle: 'Target duration range for discovered clips' });
  const stepMin = createNumberStepper({
    label: 'Min Length',
    value: Math.round(settings.min_duration),
    min: 5,
    max: 180,
    step: 5,
    unit: 's',
    onChange: (val) => {
      const nextMax = Math.max(val, Math.round(settings.max_duration));
      stepMax.setValue(nextMax);
      chips.setRange(val, nextMax);
      void saveAnalysisPatch({ min_duration: val, max_duration: nextMax });
    },
  });
  const stepMax = createNumberStepper({
    label: 'Max Length',
    value: Math.round(settings.max_duration),
    min: 10,
    max: 300,
    step: 5,
    unit: 's',
    onChange: (val) => {
      const nextMin = Math.min(val, Math.round(settings.min_duration));
      stepMin.setValue(nextMin);
      chips.setRange(nextMin, val);
      void saveAnalysisPatch({ min_duration: nextMin, max_duration: val });
    },
  });
  const chips = createChipGroup({
    label: 'Clip length presets',
    presets: DURATION_PRESETS,
    min: Math.round(settings.min_duration),
    max: Math.round(settings.max_duration),
    onSelect: (p) => {
      stepMin.setValue(p.min);
      stepMax.setValue(p.max);
      void saveAnalysisPatch({ min_duration: p.min, max_duration: p.max });
    },
  });
  cardLen.body.append(chips.el, stepMin.el, stepMax.el);

  // Card 2: Selection
  const cardSel = createCard({ title: 'Clip Selection', subtitle: 'Control how many clips are kept and minimum viral score' });
  const stepTopN = createNumberStepper({
    label: 'Max Clips (Top-N)',
    value: settings.top_n,
    min: 1,
    max: 100,
    step: 1,
    onChange: (val) => void saveAnalysisPatch({ top_n: val }),
  });
  stepTopN.el.id = 'an-topn-stepper';

  const passingCount = state.clips.filter((c) => c.final_score >= settings.min_score).length;
  const scoreExplain = document.createElement('div');
  scoreExplain.className = 'vvc-field-helper';
  scoreExplain.textContent = state.clips.length > 0
    ? `Clips below this threshold are filtered out (≈ ${plural(passingCount, 'clip')} currently pass).`
    : 'Clips scoring below this threshold (0–100) are filtered out.';

  const sliderScore = createSlider({
    label: 'Minimum Score',
    min: 0,
    max: 100,
    value: settings.min_score,
    unit: ' / 100',
    onChange: (val) => void saveAnalysisPatch({ min_score: Math.round(val) }),
  });
  cardSel.body.append(stepTopN.el, sliderScore.el, scoreExplain);

  // Card 3: Caption Accuracy
  const cardTrans = createCard({ title: 'Caption Accuracy', subtitle: 'Offline speech recognition' });
  const segModel = createSegmentedControl({
    label: 'Accuracy',
    options: ['tiny', 'base', 'small', 'medium', 'large-v3'],
    value: settings.whisper_model,
    disabled: busy,
    onChange: (val) => void saveAnalysisPatch({ whisper_model: val }),
  });
  const modelHint = document.createElement('div');
  modelHint.className = 'vvc-field-helper';
  modelHint.textContent = MODEL_HINTS[settings.whisper_model] ?? '';

  const selDevice = createSelect({
    label: 'Processing device',
    value: settings.device,
    options: [
      { value: 'auto', label: 'Auto (Recommended)' },
      { value: 'cpu', label: 'CPU' },
      { value: 'cuda', label: 'GPU' },
    ],
    onChange: (val) => void saveAnalysisPatch({ device: val }),
  });

  const selLang = createSelect({
    label: 'Spoken language',
    includeAuto: true,
    value: settings.language ?? 'auto',
    options: LANGUAGES,
    onChange: (val) => void saveAnalysisPatch({ language: val === 'auto' ? null : val }),
  });
  selLang.el.id = 'an-language-select';
  cardTrans.body.append(segModel.el, modelHint, selDevice.el, selLang.el);

  // Card 4: Smart Clip Detection
  const cardOllama = createCard({ title: 'Smart Clip Detection (Optional)', subtitle: 'Enhance hook scoring with a local AI assistant' });
  const swOllama = createSwitch({
    label: 'Use Local AI Assistant',
    checked: settings.use_llm,
    onChange: (checked) => void saveAnalysisPatch({ use_llm: checked }),
  });
  const ollamaEnabled = settings.use_llm;
  const fldModel = createField({
    label: 'Assistant Model',
    value: settings.ollama_model,
    placeholder: 'qwen2.5:3b',
  });
  fldModel.input.disabled = !ollamaEnabled;
  fldModel.input.addEventListener('change', () => void saveAnalysisPatch({ ollama_model: fldModel.input.value.trim() }));
  const fldUrl = createField({
    label: 'Server URL',
    value: settings.ollama_url,
    placeholder: 'http://localhost:11434',
  });
  fldUrl.input.disabled = !ollamaEnabled;
  fldUrl.input.addEventListener('change', () => void saveAnalysisPatch({ ollama_url: fldUrl.input.value.trim() }));

  const olRow = document.createElement('div');
  olRow.className = 'ks-row';
  const olBadge = createBadge(
    state.ollamaStatus === 'ok' ? 'Connected' : state.ollamaStatus === 'offline' ? 'Offline' : 'Not tested',
    state.ollamaStatus === 'ok' ? 'ok' : state.ollamaStatus === 'offline' ? 'danger' : 'neutral',
  );
  const testOlBtn = createButton({
    label: 'Test Connection',
    variant: 'secondary',
    size: 'sm',
    disabled: !ollamaEnabled,
    disabledReason: 'Turn on to configure',
    onClick: () => {
      void (async () => {
        const res = await client.ollamaTest(fldUrl.input.value.trim(), fldModel.input.value.trim());
        store.update({ ollamaStatus: res.available ? 'ok' : 'offline' });
        toasts.show(res.available ? 'Connected to local AI assistant' : 'Local AI assistant not reachable', res.available ? 'ok' : 'warn');
      })();
    },
  });
  olRow.append(testOlBtn.el, olBadge);
  if (!ollamaEnabled) {
    fldModel.el.style.opacity = '0.55';
    fldUrl.el.style.opacity = '0.55';
    const olHint = document.createElement('div');
    olHint.className = 'vvc-field-helper';
    olHint.textContent = 'Turn on to configure';
    cardOllama.body.append(swOllama.el, olHint, fldModel.el, fldUrl.el, olRow);
  } else {
    cardOllama.body.append(swOllama.el, fldModel.el, fldUrl.el, olRow);
  }

  // Card 5: Saved Scan Data
  const cardCache = createCard({ title: 'Saved Scan Data', subtitle: 'Saved scan data for instant re-ranking' });
  const cacheRow = document.createElement('div');
  cacheRow.className = 'ks-row';
  const cacheSize = document.createElement('span');
  cacheSize.className = 'mono vvc-field-helper';
  cacheSize.textContent =
    state.cacheBytes < 1024 * 1024
      ? `${(state.cacheBytes / 1024).toFixed(1)} KB`
      : `${(state.cacheBytes / (1024 * 1024)).toFixed(1)} MB`;
  const clearCacheBtn = createButton({
    label: 'Clear Saved Data',
    variant: 'ghost',
    size: 'sm',
    iconName: 'trash',
    onClick: () => {
      const m = createModal({
        title: 'Clear Saved Data',
        body: 'Delete cached scan data? Future runs will re-scan the video.',
        actions: [
          createButton({ label: 'Cancel', variant: 'secondary', onClick: () => m.close() }).el,
          createButton({
            label: 'Clear',
            variant: 'danger',
            onClick: () => {
              m.close();
              void (async () => {
                const res = await client.cacheClear();
                store.update({ cacheBytes: res.size_bytes });
                toasts.show(`Cleared ${plural(res.removed, 'cached scan')}`, 'info');
              })();
            },
          }).el,
        ],
      });
      m.open();
    },
  });
  cacheRow.append(cacheSize, clearCacheBtn.el);
  cardCache.body.appendChild(cacheRow);

  left.append(cardLen.el, cardSel.el, cardTrans.el, cardOllama.el, cardCache.el);

  // ================= RIGHT COLUMN (own scroller) =================
  const right = document.createElement('div');
  right.className = 'an-col';
  right.id = 'analyze-right-col';
  right.tabIndex = 0;
  right.setAttribute('aria-label', 'Analysis execution and results');

  // Action Card
  const cardRun = createCard({ title: 'Discover Viral Clips' });
  const runRow = document.createElement('div');
  runRow.className = 'ks-row';

  const findBtn = createButton({
    label: busy ? 'Analyzing…' : 'Find Clips',
    variant: 'primary',
    size: 'lg',
    iconName: 'analyze',
    loading: busy,
    disabled: !hasVideo || busy,
    disabledReason: !hasVideo ? 'Open a video first' : 'Analysis in progress',
    onClick: () => {
      if (!state.video) {
        return;
      }
      store.update({
        activeTask: { kind: 'analyze', stage: 'probe', fraction: 0, message: 'Starting…', eta_s: null },
        statusMessage: 'Finding clips…',
      });
      void client.analysisStart(state.video.path).catch((err) => {
        store.update({ activeTask: null, statusMessage: 'Analysis failed' });
        toasts.show(err instanceof Error ? err.message : String(err), 'danger');
      });
    },
  });
  findBtn.el.id = 'an-find-btn';
  runRow.appendChild(findBtn.el);

  cardRun.body.appendChild(runRow);

  if (selectNeedsRerank(state) && !busy) {
    const rerankRow = document.createElement('div');
    rerankRow.className = 'ks-row';
    rerankRow.id = 'an-rerank-bar';
    const warnBadge = createBadge('Settings changed — Re-rank', 'warn');
    const rerankBtn = createButton({
      label: 'Update Clip Ranking',
      variant: 'secondary',
      size: 'sm',
      iconName: 'refresh',
      onClick: () => {
        store.update({
          activeTask: { kind: 'rank', stage: 'rank', fraction: 0.9, message: 'Re-ranking clips…', eta_s: null },
          statusMessage: 'Re-ranking clips…',
        });
        void client.analysisRank().catch((err) => {
          store.update({ activeTask: null });
          toasts.show(err instanceof Error ? err.message : String(err), 'danger');
        });
      },
    });
    rerankBtn.el.id = 'an-rerank-btn';
    rerankRow.append(warnBadge, rerankBtn.el);
    cardRun.body.appendChild(rerankRow);
  }

  // Stage Detail Card (no duplicate progressbar!)
  const cardStages = createCard({ title: 'Pipeline Stages', subtitle: state.activeTask?.message || (state.analysis ? 'Scan complete' : 'Ready to scan') });
  cardStages.el.id = 'an-stages-card';
  const stepper = createStageStepper(buildStages(state.activeTask?.stage, state.analysis !== null));
  stepper.el.id = 'an-stage-stepper';
  stepper.el.dataset.stage = state.activeTask?.stage ?? '';
  cardStages.body.appendChild(stepper.el);

  // Counters Card
  const cardCounts = createCard({ title: 'Detected Highlights' });
  const countsGrid = document.createElement('div');
  countsGrid.className = 'an-counts-grid';
  const counts = state.analysis?.counts;
  const metrics: Array<[string, string]> = [
    ['Words', counts ? String(counts.words) : '—'],
    ['Audio Peaks', counts ? String(counts.spikes) : '—'],
    ['Faces', counts ? String(counts.faces) : '—'],
    ['Scene Cuts', counts ? String(counts.cuts) : '—'],
  ];
  metrics.forEach(([lbl, val]) => {
    const box = document.createElement('div');
    box.className = 'hw-kv';
    const k = document.createElement('div');
    k.className = 'hw-kv-label';
    k.textContent = lbl;
    const v = document.createElement('div');
    v.className = 'hw-kv-value mono';
    v.textContent = val;
    box.append(k, v);
    countsGrid.appendChild(box);
  });
  cardCounts.body.appendChild(countsGrid);

  right.append(cardRun.el, cardStages.el, cardCounts.el);

  if (state.analysis && !busy) {
    const topScore = state.clips.reduce((acc, c) => Math.max(acc, c.final_score), 0);
    const cardSummary = createCard({ title: 'Clips Ready', subtitle: `Found ${plural(state.clips.length, 'candidate')} · Top score: ${topScore} / 100` });
    const openReview = createButton({
      label: 'Open Review →',
      variant: 'primary',
      onClick: () => store.setWorkspace('review'),
    });
    openReview.el.id = 'an-open-review';
    cardSummary.body.appendChild(openReview.el);
    right.appendChild(cardSummary.el);
  }

  layout.append(left, right);
  container.replaceChildren(layout);
  left.scrollTop = existingLeft;
  right.scrollTop = existingRight;
}
