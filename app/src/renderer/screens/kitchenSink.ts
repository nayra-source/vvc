import {
  createBadge,
  createButton,
  createCard,
  createChipGroup,
  createColorSwatchPicker,
  createEmptyState,
  createField,
  createKbd,
  createLogDrawer,
  createMenu,
  createMiddleEllipsis,
  createModal,
  createNumberStepper,
  createProgressBar,
  createProgressRing,
  createScoreRing,
  createSection,
  createSegmentedControl,
  createSelect,
  createSkeleton,
  createSlider,
  createStageStepper,
  createSwitch,
  createTabs,
  createVirtualList,
  ToastManager,
} from '../ui';

const PRESETS = [
  { id: '15-30', label: '15–30s', min: 15, max: 30 },
  { id: '20-30', label: '20–30s', min: 20, max: 30 },
  { id: '30-50', label: '30–50s', min: 30, max: 50 },
  { id: '45-60', label: '45–60s', min: 45, max: 60 },
  { id: '60-90', label: '60–90s', min: 60, max: 90 },
];

export function renderKitchenSink(container: HTMLElement): void {
  const toasts = new ToastManager();
  container.replaceChildren();

  const grid = document.createElement('div');
  grid.className = 'ks-grid';

  // 1. Buttons & Badges
  const cardButtons = createCard({ title: 'Buttons & Badges', subtitle: 'All variants + disabled reason' });
  const btnRow = document.createElement('div');
  btnRow.className = 'ks-row';
  const b1 = createButton({ label: 'Find Clips', variant: 'primary', iconName: 'analyze', onClick: () => toasts.show('Primary clicked', 'ok') });
  const b2 = createButton({ label: 'Secondary', variant: 'secondary', iconName: 'folder' });
  const b3 = createButton({ label: 'Ghost', variant: 'ghost' });
  const b4 = createButton({ label: 'Danger', variant: 'danger', iconName: 'trash' });
  const b5 = createButton({ label: 'Loading', variant: 'primary', loading: true });
  const b6 = createButton({ label: 'Find Clips (Disabled)', variant: 'primary', disabled: true, disabledReason: 'Open a video first' });
  const b7 = createButton({ variant: 'icon', iconName: 'gear', ariaLabel: 'Settings', tooltip: 'Settings' });
  btnRow.append(b1.el, b2.el, b3.el, b4.el, b5.el, b6.el, b7.el);

  const badgeRow = document.createElement('div');
  badgeRow.className = 'ks-row';
  badgeRow.append(
    createBadge('Neutral', 'neutral'),
    createBadge('Accent', 'accent'),
    createBadge('Approved', 'ok'),
    createBadge('Warning', 'warn'),
    createBadge('Failed', 'danger'),
    createKbd('⌘K'),
  );
  cardButtons.body.append(btnRow, badgeRow);

  // 2. Segmented & Preset Chips
  const cardControls = createCard({ title: 'Segmented & Presets', subtitle: 'Wrapping controls, never clipped' });
  const segWhisper = createSegmentedControl({
    label: 'Recognition Quality',
    options: ['tiny', 'base', 'small', 'medium', 'large-v3'],
    value: 'medium',
  });
  const segLang = createSegmentedControl({
    label: 'Language',
    options: ['auto', 'en', 'es', 'fr', 'de', 'hi'],
    value: 'auto',
  });

  const stepMin = createNumberStepper({ label: 'Min Length', value: 30, min: 5, max: 180, step: 5, unit: 's' });
  const stepMax = createNumberStepper({ label: 'Max Length', value: 50, min: 10, max: 300, step: 5, unit: 's' });
  const chips = createChipGroup({
    label: 'Clip Length Presets',
    presets: PRESETS,
    min: 30,
    max: 50,
    onSelect: (p) => {
      stepMin.setValue(p.min);
      stepMax.setValue(p.max);
    },
  });
  const slider = createSlider({ label: 'Minimum Score', min: 0, max: 100, value: 45, unit: ' / 100' });
  cardControls.body.append(segWhisper.el, segLang.el, chips.el, stepMin.el, stepMax.el, slider.el);

  // 3. Forms, Select, Switch, Swatch, Menu, Modal
  const cardForms = createCard({ title: 'Inputs & Overlays', subtitle: 'Searchable select, switch, modal' });
  const field = createField({ label: 'Ollama Model', value: 'qwen2.5:3b', helper: 'Local LLM hook scoring' });
  const select = createSelect({
    label: 'Language Select',
    includeAuto: true,
    value: 'auto',
    options: [
      { value: 'en', label: 'English' },
      { value: 'es', label: 'Spanish' },
      { value: 'fr', label: 'French' },
    ],
  });
  const sw = createSwitch({
    label: 'Smart Face Tracking',
    helper: 'Centers speaker in vertical crops',
    checked: true,
  });
  const swDis = createSwitch({
    label: 'Disabled Switch',
    checked: false,
    disabled: true,
    disabledReason: 'Requires Crop to fill',
  });
  const swatch = createColorSwatchPicker({ label: 'Caption Highlight', value: '#FFD400' });

  const modalBtn = createButton({
    label: 'Open Modal',
    variant: 'secondary',
    onClick: () => {
      const m = createModal({
        title: 'Confirm Action',
        body: 'Focus is trapped inside this modal. Press Escape to close.',
        actions: [createButton({ label: 'Close', variant: 'primary', onClick: () => m.close() }).el],
      });
      m.open();
    },
  });
  const menuAnchor = createButton({ label: 'Menu', variant: 'secondary' });
  const menu = createMenu({
    anchor: menuAnchor.el,
    label: 'Demo Menu',
    items: [
      { id: '1', label: 'Action One', onSelect: () => toasts.show('Action One', 'info') },
      { id: '2', label: 'Action Two', onSelect: () => toasts.show('Action Two', 'ok') },
    ],
  });
  const menuWrap = document.createElement('div');
  menuWrap.style.position = 'relative';
  menuWrap.append(menuAnchor.el, menu.el);

  const longFilename = 'score_92_ultra_long_podcast_episode_recording_final_cut_master_render_session_clip_01.mov';
  const ell = createMiddleEllipsis(longFilename, 38);
  const ovRow = document.createElement('div');
  ovRow.className = 'ks-row';
  ovRow.append(modalBtn.el, menuWrap);
  cardForms.body.append(field.el, select.el, sw.el, swDis.el, swatch.el, ell, ovRow);

  // 4. Progress, ScoreRing, Section, Tabs, Empty, Skeleton
  const cardData = createCard({ title: 'Feedback & Progress', subtitle: 'Single progress, score ring, tabs' });
  const prog = createProgressBar(0.64, 'Export progress');
  const ring = createProgressRing(0.64);
  const score = createScoreRing(84);
  const stepper = createStageStepper([
    { key: 'probe', label: '1. Read', state: 'done' },
    { key: 'transcribe', label: '2. Speech', state: 'active' },
    { key: 'rank', label: '3. Rank', state: 'pending' },
  ]);
  const tabs = createTabs(
    [
      { id: 'a', label: 'Overview' },
      { id: 'b', label: 'Details' },
    ],
    'a',
    () => undefined,
  );
  const sec = createSection({ title: 'Collapsible Section', expanded: true });
  sec.body.append(createSkeleton('80%', '14px'), createEmptyState({ iconName: 'file-video', title: 'No Clips', description: 'Run analysis to discover clips.' }));
  const progRow = document.createElement('div');
  progRow.className = 'ks-row';
  progRow.append(ring.el, score.el);
  cardData.body.append(prog.el, progRow, stepper.el, tabs.el, sec.el);

  // 5. Four Synthetic Scrollable Panes + Store Re-render Preservation
  const cardScroll = createCard({ title: 'Scrollable Panes (D1 Proof)', subtitle: 'Mouse wheel, keyboard, scrollbar, re-render safe' });

  const makePane = (id: string, label: string): HTMLElement => {
    const pane = document.createElement('div');
    pane.className = 'ks-pane';
    pane.id = id;
    pane.tabIndex = 0;
    pane.setAttribute('aria-label', label);

    const renderRows = (tick: number): void => {
      const prev = pane.scrollTop;
      const frag = document.createDocumentFragment();
      for (let i = 1; i <= 40; i += 1) {
        const row = document.createElement('div');
        row.className = 'ks-pane-item';
        const left = document.createElement('span');
        left.textContent = `${label} Item #${i} (v${tick})`;
        const right = document.createElement('span');
        right.className = 'mono';
        right.textContent = `${i * 2}s`;
        row.append(left, right);
        frag.appendChild(row);
      }
      pane.replaceChildren(frag);
      pane.scrollTop = prev;
    };
    renderRows(1);
    (pane as unknown as { __rerender?: (t: number) => void }).__rerender = renderRows;
    return pane;
  };

  const paneSettings = makePane('ks-pane-settings', 'Settings Column');
  const paneList = makePane('ks-pane-list', 'Clip List');
  const paneQueue = makePane('ks-pane-queue', 'Export Queue');

  let tick = 1;
  const rerenderBtn = createButton({
    label: 'Simulate Store Re-render',
    variant: 'secondary',
    size: 'sm',
    onClick: () => {
      tick += 1;
      [paneSettings, paneList, paneQueue].forEach((p) => {
        (p as unknown as { __rerender?: (t: number) => void }).__rerender?.(tick);
      });
    },
  });
  rerenderBtn.el.id = 'ks-rerender-btn';

  const vList = createVirtualList({
    items: Array.from({ length: 1000 }, (_, i) => ({ id: i + 1, label: `Virtual Row #${i + 1}` })),
    estimateRowHeight: 28,
    ariaLabel: 'Virtual 1000 Row List',
    renderRow: (item) => {
      const div = document.createElement('div');
      div.className = 'ks-pane-item';
      div.style.height = '28px';
      div.textContent = item.label;
      return div;
    },
  });

  const logDrawer = createLogDrawer(() => undefined);
  logDrawer.setOpen(true);
  logDrawer.el.id = 'ks-pane-log';
  logDrawer.setLogs(Array.from({ length: 80 }, (_, i) => ({ level: i % 10 === 0 ? 'warning' : 'info', text: `[12:00:${String(i % 60).padStart(2, '0')}] Log line #${i + 1}` })));

  cardScroll.body.append(rerenderBtn.el, paneSettings, paneList, paneQueue, vList.el, logDrawer.el);

  grid.append(cardButtons.el, cardControls.el, cardForms.el, cardData.el, cardScroll.el);
  container.appendChild(grid);
}
