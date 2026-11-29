import {
  client,
  isAppInitResult,
  isBridgeEvent,
  isBridgeStatus,
  isDownloadResult,
  isDownloadUserError,
  isStreamInfoSummary,
} from './api/client';
import type { AnalysisResultSummary, DownloadProgressPayload, ExportResult, ScoredClip, WorkspaceId } from './api/types';
import { icon, type IconName } from './icons/sprite';
import { renderAnalyzeScreen, updateAnalyzeProgress } from './screens/analyzeScreen';
import { renderExportScreen, updateExportQueue } from './screens/exportScreen';
import { renderKitchenSink } from './screens/kitchenSink';
import { mountReviewScreen } from './screens/reviewScreen';
import { refreshDownloadPreflight, sanitizeFileStemClient, triggerDownloadFetch } from './screens/sourceDownload';
import { probeAndLoadVideo, renderSourceScreen } from './screens/sourceScreen';
import { selectHardwareBadge, selectWhisperBadge, selectWorkspaceStepState } from './state/selectors';
import { DEFAULT_UI_PREFS, store, type AppStoreState } from './state/store';
import {
  createButton,
  createCommandPalette,
  createEmptyState,
  createLogDrawer,
  createMiddleEllipsis,
  createTaskProgressHud,
  openSetupModal,
  ToastManager,
} from './ui';
import { plural } from './utils/format';

const WORKSPACES: Array<{ id: WorkspaceId; label: string; icon: IconName }> = [
  { id: 'source', label: 'Source', icon: 'source' },
  { id: 'analyze', label: 'Analyze', icon: 'analyze' },
  { id: 'review', label: 'Review', icon: 'review' },
  { id: 'export', label: 'Export', icon: 'export' },
];

function fmtEta(etaS: number | null, frac: number): string {
  if (etaS !== null && etaS > 0) {
    const m = Math.floor(etaS / 60);
    const s = Math.round(etaS % 60);
    return `ETA ${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }
  return frac > 0 ? `${Math.round(frac * 100)}%` : '';
}

function isTextInputFocused(): boolean {
  const el = document.activeElement;
  if (!el) {
    return false;
  }
  const tag = el.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (el as HTMLElement).isContentEditable;
}

async function bootstrap(): Promise<void> {
  const root = document.getElementById('app');
  if (!root) {
    return;
  }

  // R1 dev-time guard: document.scrollingElement and #app must never scroll horizontally or vertically.
  const resetRootScroll = (): void => {
    const se = document.scrollingElement;
    if (se && (se.scrollLeft !== 0 || se.scrollTop !== 0)) {
      console.warn('[R1] Resetting non-zero document scroll:', se.scrollLeft, se.scrollTop);
      se.scrollLeft = 0;
      se.scrollTop = 0;
    }
    if (root.scrollLeft !== 0 || root.scrollTop !== 0) {
      console.warn('[R1] Resetting non-zero #app scroll:', root.scrollLeft, root.scrollTop);
      root.scrollLeft = 0;
      root.scrollTop = 0;
    }
  };
  window.addEventListener('scroll', resetRootScroll, { passive: true, capture: true });
  root.addEventListener('scroll', resetRootScroll, { passive: true });

  try {
    const paths = await client.api().appPaths();
    document.documentElement.classList.add(`platform-${paths.platform}`);
  } catch {
    // Ignore outside Electron
  }

  const toasts = new ToastManager();
  const logDrawer = createLogDrawer((txt) => {
    void client.api().clipboardWrite(txt);
    toasts.show('Logs copied to clipboard', 'ok');
  });

  // Build static shell structure once so scroll positions & focus are never wiped by store updates
  root.innerHTML = `
    <header class="titlebar">
      <div class="titlebar-left">
        <span class="wordmark">
          <img src="./assets/brand/vvc-emblem.svg" alt="Viral Video Clipper" />
          <span>Viral Video Clipper</span>
        </span>
        <span class="chip" id="chip-project">No video loaded</span>
      </div>
      <div class="titlebar-right titlebar-interactive">
        <button type="button" class="btn btn--ghost btn--sm" id="btn-palette" title="Command Palette (⌘/Ctrl+K)">⌘K</button>
        <div class="win-controls">
          <button type="button" class="win-btn" data-win="minimize" aria-label="Minimize">–</button>
          <button type="button" class="win-btn" data-win="maximize" aria-label="Maximize">□</button>
          <button type="button" class="win-btn" data-win="close" aria-label="Close">×</button>
        </div>
      </div>
    </header>

    <aside class="ribbon" aria-label="Workspaces">
      <div class="ribbon-group" id="ribbon-nav"></div>
      <div class="ribbon-group" id="ribbon-util"></div>
    </aside>

    <main class="workspace-host">
      <div class="banner" id="bridge-banner" hidden>
        <span id="bridge-banner-msg">Reconnecting…</span>
        <span class="mono" id="bridge-banner-err"></span>
      </div>
      <div class="banner banner--error" id="error-banner" hidden>
        <span id="error-banner-msg"></span>
        <div class="ks-row">
          <button type="button" class="btn btn--ghost btn--sm" id="btn-copy-error">Copy details</button>
          <button type="button" class="btn btn--secondary btn--sm" id="btn-open-setup">Setup</button>
        </div>
      </div>

      <div class="workspace-header">
        <div>
          <h1 class="workspace-title" id="ws-title">1 · Source</h1>
          <span class="workspace-subtitle" id="ws-subtitle">Select a source video</span>
        </div>
        <div id="ws-header-actions"></div>
      </div>

      <div class="workspace-scroll" id="workspace-scroll" tabindex="0"></div>
      <div id="log-drawer-slot"></div>
    </main>

    <footer class="statusbar">
      <div class="statusbar-left">
        <span class="chip" id="chip-hw-encoder" data-state="checking">Checking system…</span>
        <span class="chip" id="chip-hw-whisper">Whisper · Pending</span>
      </div>
      <div class="statusbar-progress" id="statusbar-progress" aria-live="polite">
        <span id="status-text">Starting…</span>
      </div>
      <div class="statusbar-right">
        <button type="button" class="btn btn--ghost btn--sm" id="btn-log-toggle" aria-label="Toggle Log Drawer" title="Toggle Log Drawer (⌘/Ctrl+L)">Logs</button>
        <span class="mono" id="app-version">v1.0.0</span>
      </div>
    </footer>
  `;

  const taskHud = createTaskProgressHud(() => {
    const active = store.getState().activeTask;
    if (active?.kind === 'export') {
      void client.exportCancel();
    } else if (active?.kind.startsWith('download')) {
      void client.downloadCancel();
    } else {
      void client.analysisCancel();
    }
  });
  root.querySelector('#ws-header-actions')?.appendChild(taskHud.el);

  root.querySelector('#log-drawer-slot')?.appendChild(logDrawer.el);

  const openVideo = async (): Promise<void> => {
    const picked = await client.api().openVideoDialog();
    if (picked) {
      await probeAndLoadVideo(picked, toasts);
    }
  };

  const openDownloadFromLink = (): void => {
    store.setWorkspace('source');
    store.updateDownload({ sourceMode: 'link' });
    void client.api().setUiPrefs({ download_source_mode: 'link' });
    requestAnimationFrame(() => document.querySelector<HTMLInputElement>('#dl-url-input')?.focus());
  };

  const palette = createCommandPalette(() => [
    { id: 'ws-source', label: 'Go to Source', shortcut: '1', run: () => store.setWorkspace('source') },
    { id: 'ws-analyze', label: 'Go to Analyze', shortcut: '2', run: () => store.setWorkspace('analyze') },
    { id: 'ws-review', label: 'Go to Review', shortcut: '3', run: () => store.setWorkspace('review') },
    { id: 'ws-export', label: 'Go to Export', shortcut: '4', run: () => store.setWorkspace('export') },
    { id: 'open-video', label: 'Open Video…', shortcut: '⌘O', run: () => void openVideo() },
    { id: 'download-from-link', label: 'Download video from link…', shortcut: '⌘⇧D', run: openDownloadFromLink },
    { id: 'toggle-logs', label: 'Toggle Log Drawer', shortcut: '⌘L', run: () => store.toggleLogDrawer() },
    { id: 'open-setup', label: 'Settings & System Setup…', run: () => void openSetupModal(toasts) },
  ]);

  let lastRenderedWorkspace: string | null = null;
  let lastVideoPath: string | null = null;
  let lastVideoThumbPath: string | null = null;
  let lastSettingsJson = '';
  let lastAnalysisRef: AnalysisResultSummary | null = null;
  let lastActiveTaskFlag = false;
  let lastDirExists = false;
  let lastExportQueueRef = store.getState().exportQueue;
  let lastResultsRef = store.getState().results;
  let lastDownloadRef = store.getState().download;
  let unmountReview: (() => void) | null = null;

  const render = (state: AppStoreState): void => {
    const kitchenSink = window.location.hash === '#/kitchen-sink';

    // Banners
    const bridgeBanner = root.querySelector<HTMLElement>('#bridge-banner')!;
    const reconnecting = state.bridgeStatus.state === 'reconnecting';
    bridgeBanner.hidden = !reconnecting;
    if (reconnecting) {
      root.querySelector('#bridge-banner-msg')!.textContent = `Reconnecting… (attempt ${state.bridgeStatus.reconnectAttempt})`;
      root.querySelector('#bridge-banner-err')!.textContent = state.bridgeStatus.error ?? '';
    }

    const errBanner = root.querySelector<HTMLElement>('#error-banner')!;
    const bridgeErr = state.bridgeStatus.state === 'failed' ? state.bridgeStatus.error : null;
    errBanner.hidden = !bridgeErr;
    if (bridgeErr) {
      root.querySelector('#error-banner-msg')!.textContent = 'Background engine stopped. Click Setup to check your configuration.';
    }

    // Project chip
    const chipProject = root.querySelector<HTMLElement>('#chip-project')!;
    if (state.video) {
      const name = state.video.path.split(/[/\\]/).pop() ?? state.video.path;
      const ell = createMiddleEllipsis(name, 26);
      const dur = `${Math.floor(state.video.duration / 60)}:${String(Math.round(state.video.duration % 60)).padStart(2, '0')}`;
      chipProject.replaceChildren(ell, document.createTextNode(` · ${dur} · ${state.video.width}×${state.video.height}`));
      chipProject.title = state.videoOrigin?.kind === 'link'
        ? `${state.video.path} (from link: ${state.videoOrigin.site ?? 'Web'})`
        : state.video.path;
      chipProject.className = 'chip chip--accent';
    } else {
      chipProject.textContent = 'No video loaded';
      chipProject.title = '';
      chipProject.className = 'chip';
    }

    // Hardware & Progress in status bar (SINGLE progress surface)
    const hwBadge = selectHardwareBadge(state);
    const encChip = root.querySelector<HTMLElement>('#chip-hw-encoder')!;
    encChip.textContent = hwBadge.label;
    encChip.className = `chip chip--${hwBadge.kind}`;
    encChip.dataset.state = (state.hardware !== null || !state.toolsOk) ? 'ready' : 'checking';

    const whBadge = selectWhisperBadge(state);
    const whChip = root.querySelector<HTMLElement>('#chip-hw-whisper')!;
    whChip.textContent = whBadge.label;
    whChip.className = `chip chip--${whBadge.kind}`;

    root.querySelector('#app-version')!.textContent = `v${state.vvcVersion}`;
    const statusText = root.querySelector<HTMLElement>('#status-text')!;

    if (state.activeTask) {
      const taskText = state.activeTask.message || state.activeTask.stage;
      statusText.textContent = reconnecting ? 'Reconnecting…' : state.statusMessage;
      statusText.title = statusText.textContent;
      taskHud.update({
        active: true,
        label: taskText,
        fraction: state.activeTask.fraction,
        etaText: fmtEta(state.activeTask.eta_s, state.activeTask.fraction),
      });
    } else {
      const idleText = reconnecting ? 'Reconnecting…' : state.statusMessage;
      statusText.textContent = idleText;
      statusText.title = idleText;
      taskHud.update({ active: false, label: '', fraction: 0, etaText: '' });
    }

    // Log drawer
    logDrawer.setOpen(state.logDrawerOpen);
    logDrawer.setLogs(state.logs);

    // Ribbon
    const ribbonNav = root.querySelector<HTMLElement>('#ribbon-nav')!;
    ribbonNav.replaceChildren();
    WORKSPACES.forEach((ws) => {
      const step = selectWorkspaceStepState(state, ws.id);
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `ribbon-btn ${state.workspace === ws.id ? 'is-active' : ''}`;
      btn.dataset.ws = ws.id;
      btn.title = step.tooltip;
      btn.setAttribute('aria-label', ws.label);
      btn.setAttribute('aria-current', state.workspace === ws.id ? 'page' : 'false');
      if (step.locked) {
        btn.disabled = true;
      }

      const glyph = document.createElement('span');
      glyph.className = 'ribbon-state-dot';
      glyph.appendChild(icon(step.glyph, 10));

      const lbl = document.createElement('span');
      lbl.textContent = ws.label;

      btn.append(glyph, icon(ws.icon, 18), lbl);
      btn.addEventListener('click', () => {
        if (!step.locked) {
          store.setWorkspace(ws.id);
        } else {
          toasts.show(step.tooltip, 'warn');
        }
      });
      ribbonNav.appendChild(btn);
    });

    // Header
    const titles: Record<WorkspaceId, [string, string]> = {
      source: ['1 · Source', 'Select a source video'],
      analyze: ['2 · Analyze', 'Configure AI scoring & transcription'],
      review: ['3 · Review', 'Triage & trim candidate clips'],
      export: ['4 · Export', 'Reframe, captions & batch export'],
    };
    const [t, sub] = kitchenSink ? ['Component Kitchen Sink', 'All components & scroll proofs'] : titles[state.workspace];
    root.querySelector('#ws-title')!.textContent = t;
    root.querySelector('#ws-subtitle')!.textContent = sub;

    // Workspace content (re-render only when relevant workspace data changes)
    const scrollArea = root.querySelector<HTMLElement>('#workspace-scroll')!;
    const routeKey = kitchenSink ? 'kitchen-sink' : state.workspace;
    const settingsJson = JSON.stringify(state.settings);
    const activeFlag = state.activeTask !== null;
    const baseChanged =
      routeKey !== lastRenderedWorkspace ||
      (state.video?.path ?? null) !== lastVideoPath ||
      state.videoThumbPath !== lastVideoThumbPath ||
      settingsJson !== lastSettingsJson ||
      state.analysis !== lastAnalysisRef ||
      activeFlag !== lastActiveTaskFlag ||
      state.outputDirExists !== lastDirExists ||
      state.results !== lastResultsRef ||
      (state.workspace === 'source' &&
        (lastDownloadRef.sourceMode !== state.download.sourceMode ||
          (state.download.sourceMode === 'link' && lastDownloadRef !== state.download)));
    lastDownloadRef = state.download;
    const queueChanged = state.exportQueue !== lastExportQueueRef;

    if (!baseChanged && !queueChanged && routeKey === 'analyze' && state.activeTask !== null) {
      updateAnalyzeProgress(scrollArea, state);
    } else if (!baseChanged && queueChanged && routeKey === 'export' && updateExportQueue(scrollArea, state, toasts)) {
      lastExportQueueRef = state.exportQueue;
    } else if (baseChanged || queueChanged) {
      const prevWasReview = lastRenderedWorkspace === 'review' && state.workspace === 'review';
      const wsSwitched = routeKey !== lastRenderedWorkspace;
      const prevInspScroll = prevWasReview
        ? (scrollArea.querySelector<HTMLElement>('#rev-insp-scroll')?.scrollTop ?? 0)
        : 0;
      lastRenderedWorkspace = routeKey;
      lastVideoPath = state.video?.path ?? null;
      lastVideoThumbPath = state.videoThumbPath;
      lastSettingsJson = settingsJson;
      lastAnalysisRef = state.analysis;
      lastActiveTaskFlag = activeFlag;
      lastDirExists = state.outputDirExists;
      lastExportQueueRef = state.exportQueue;
      lastResultsRef = state.results;

      if (unmountReview) {
        unmountReview();
        unmountReview = null;
      }
      if (wsSwitched) {
        scrollArea.classList.remove('ws-entering');
        void scrollArea.offsetWidth;
        scrollArea.classList.add('ws-entering');
      }
      if (kitchenSink) {
        if (!scrollArea.querySelector('.ks-grid')) {
          renderKitchenSink(scrollArea);
        }
      } else if (state.workspace === 'source') {
        renderSourceScreen(scrollArea, state, toasts);
      } else if (state.workspace === 'analyze') {
        renderAnalyzeScreen(scrollArea, state, toasts);
      } else if (state.workspace === 'review') {
        unmountReview = mountReviewScreen(scrollArea, state, toasts);
        if (prevWasReview && prevInspScroll > 0) {
          const inspScroll = scrollArea.querySelector<HTMLElement>('#rev-insp-scroll');
          if (inspScroll) inspScroll.scrollTop = prevInspScroll;
        }
      } else if (state.workspace === 'export') {
        renderExportScreen(scrollArea, state, toasts);
      } else {
        scrollArea.replaceChildren(
          createEmptyState({
            iconName: 'source',
            title: 'Workspace',
            description: '',
          }),
        );
      }
    }
  };

  root.querySelector('#btn-palette')?.addEventListener('click', () => palette.open());
  root.querySelector('#btn-log-toggle')?.addEventListener('click', () => store.toggleLogDrawer());
  root.querySelector('#btn-copy-error')?.addEventListener('click', () => {
    const errText = root.querySelector('#error-banner-msg')?.textContent ?? '';
    void client.api().clipboardWrite(errText);
    toasts.show('Error details copied', 'ok');
  });
  root.querySelector('#btn-open-setup')?.addEventListener('click', () => void openSetupModal(toasts));

  const setupRibbonBtn = createButton({
    variant: 'icon',
    size: 'sm',
    iconName: 'gear',
    ariaLabel: 'Settings & System Setup',
    tooltip: 'Settings & System Setup',
    onClick: () => void openSetupModal(toasts),
  });
  setupRibbonBtn.el.id = 'ribbon-setup-btn';
  root.querySelector('#ribbon-util')?.appendChild(setupRibbonBtn.el);
  root.querySelectorAll<HTMLButtonElement>('[data-win]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const action = btn.dataset.win as 'minimize' | 'maximize' | 'close' | undefined;
      if (action) {
        void client.api().windowControl(action);
      }
    });
  });

  window.addEventListener('keydown', (e) => {
    const mod = e.metaKey || e.ctrlKey;
    if (mod && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      palette.open();
      return;
    }
    if (mod && e.key.toLowerCase() === 'l') {
      e.preventDefault();
      store.toggleLogDrawer();
      return;
    }
    if (mod && e.shiftKey && e.key.toLowerCase() === 'd') {
      e.preventDefault();
      openDownloadFromLink();
      return;
    }
    if (mod && e.key.toLowerCase() === 'o') {
      e.preventDefault();
      void openVideo();
      return;
    }
    if (e.key === 'Escape' && store.getState().activeTask) {
      const kind = store.getState().activeTask?.kind ?? '';
      if (kind.startsWith('download')) void client.downloadCancel();
      else if (kind === 'export') void client.exportCancel();
      else void client.analysisCancel();
      return;
    }
    if (!isTextInputFocused() && ['1', '2', '3', '4'].includes(e.key)) {
      const targetWs = WORKSPACES[Number(e.key) - 1]?.id;
      if (targetWs) {
        const step = selectWorkspaceStepState(store.getState(), targetWs);
        if (!step.locked) {
          store.setWorkspace(targetWs);
        }
      }
    }
  });

  window.addEventListener('paste', (e) => {
    if (isTextInputFocused()) return;
    const text = e.clipboardData?.getData('text')?.trim() ?? '';
    if (/^https?:\/\/\S+$/i.test(text)) {
      e.preventDefault();
      openDownloadFromLink();
      void triggerDownloadFetch(text, toasts);
    }
  });

  store.subscribe(render);
  window.addEventListener('hashchange', () => render(store.getState()));
  render(store.getState());

  const api = client.api();
  api.onBridgeStatus((raw) => {
    if (isBridgeStatus(raw)) {
      const prevTask = store.getState().activeTask;
      if ((raw.state === 'reconnecting' || raw.state === 'failed' || raw.state === 'stopped') && prevTask) {
        const nextQ = store.getState().exportQueue.map((q) =>
          q.status === 'running' ? { ...q, status: 'failed' as const, error: 'Interrupted — backend restarted' } : q,
        );
        store.update({ activeTask: null, exportQueue: nextQ, statusMessage: 'Task interrupted — please try again' });
        toasts.show('Python backend stopped mid-task and is recovering…', 'warn');
      }
      store.setBridgeStatus(raw);
      if (raw.state === 'failed') {
        void openSetupModal(toasts);
      }
    }
  });
  api.onInitData((raw) => {
    if (isAppInitResult(raw)) {
      store.applyInit(raw);
      void client.api().getUiPrefs().then((rawPrefs) => {
        const rawNaming = typeof rawPrefs.naming === 'object' && rawPrefs.naming !== null
          ? (rawPrefs.naming as Record<string, unknown>)
          : {};
        const policy = rawPrefs.conflict_policy;
        store.update({
          uiPrefs: {
            naming: {
              base_name: typeof rawNaming.base_name === 'string' && rawNaming.base_name ? rawNaming.base_name : DEFAULT_UI_PREFS.naming.base_name,
              add_score_prefix: Boolean(rawNaming.add_score_prefix),
              add_source_stem: Boolean(rawNaming.add_source_stem),
              advanced_enabled: Boolean(rawNaming.advanced_enabled),
              advanced_template: typeof rawNaming.advanced_template === 'string' && rawNaming.advanced_template
                ? rawNaming.advanced_template
                : DEFAULT_UI_PREFS.naming.advanced_template,
            },
            conflict_policy: policy === 'replace' || policy === 'keep_both' || policy === 'skip' ? policy : 'ask',
            ...(typeof rawPrefs.last_export_mb_per_s === 'number'
              ? { last_export_mb_per_s: rawPrefs.last_export_mb_per_s }
              : {}),
            ...(rawPrefs.download_source_mode === 'link' || rawPrefs.download_source_mode === 'file'
              ? { download_source_mode: rawPrefs.download_source_mode }
              : {}),
            ...(typeof rawPrefs.downloader_terms_accepted === 'boolean'
              ? { downloader_terms_accepted: rawPrefs.downloader_terms_accepted }
              : {}),
            ...(typeof rawPrefs.download_add_resolution === 'boolean'
              ? { download_add_resolution: rawPrefs.download_add_resolution }
              : {}),
            ...(typeof rawPrefs.js_runtime_path === 'string'
              ? { js_runtime_path: rawPrefs.js_runtime_path }
              : {}),
          },
        });
        store.updateDownload({
          sourceMode: rawPrefs.download_source_mode === 'link' ? 'link' : 'file',
          termsAccepted: Boolean(rawPrefs.downloader_terms_accepted),
          addResolution: typeof rawPrefs.download_add_resolution === 'boolean' ? rawPrefs.download_add_resolution : true,
        });
      }).catch(() => undefined);
      void client.cacheInfo().then((c) => store.update({ cacheBytes: c.size_bytes })).catch(() => undefined);
      if (!raw.tools_ok) {
        void openSetupModal(toasts);
      }
    }
  });
  api.onBridgeEvent((raw) => {
    if (!isBridgeEvent(raw)) {
      return;
    }
    if (raw.type === 'log') {
      store.appendLog(raw.level, raw.text);
    } else if (raw.type === 'item') {
      if (raw.name === 'clips_updated' && Array.isArray(raw.payload)) {
        store.update({ clips: raw.payload as ScoredClip[] });
      } else if (raw.name === 'clip_started' && raw.payload && typeof raw.payload === 'object') {
        const p = raw.payload as Record<string, unknown>;
        const cid = typeof p.id === 'number' ? p.id : typeof p.clip_id === 'number' ? p.clip_id : null;
        if (cid !== null) {
          const nextQ = store.getState().exportQueue.map((q) => (q.clipId === cid ? { ...q, status: 'running' as const } : q));
          store.update({ exportQueue: nextQ });
        }
      } else if (raw.name === 'stream_info' && isStreamInfoSummary(raw.payload)) {
        const s = raw.payload;
        const curDl = store.getState().download;
        store.updateDownload({
          fetchState: 'ready',
          summary: s,
          fileStem: curDl.fileStem && curDl.summary?.url === s.url ? curDl.fileStem : sanitizeFileStemClient(s.title),
          error: null,
        });
        void client.downloadReselect({
          url: s.url,
          cap: curDl.cap,
          mode: curDl.formatMode,
          profile: curDl.proresProfile,
          speed: curDl.speed,
        }).then((r) => {
          const prevThumb = store.getState().download.summary?.thumbnail_path ?? null;
          store.updateDownload({
            summary: { ...r.info, thumbnail_path: r.info.thumbnail_path ?? prevThumb },
            plan: r.plan,
          });
        }).catch(() => undefined);
        if (s.thumbnail_url && !s.thumbnail_path) {
          void client.downloadThumb(s.thumbnail_url).then((tp) => {
            if (tp && store.getState().download.summary?.url === s.url) {
              store.updateDownload({ summary: { ...store.getState().download.summary!, thumbnail_path: tp } });
            }
          }).catch(() => undefined);
        }
      } else if (raw.name === 'progress' && raw.kind === 'download' && raw.payload && typeof raw.payload === 'object') {
        store.updateDownload({ progress: raw.payload as DownloadProgressPayload });
      } else if (raw.name === 'error_detail' && isDownloadUserError(raw.payload)) {
        store.updateDownload({ error: raw.payload });
      } else if (raw.name === 'clip_exported' && raw.payload && typeof raw.payload === 'object') {
        const r = raw.payload as ExportResult;
        if (typeof r.clip_id === 'number' && typeof r.ok === 'boolean') {
          const nextQ = store.getState().exportQueue.map((q) =>
            q.clipId === r.clip_id
              ? {
                ...q,
                status: r.ok ? ('done' as const) : ('failed' as const),
                encoder: r.encoder,
                seconds: r.seconds,
                error: r.error,
                notes: r.notes,
                path: r.path,
              }
              : q,
          );
          store.update({ exportQueue: nextQ });
        } else {
          toasts.show('Received malformed clip_exported event', 'warn');
          store.appendLog('warning', 'Malformed clip_exported payload');
        }
      }
    } else if (raw.type === 'progress') {
      store.update({
        activeTask: {
          kind: raw.kind,
          stage: raw.stage,
          fraction: raw.fraction,
          message: raw.message,
          eta_s: raw.eta_s,
        },
      });
    } else if (raw.type === 'done') {
      const curSettings = store.getState().settings;
      if (raw.cancelled) {
        store.update({ activeTask: null, statusMessage: 'Cancelled' });
        if (raw.kind.startsWith('download')) {
          store.updateDownload({ fetchState: store.getState().download.summary ? 'ready' : 'idle', pendingAnalyzeAfterDownload: false, progress: null });
        }
        toasts.show('Task cancelled', 'warn');
      } else if (raw.kind === 'download_fetch' && isStreamInfoSummary(raw.payload)) {
        store.update({ activeTask: null, statusMessage: 'Ready' });
        store.updateDownload({ fetchState: 'ready', summary: raw.payload });
      } else if (raw.kind === 'download' && isDownloadResult(raw.payload)) {
        const dlRes = raw.payload;
        const curDl = store.getState().download;
        const analyzeAfter = curDl.pendingAnalyzeAfterDownload && !dlRes.skipped;
        store.update({ activeTask: null, statusMessage: dlRes.skipped ? 'Skipped' : 'Download complete' });
        store.updateDownload({ result: dlRes, progress: null, pendingAnalyzeAfterDownload: false });
        void client.downloadHistoryVerify().then((entries) => store.updateDownload({ history: entries })).catch(() => undefined);
        void refreshDownloadPreflight();
        if (analyzeAfter) {
          void (async () => {
            const loaded = await probeAndLoadVideo(dlRes.path, toasts, {
              kind: 'link',
              site: curDl.summary?.site || 'Web',
              url: curDl.url,
            });
            if (!loaded) return;
            store.setWorkspace('analyze');
            const a = store.getState().settings?.analysis;
            const summaryLabel = a ? `${a.min_duration}–${a.max_duration} s clips, top ${a.top_n}` : 'stored settings';
            toasts.show(`Download finished · analyzing (${summaryLabel})`, 'ok');
            await client.analysisStart(loaded.path);
          })();
        } else {
          toasts.show(dlRes.skipped ? 'Download skipped' : 'Download complete!', dlRes.skipped ? 'info' : 'ok');
        }
      } else if (raw.kind === 'analyze' && raw.payload && typeof raw.payload === 'object') {
        const p = raw.payload as { analysis: AnalysisResultSummary; clips: ScoredClip[] };
        store.update({
          activeTask: null,
          analysis: p.analysis,
          clips: p.clips,
          lastRankedParams: curSettings
            ? {
              min_duration: curSettings.analysis.min_duration,
              max_duration: curSettings.analysis.max_duration,
              top_n: curSettings.analysis.top_n,
              min_score: curSettings.analysis.min_score,
            }
            : null,
          statusMessage: '',
        });
        toasts.show(`Found ${plural(p.clips.length, 'clip')}!`, 'ok');
        void client.cacheInfo().then((c) => store.update({ cacheBytes: c.size_bytes })).catch(() => undefined);
      } else if (raw.kind === 'rank' && Array.isArray(raw.payload)) {
        const clips = raw.payload as ScoredClip[];
        store.update({
          activeTask: null,
          clips,
          lastRankedParams: curSettings
            ? {
              min_duration: curSettings.analysis.min_duration,
              max_duration: curSettings.analysis.max_duration,
              top_n: curSettings.analysis.top_n,
              min_score: curSettings.analysis.min_score,
            }
            : null,
          statusMessage: '',
        });
        toasts.show(`Updated ranking: ${plural(clips.length, 'clip')}`, 'ok');
      } else if (raw.kind === 'export' && Array.isArray(raw.payload)) {
        const results = raw.payload as ExportResult[];
        const byId = new Map(results.map((r) => [r.clip_id, r]));
        const nextQ = store.getState().exportQueue.map((q) => {
          const r = byId.get(q.clipId);
          if (!r) return q;
          const status = r.mode === 'skipped' ? ('skipped' as const) : r.ok ? ('done' as const) : ('failed' as const);
          return {
            ...q,
            status,
            encoder: r.encoder,
            seconds: r.seconds,
            error: r.error,
            notes: r.notes,
            path: r.path,
          };
        });
        const okCount = results.filter((r) => r.ok && r.mode !== 'skipped').length;
        store.update({
          activeTask: null,
          results,
          exportQueue: nextQ,
          statusMessage: `Exported ${okCount} of ${plural(results.length, 'clip')}`,
        });
        toasts.show('Export complete!', 'ok');
      } else {
        store.update({ activeTask: null, statusMessage: 'Ready' });
      }
    } else if (raw.type === 'error') {
      store.update({ activeTask: null, statusMessage: 'Error' });
      if (raw.kind.startsWith('download')) {
        const curErr = store.getState().download.error;
        store.updateDownload({
          fetchState: 'error',
          pendingAnalyzeAfterDownload: false,
          progress: null,
          error: curErr ?? { code: 'download_error', message: raw.message, hint: '', action: 'retry' },
        });
      }
      toasts.show(raw.message, 'danger');
    }
  });

  api.onShortcut((action) => {
    if (action === 'command-palette') {
      palette.open();
    } else if (action === 'toggle-log') {
      store.toggleLogDrawer();
    } else if (action === 'open-video') {
      void openVideo();
    } else if (action === 'download-from-link') {
      openDownloadFromLink();
    } else if (action.startsWith('workspace:')) {
      const ws = action.split(':')[1] as WorkspaceId | undefined;
      if (ws && !selectWorkspaceStepState(store.getState(), ws).locked) {
        store.setWorkspace(ws);
      }
    }
  });

  try {
    const initialStatus = await client.getBridgeStatus();
    store.setBridgeStatus(initialStatus);
    if (initialStatus.state === 'running' && !store.getState().hardware) {
      const initRes = await client.init();
      store.applyInit(initRes);
      const c = await client.cacheInfo();
      store.update({ cacheBytes: c.size_bytes });
    }
  } catch {
    // Wait for onInitData
  }

  await document.fonts.ready;
  const splash = document.createElement('div');
  splash.className = 'vvc-splash';
  splash.id = 'vvc-splash';
  splash.innerHTML = `
    <div class="vvc-splash-card">
      <img class="vvc-splash-logo" src="./assets/brand/vvc-emblem.svg" alt="Viral Video Clipper" />
      <div class="vvc-splash-title">Viral Video Clipper</div>
      <div class="vvc-splash-sub">Local AI Clip Studio</div>
    </div>
  `;
  document.body.appendChild(splash);
  window.setTimeout(() => {
    splash.classList.add('is-hiding');
    window.setTimeout(() => splash.remove(), 300);
  }, 3000);

  window.requestAnimationFrame(() => api.signalReady());
}

void bootstrap();
