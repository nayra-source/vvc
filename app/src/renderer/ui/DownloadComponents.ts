import { toMediaUrl } from '../api/client';
import type {
  DownloadEngineStatus,
  DownloadFormatMode,
  DownloadHistoryEntry,
  DownloadPlanSummary,
  DownloadResult,
  StreamInfoSummary,
} from '../api/types';
import { icon, type IconName } from '../icons/sprite';
import { createBadge } from './Badge';
import { createButton } from './Button';
import { createCard } from './Card';
import { createField } from './Field';
import { openContextMenu } from './Menu';
import { createMiddleEllipsis } from './MiddleEllipsis';
import { createModal } from './Modal';
import { createSkeleton } from './Skeleton';
import { createVirtualList } from './VirtualList';

function fmtDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${String(rem).padStart(2, '0')}` : `${m}:${String(rem).padStart(2, '0')}`;
}

export function fmtBytesUi(bytes: number): string {
  if (!bytes || bytes <= 0) return 'Unknown size';
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function createLinkInput(opts: {
  value: string;
  loading?: boolean;
  error?: string | null;
  onChange: (val: string) => void;
  onPasteClick: () => void;
  onFetch: () => void;
  onClear: () => void;
}): { el: HTMLElement; input: HTMLInputElement } {
  const wrap = document.createElement('div');
  wrap.className = 'stack-sm';

  const row = document.createElement('div');
  row.className = 'src-path-row';

  const field = createField({
    label: 'Video link',
    value: opts.value,
    placeholder: 'Paste a public http:// or https:// video link…',
    ...(opts.error ? { error: opts.error } : {}),
  });
  field.input.id = 'dl-url-input';
  field.input.type = 'url';
  field.input.autocomplete = 'off';
  field.input.spellcheck = false;

  field.input.addEventListener('input', () => opts.onChange(field.input.value));
  field.input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      opts.onFetch();
    }
  });

  const pasteBtn = createButton({
    label: 'Paste',
    variant: 'secondary',
    iconName: 'clipboard-paste',
    disabled: Boolean(opts.loading),
    onClick: opts.onPasteClick,
  });
  pasteBtn.el.id = 'dl-paste-btn';

  const fetchBtn = createButton({
    label: opts.loading ? 'Fetching…' : 'Fetch info',
    variant: 'primary',
    iconName: 'link',
    loading: Boolean(opts.loading),
    onClick: opts.onFetch,
  });
  fetchBtn.el.id = 'dl-fetch-btn';

  const clearBtn = createButton({
    label: 'Clear',
    variant: 'ghost',
    iconName: 'x',
    disabled: !opts.value.trim() || Boolean(opts.loading),
    onClick: opts.onClear,
  });
  clearBtn.el.id = 'dl-clear-btn';

  row.append(field.el, pasteBtn.el, fetchBtn.el, clearBtn.el);
  wrap.append(row);
  return { el: wrap, input: field.input };
}

function buildSummaryBadges(badges: HTMLElement, s: StreamInfoSummary, plan?: DownloadPlanSummary | null): void {
  badges.replaceChildren();
  const displayHeight = s.prediction && s.prediction.height > 0 ? s.prediction.height : s.max_height;
  const displayFps = s.prediction && s.prediction.fps > 0 ? s.prediction.fps : s.fps;
  if (displayHeight > 0) {
    badges.appendChild(createBadge(`${displayHeight}p${displayFps > 30 ? Math.round(displayFps) : ''}`, 'accent'));
  }
  if (s.vfamily && s.vfamily !== 'unknown') {
    badges.appendChild(createBadge(s.vfamily.toUpperCase(), 'neutral'));
  }
  if (s.hdr) {
    badges.appendChild(createBadge('HDR', 'warn'));
  }
  badges.appendChild(createBadge(s.has_audio ? (s.afamily ? s.afamily.toUpperCase() : 'Audio') : 'No audio', 'neutral'));
  if (plan && plan.est_bytes > 0) {
    badges.appendChild(createBadge(`~${fmtBytesUi(plan.est_bytes)}`, 'neutral'));
  } else if (s.size > 0) {
    badges.appendChild(createBadge(`${s.size_exact ? '' : '~'}${fmtBytesUi(s.size)}`, 'neutral'));
  }
}

function syncThumbBox(thumbBox: HTMLElement, thumbPath: string | null, title: string): void {
  if (!thumbPath) {
    if (!thumbBox.querySelector('.vvc-icon')) {
      thumbBox.replaceChildren(icon('film-play', 28));
    }
    return;
  }
  const url = toMediaUrl(thumbPath);
  const existingImg = thumbBox.querySelector<HTMLImageElement>('img');
  if (existingImg) {
    if (existingImg.dataset.mediaPath !== thumbPath) {
      existingImg.dataset.mediaPath = thumbPath;
      existingImg.src = url;
    }
    return;
  }
  const img = document.createElement('img');
  img.src = url;
  img.alt = title;
  img.dataset.mediaPath = thumbPath;
  img.addEventListener('error', () => {
    thumbBox.replaceChildren(icon('film-play', 28));
  });
  thumbBox.replaceChildren(img);
}

export function syncMediaSummaryCard(
  cardEl: HTMLElement,
  summary: StreamInfoSummary,
  plan?: DownloadPlanSummary | null,
): void {
  const thumbBox = cardEl.querySelector<HTMLElement>('.src-thumb-box');
  if (thumbBox) {
    syncThumbBox(thumbBox, summary.thumbnail_path, summary.title);
  }
  const badges = cardEl.querySelector<HTMLElement>('#dl-summary-badges');
  if (badges) {
    buildSummaryBadges(badges, summary, plan);
  }
}

export function createMediaSummaryCard(opts: {
  loading: boolean;
  summary: StreamInfoSummary | null;
  plan?: DownloadPlanSummary | null;
}): HTMLElement {
  const card = createCard({ title: 'Video preview', subtitle: opts.summary ? `${opts.summary.site} stream metadata` : 'Inspecting link…' });
  card.el.id = 'dl-summary-card';

  if (opts.loading) {
    const grid = document.createElement('div');
    grid.className = 'src-media-grid';
    grid.append(createSkeleton('200px', '112px'));
    const col = document.createElement('div');
    col.className = 'stack-sm';
    col.style.flex = '1';
    col.append(createSkeleton('80%', '20px'), createSkeleton('50%', '14px'), createSkeleton('65%', '22px'));
    grid.append(col);
    card.body.append(grid);
    return card.el;
  }

  const s = opts.summary;
  if (!s) return card.el;

  const grid = document.createElement('div');
  grid.className = 'src-media-grid';

  const thumbBox = document.createElement('div');
  thumbBox.className = 'src-thumb-box';
  syncThumbBox(thumbBox, s.thumbnail_path, s.title);

  const col = document.createElement('div');
  col.className = 'src-meta-col';

  const titleEl = document.createElement('div');
  titleEl.className = 'dl-video-title';
  titleEl.textContent = s.title;
  titleEl.title = s.title;
  titleEl.id = 'dl-summary-title';

  const subEl = document.createElement('div');
  subEl.className = 'vvc-field-helper';
  const parts = [s.channel || s.site, s.duration > 0 ? fmtDuration(s.duration) : 'Unknown length'];
  subEl.textContent = parts.filter(Boolean).join(' · ');

  const badges = document.createElement('div');
  badges.className = 'ks-row';
  badges.id = 'dl-summary-badges';
  buildSummaryBadges(badges, s, opts.plan);

  col.append(titleEl, subEl, badges);
  grid.append(thumbBox, col);
  card.body.append(grid);
  return card.el;
}

const QUALITY_TIERS: Array<{ cap: number | null; label: string }> = [
  { cap: null, label: 'Best' },
  { cap: 2160, label: '4K' },
  { cap: 1440, label: '1440p' },
  { cap: 1080, label: '1080p' },
  { cap: 720, label: '720p' },
  { cap: 480, label: '480p' },
];

const TIER_FLOOR: Record<number, number> = { 2160: 1440, 1440: 1080, 1080: 720, 720: 480, 480: 360 };

export function createQualityChips(opts: {
  summary: StreamInfoSummary;
  selectedCap: number | null;
  disabled?: boolean;
  onSelect: (cap: number | null) => void;
}): HTMLElement {
  const wrap = document.createElement('div');
  wrap.className = 'stack-sm';

  const lbl = document.createElement('div');
  lbl.className = 'vvc-field-label';
  lbl.textContent = 'Quality';

  const row = document.createElement('div');
  row.className = 'vvc-chip-group';
  row.setAttribute('role', 'radiogroup');
  row.setAttribute('aria-label', 'Video quality');

  const heights = opts.summary.available.map(([h]) => h);

  QUALITY_TIERS.forEach((tier) => {
    const offered =
      tier.cap === null ||
      heights.length === 0 ||
      heights.some((h) => h > (TIER_FLOOR[tier.cap!] ?? 0) && h <= tier.cap!);
    const btn = document.createElement('button');
    btn.type = 'button';
    const active = opts.selectedCap === tier.cap;
    btn.className = `vvc-chip${active ? ' is-selected' : ''}`;
    btn.textContent = tier.label;
    btn.dataset.cap = tier.cap === null ? 'best' : String(tier.cap);
    btn.setAttribute('role', 'radio');
    btn.setAttribute('aria-checked', String(active));
    if (!offered || opts.disabled) {
      btn.disabled = true;
      btn.title = !offered ? `${tier.label} is not offered for this video` : 'Task in progress';
    } else {
      btn.addEventListener('click', () => opts.onSelect(tier.cap));
    }
    row.appendChild(btn);
  });

  const pred = opts.summary.prediction;
  const predLine = document.createElement('div');
  predLine.className = 'dl-prediction-line mono';
  predLine.id = 'dl-quality-prediction';
  predLine.appendChild(icon('resolution-hd', 14));
  const predText = document.createElement('span');
  if (pred) {
    const fpsTxt = pred.fps > 30 ? String(Math.round(pred.fps)) : '';
    const vfam = opts.summary.vfamily && opts.summary.vfamily !== 'unknown' ? ` · ${opts.summary.vfamily.toUpperCase()}` : '';
    predText.textContent = `Will download ${pred.height}p${fpsTxt}${vfam}`;
  } else if (opts.summary.height > 0) {
    predText.textContent = `Will download ${opts.summary.height}p`;
  } else {
    predText.textContent = 'Will download best available stream';
  }
  predLine.appendChild(predText);

  wrap.append(lbl, row, predLine);
  return wrap;
}

export function syncQualityChips(
  root: HTMLElement,
  summary: StreamInfoSummary,
  selectedCap: number | null,
  disabled?: boolean,
): void {
  const heights = summary.available.map(([h]) => h);
  root.querySelectorAll<HTMLButtonElement>('.vvc-chip[data-cap]').forEach((btn) => {
    const capVal = btn.dataset.cap === 'best' ? null : Number(btn.dataset.cap);
    const active = selectedCap === capVal;
    const offered =
      capVal === null ||
      heights.length === 0 ||
      heights.some((h) => h > (TIER_FLOOR[capVal] ?? 0) && h <= capVal);
    btn.classList.toggle('is-selected', active);
    btn.setAttribute('aria-checked', String(active));
    btn.disabled = !offered || Boolean(disabled);
  });

  const predText = root.querySelector<HTMLElement>('#dl-quality-prediction span');
  if (predText) {
    const pred = summary.prediction;
    if (pred) {
      const fpsTxt = pred.fps > 30 ? String(Math.round(pred.fps)) : '';
      const vfam = summary.vfamily && summary.vfamily !== 'unknown' ? ` · ${summary.vfamily.toUpperCase()}` : '';
      predText.textContent = `Will download ${pred.height}p${fpsTxt}${vfam}`;
    } else if (summary.height > 0) {
      predText.textContent = `Will download ${summary.height}p`;
    } else {
      predText.textContent = 'Will download best available stream';
    }
  }
}

const FORMAT_OPTIONS: Array<{ mode: DownloadFormatMode; icon: IconName; title: string; tag: string; hint: string }> = [
  {
    mode: 'auto',
    icon: 'format-compat-mov',
    title: 'Compatible MOV',
    tag: '.MOV',
    hint: 'Plays smoothly in QuickTime, macOS, and social apps.',
  },
  {
    mode: 'prores',
    icon: 'format-prores',
    title: 'Editing MOV',
    tag: 'ProRes',
    hint: 'Smooth timeline scrubbing for video editors (large files).',
  },
  {
    mode: 'copy',
    icon: 'format-stream-copy',
    title: 'Original Quality',
    tag: 'Direct',
    hint: 'Saves the original video without re-encoding.',
  },
  {
    mode: 'original_mkv',
    icon: 'format-original-mkv',
    title: 'Original MKV (Fastest)',
    tag: '.MKV',
    hint: 'Fastest download with no conversion; ideal for clipping.',
  },
];

export function createFormatCards(opts: {
  selected: DownloadFormatMode;
  disabled?: boolean;
  onSelect: (mode: DownloadFormatMode) => void;
}): HTMLElement {
  const wrap = document.createElement('div');
  wrap.className = 'stack-sm';

  const lbl = document.createElement('div');
  lbl.className = 'vvc-field-label';
  lbl.textContent = 'Format';

  const grid = document.createElement('div');
  grid.className = 'dl-format-grid';
  grid.setAttribute('role', 'radiogroup');
  grid.setAttribute('aria-label', 'Output format');

  FORMAT_OPTIONS.forEach((opt) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    const active = opts.selected === opt.mode;
    btn.className = `dl-format-card${active ? ' is-selected' : ''}`;
    btn.dataset.mode = opt.mode;
    btn.setAttribute('role', 'radio');
    btn.setAttribute('aria-checked', String(active));
    btn.disabled = Boolean(opts.disabled);

    const iconWrap = document.createElement('div');
    iconWrap.className = 'dl-format-icon';
    iconWrap.appendChild(icon(opt.icon, 20));

    const content = document.createElement('div');
    content.className = 'dl-format-content';

    const top = document.createElement('div');
    top.className = 'dl-format-top';

    const head = document.createElement('div');
    head.className = 'dl-format-head';
    const t = document.createElement('span');
    t.className = 'dl-format-title';
    t.textContent = opt.title;
    const tag = document.createElement('span');
    tag.className = 'dl-format-tag mono';
    tag.textContent = opt.tag;
    head.append(t, tag);

    const check = document.createElement('span');
    check.className = 'dl-format-check';
    check.setAttribute('aria-hidden', 'true');
    if (active) {
      check.appendChild(icon('check', 12));
    }

    top.append(head, check);

    const hint = document.createElement('div');
    hint.className = 'dl-format-hint';
    hint.textContent = opt.hint;

    content.append(top, hint);
    btn.append(iconWrap, content);
    btn.addEventListener('click', () => opts.onSelect(opt.mode));
    grid.appendChild(btn);
  });

  wrap.append(lbl, grid);
  return wrap;
}

export function syncFormatCards(root: HTMLElement, selected: DownloadFormatMode, disabled?: boolean): void {
  root.querySelectorAll<HTMLButtonElement>('.dl-format-card[data-mode]').forEach((btn) => {
    const active = btn.dataset.mode === selected;
    btn.classList.toggle('is-selected', active);
    btn.setAttribute('aria-checked', String(active));
    btn.disabled = Boolean(disabled);
    const check = btn.querySelector<HTMLElement>('.dl-format-check');
    if (check) {
      if (active && !check.hasChildNodes()) {
        check.appendChild(icon('check', 12));
      } else if (!active && check.hasChildNodes()) {
        check.replaceChildren();
      }
    }
  });
}

export function updatePlanLine(el: HTMLElement, plan: DownloadPlanSummary | null): void {
  const txt = el.querySelector('span') ?? el;
  if (!plan) {
    txt.textContent = 'Fetch a link to preview the conversion plan.';
    return;
  }
  const size = plan.est_bytes > 0 ? `about ${fmtBytesUi(plan.est_bytes)}` : 'size unknown';
  const secs = plan.est_seconds > 0 ? `~${Math.max(1, Math.round(plan.est_seconds))}s` : '';
  txt.textContent = [plan.video_action, plan.audio_action, size, secs].filter(Boolean).join(' · ');
}

export function createPlanLine(plan: DownloadPlanSummary | null): HTMLElement {
  const el = document.createElement('div');
  el.className = 'dl-plan-line mono';
  el.id = 'dl-plan-line';
  el.appendChild(icon('pipeline-info', 14));
  const txt = document.createElement('span');
  el.appendChild(txt);
  updatePlanLine(el, plan);
  return el;
}

export function createDownloadResultCard(opts: {
  result: DownloadResult;
  thumbPath?: string | null;
  onUseAsSource: () => void;
  onShowInFolder: () => void;
  onCopyPath: () => void;
  onPlay: () => void;
  onDelete: () => void;
}): HTMLElement {
  const r = opts.result;
  const card = createCard({ title: r.skipped ? 'Download skipped' : 'Download complete', subtitle: r.notes.join(' · ') || 'Verified and ready' });
  card.el.id = 'dl-result-card';

  const row = document.createElement('div');
  row.className = 'src-media-grid';

  const thumb = document.createElement('div');
  thumb.className = 'src-thumb-box';
  if (opts.thumbPath) {
    const img = document.createElement('img');
    img.src = toMediaUrl(opts.thumbPath);
    img.alt = r.filename;
    thumb.appendChild(img);
  } else {
    thumb.appendChild(icon('check-circle', 28));
  }

  const col = document.createElement('div');
  col.className = 'src-meta-col';

  const nameEl = createMiddleEllipsis(r.filename, 46, 'dl-result-filename');
  nameEl.title = r.path;

  const badges = document.createElement('div');
  badges.className = 'ks-row';
  if (r.width > 0 && r.height > 0) badges.appendChild(createBadge(`${r.width}×${r.height}`, 'accent'));
  if (r.vcodec) badges.appendChild(createBadge(r.vcodec.toUpperCase(), 'neutral'));
  if (r.duration > 0) badges.appendChild(createBadge(fmtDuration(r.duration), 'neutral'));
  if (r.size_bytes > 0) badges.appendChild(createBadge(fmtBytesUi(r.size_bytes), 'neutral'));

  const actions = document.createElement('div');
  actions.className = 'ks-row';
  actions.append(
    createButton({ label: 'Use as source', variant: 'primary', size: 'sm', iconName: 'source', onClick: opts.onUseAsSource }).el,
    createButton({ label: 'Show in folder', variant: 'secondary', size: 'sm', iconName: 'folder-open', onClick: opts.onShowInFolder }).el,
    createButton({ label: 'Copy path', variant: 'ghost', size: 'sm', iconName: 'copy', onClick: opts.onCopyPath }).el,
    createButton({ label: 'Play', variant: 'ghost', size: 'sm', iconName: 'play', onClick: opts.onPlay }).el,
    createButton({ label: 'Delete file', variant: 'danger', size: 'sm', iconName: 'trash', onClick: opts.onDelete }).el,
  );

  col.append(nameEl, badges, actions);
  row.append(thumb, col);
  card.body.append(row);
  return card.el;
}

export function createHistoryRow(opts: {
  entry: DownloadHistoryEntry;
  onUseAsSource: () => void;
  onShowInFolder: () => void;
  onCopyPath: () => void;
  onPlay: () => void;
  onRemoveFromList: () => void;
  onDeleteFile: () => void;
}): HTMLElement {
  const e = opts.entry;
  const row = document.createElement('div');
  row.className = 'dl-history-row';
  row.dataset.historyId = e.id;

  const thumb = document.createElement('div');
  thumb.className = 'dl-history-thumb';
  if (e.thumb) {
    const img = document.createElement('img');
    img.src = toMediaUrl(e.thumb);
    img.alt = e.title;
    thumb.appendChild(img);
  } else {
    thumb.appendChild(icon('film-play', 18));
  }

  const info = document.createElement('div');
  info.className = 'dl-history-info';
  const title = createMiddleEllipsis(e.title, 44);
  title.title = e.path;
  const meta = document.createElement('div');
  meta.className = 'vvc-field-helper mono';
  meta.textContent = [e.height ? `${e.height}p` : '', e.vcodec ? e.vcodec.toUpperCase() : '', e.size_bytes ? fmtBytesUi(e.size_bytes) : ''].filter(Boolean).join(' · ');
  info.append(title, meta);

  const right = document.createElement('div');
  right.className = 'ks-row';
  if (e.missing) {
    right.appendChild(createBadge('File moved or deleted', 'warn'));
    right.appendChild(createButton({ label: 'Remove from list', variant: 'ghost', size: 'sm', onClick: opts.onRemoveFromList }).el);
  } else {
    right.appendChild(createButton({ label: 'Use as source', variant: 'secondary', size: 'sm', onClick: opts.onUseAsSource }).el);
    right.appendChild(createButton({ label: 'Show', variant: 'ghost', size: 'sm', iconName: 'folder-open', onClick: opts.onShowInFolder }).el);
  }

  row.addEventListener('contextmenu', (ev) => {
    ev.preventDefault();
    openContextMenu(ev.clientX, ev.clientY, 'Download actions', [
      ...(!e.missing
        ? [
            { id: 'use-source', label: 'Use as source', onSelect: opts.onUseAsSource },
            { id: 'show-folder', label: 'Show in folder', onSelect: opts.onShowInFolder },
            { id: 'play', label: 'Play', onSelect: opts.onPlay },
            { id: 'copy-path', label: 'Copy path', onSelect: opts.onCopyPath },
            { id: 'delete-file', label: 'Delete file', onSelect: opts.onDeleteFile },
          ]
        : []),
      { id: 'remove-list', label: 'Remove from list', onSelect: opts.onRemoveFromList },
    ]);
  });

  row.append(thumb, info, right);
  return row;
}

export function createHistoryList(
  entries: DownloadHistoryEntry[],
  handlers: (entry: DownloadHistoryEntry) => Omit<Parameters<typeof createHistoryRow>[0], 'entry'>,
): HTMLElement {
  const card = createCard({ title: 'Recent downloads', subtitle: 'Up to 20 recently downloaded videos' });
  card.el.id = 'dl-history-card';
  const shown = entries.slice(0, 20);
  if (shown.length === 0) {
    const empty = document.createElement('p');
    empty.className = 'vvc-field-helper';
    empty.textContent = 'No downloads yet.';
    card.body.append(empty);
    return card.el;
  }
  const list = createVirtualList({
    items: shown,
    estimateRowHeight: 54,
    ariaLabel: 'Recent downloads',
    renderRow: (entry) => createHistoryRow({ entry, ...handlers(entry) }),
  });
  list.el.classList.add('dl-history-list');
  card.body.append(list.el);
  return card.el;
}

export function showFirstUseNoticeModal(onAccept: () => void): void {
  const body = document.createElement('div');
  body.className = 'stack-sm';
  const p1 = document.createElement('p');
  p1.textContent = 'Only download videos you own or have permission to use. Respect each site\'s terms of service.';
  const p2 = document.createElement('p');
  p2.className = 'vvc-field-helper';
  p2.textContent = 'Downloading requires internet. All clipping, captions, and editing stay offline.';
  body.append(p1, p2);

  const modal = createModal({
    title: 'Downloader notice',
    body,
    actions: [
      createButton({ label: 'Cancel', variant: 'ghost', onClick: () => modal.close() }).el,
      createButton({
        label: 'I understand',
        variant: 'primary',
        onClick: () => {
          modal.close();
          onAccept();
        },
      }).el,
    ],
  });
  modal.open();
}

export function createEngineBanner(status: DownloadEngineStatus | null): HTMLElement {
  const el = document.createElement('div');
  el.className = 'dl-engine-banner';
  if (!status) {
    el.textContent = 'Checking download tools…';
    return el;
  }
  el.textContent = status.js_runtime.found
    ? 'Download tools ready'
    : 'Some 4K/8K formats may be unavailable on this device';
  return el;
}
