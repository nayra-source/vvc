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
import { renderAnalyzeScreen, updateAnalyzeProgress } from './screens/analyzeScreen';
import { renderExportScreen } from './screens/exportScreen';
import { sanitizeFileStemClient } from './screens/sourceDownload';
import { probeAndLoadVideo, renderSourceScreen } from './screens/sourceScreen';
import { store, type AppStoreState } from './state/store';
import { createAppHeader, ToastManager, type StepId } from './ui';
import { plural } from './utils/format';

function releaseMediaElements(root: HTMLElement): void {
  root.querySelectorAll<HTMLVideoElement>('video').forEach((v) => {
    v.pause();
    v.removeAttribute('src');
    v.load();
  });
}

function workspaceToStep(ws: WorkspaceId): StepId {
  if (ws === 'analyze') return 2;
  if (ws === 'export' || ws === 'review') return 3;
  return 1;
}

function getMaxReachableStep(state: AppStoreState): StepId {
  if (state.clips.length > 0) return 3;
  if (state.video !== null && (state.analysis !== null || state.activeTask?.kind === 'analyze')) return 2;
  return 1;
}

async function bootstrap(): Promise<void> {
  const root = document.getElementById('app');
  if (!root) return;

  try {
    const paths = await client.api().appPaths();
    document.documentElement.classList.add(`platform-${paths.platform}`);
  } catch {
    // Ignore outside Electron
  }

  const toasts = new ToastManager();

  const header = createAppHeader((step) => {
    if (step === 1) store.setWorkspace('source');
    else if (step === 2) store.setWorkspace('analyze');
    else if (step === 3) store.setWorkspace('export');
  });

  const mainHost = document.createElement('main');
  mainHost.className = 'app-main';
  mainHost.id = 'app-main';

  root.replaceChildren(header.el, mainHost);

  let lastWorkspace: WorkspaceId | null = null;
  let lastVideoPath: string | null = null;
  let lastThumbPath: string | null = null;
  let lastSettingsJson = '';
  let lastClipsRef: ScoredClip[] | null = null;
  let lastResultsRef: ExportResult[] | null = null;
  let lastActiveKind: string | null = null;
  let lastDlUrl = '';

  const render = (state: AppStoreState): void => {
    const currentStep = workspaceToStep(state.workspace);
    const maxStep = getMaxReachableStep(state);
    header.update(currentStep, maxStep);

    const activeKind = state.activeTask?.kind ?? null;
    const settingsJson = JSON.stringify(state.settings?.recent_videos ?? []);
    const needsFullRender =
      state.workspace !== lastWorkspace ||
      (state.video?.path ?? null) !== lastVideoPath ||
      state.videoThumbPath !== lastThumbPath ||
      settingsJson !== lastSettingsJson ||
      state.clips !== lastClipsRef ||
      state.results !== lastResultsRef ||
      activeKind !== lastActiveKind ||
      (state.workspace === 'source' && state.download.url !== lastDlUrl && !document.activeElement?.matches('#dl-url-input'));

    if (!needsFullRender && state.workspace === 'analyze' && activeKind !== null) {
      updateAnalyzeProgress(mainHost, state);
      return;
    }

    if (!needsFullRender && state.workspace === 'export' && activeKind === 'export') {
      const btn = mainHost.querySelector<HTMLButtonElement>('#btn-export-download');
      if (btn) {
        const pct = Math.round((state.activeTask?.fraction ?? 0) * 100);
        btn.textContent = `Downloading… ${pct}%`;
      }
      return;
    }

    if (!needsFullRender) return;

    if (state.workspace !== lastWorkspace) {
      releaseMediaElements(mainHost);
    }

    lastWorkspace = state.workspace;
    lastVideoPath = state.video?.path ?? null;
    lastThumbPath = state.videoThumbPath;
    lastSettingsJson = settingsJson;
    lastClipsRef = state.clips;
    lastResultsRef = state.results;
    lastActiveKind = activeKind;
    lastDlUrl = state.download.url;

    if (state.workspace === 'source') {
      renderSourceScreen(mainHost, state, toasts);
    } else if (state.workspace === 'analyze') {
      renderAnalyzeScreen(mainHost, state);
    } else {
      renderExportScreen(mainHost, state, toasts);
    }
  };

  store.subscribe(render);
  render(store.getState());

  window.addEventListener('keydown', (e) => {
    const tag = document.activeElement?.tagName ?? '';
    const typing = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'o') {
      e.preventDefault();
      if (store.getState().workspace === 'source') {
        void client.api().openVideoDialog().then((picked) => {
          if (picked) void probeAndLoadVideo(picked, toasts);
        });
      }
    } else if (!typing && e.key === ' ' && store.getState().workspace === 'export') {
      const playBtn = document.querySelector<HTMLButtonElement>('.phone-frame__play-btn');
      if (playBtn) {
        e.preventDefault();
        playBtn.click();
      }
    } else if (e.key === 'Escape' && store.getState().activeTask) {
      const kind = store.getState().activeTask?.kind ?? '';
      if (kind.startsWith('download')) void client.downloadCancel();
      else if (kind === 'export') void client.exportCancel();
      else void client.analysisCancel();
    }
  });

  const api = client.api();

  api.onBridgeStatus((raw) => {
    if (isBridgeStatus(raw)) {
      const prevTask = store.getState().activeTask;
      if ((raw.state === 'reconnecting' || raw.state === 'failed' || raw.state === 'stopped') && prevTask) {
        store.update({ activeTask: null, statusMessage: 'Task interrupted' });
        toasts.show('Background engine restarted — please try again', 'warn');
      }
      store.setBridgeStatus(raw);
    }
  });

  api.onInitData((raw) => {
    if (isAppInitResult(raw)) {
      store.applyInit(raw);
      if (!raw.tools_ok && raw.tools_error) {
        toasts.show(raw.tools_error, 'danger');
      }
    }
  });

  api.onBridgeEvent((raw) => {
    if (!isBridgeEvent(raw)) return;

    if (raw.type === 'log') {
      store.appendLog(raw.level, raw.text);
    } else if (raw.type === 'item') {
      if (raw.name === 'clips_updated' && Array.isArray(raw.payload)) {
        store.update({ clips: raw.payload as ScoredClip[] });
      } else if (raw.name === 'stream_info' && isStreamInfoSummary(raw.payload)) {
        const s = raw.payload;
        store.updateDownload({
          fetchState: 'ready',
          summary: s,
          fileStem: sanitizeFileStemClient(s.title),
          error: null,
        });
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
      if (raw.cancelled) {
        store.update({ activeTask: null, statusMessage: 'Cancelled' });
        if (raw.kind.startsWith('download')) {
          store.updateDownload({
            fetchState: store.getState().download.summary ? 'ready' : 'idle',
            progress: null,
          });
        }
        return;
      }

      if (raw.kind === 'download_fetch' && isStreamInfoSummary(raw.payload)) {
        store.update({ activeTask: null, statusMessage: 'Ready' });
        store.updateDownload({ fetchState: 'ready', summary: raw.payload });
      } else if (raw.kind === 'download' && isDownloadResult(raw.payload)) {
        const dlRes = raw.payload;
        const curDl = store.getState().download;
        store.update({ activeTask: null, statusMessage: 'Download complete' });
        store.updateDownload({ result: dlRes, progress: null });
        void probeAndLoadVideo(dlRes.path, toasts, {
          kind: 'link',
          site: curDl.summary?.site || 'Web',
          url: curDl.url,
        });
      } else if (raw.kind === 'analyze' && raw.payload && typeof raw.payload === 'object') {
        const p = raw.payload as { analysis: AnalysisResultSummary; clips: ScoredClip[] };
        store.update({
          activeTask: null,
          analysis: p.analysis,
          clips: p.clips,
          statusMessage: `Found ${plural(p.clips.length, 'clip')}`,
        });
        window.setTimeout(() => {
          if (store.getState().workspace === 'analyze') {
            if (store.getState().clips.length > 0) {
              store.setWorkspace('export');
            } else {
              toasts.show('No clip-worthy moments were found in this video', 'warn');
              store.setWorkspace('source');
            }
          }
        }, 600);
      } else if (raw.kind === 'export' && Array.isArray(raw.payload)) {
        const results = raw.payload as ExportResult[];
        const okCount = results.filter((r) => r.ok && r.mode !== 'skipped').length;
        store.update({
          activeTask: null,
          results,
          statusMessage: `Exported ${okCount} of ${plural(results.length, 'clip')}`,
        });
        if (okCount > 0) {
          toasts.show('Saved to your Viral Clips folder', 'ok');
        }
      } else {
        store.update({ activeTask: null, statusMessage: 'Ready' });
      }
    } else if (raw.type === 'error') {
      store.update({ activeTask: null, statusMessage: 'Error' });
      if (raw.kind.startsWith('download')) {
        const curErr = store.getState().download.error;
        store.updateDownload({
          fetchState: 'error',
          progress: null,
          error: curErr ?? { code: 'download_error', message: raw.message, hint: '', action: 'retry' },
        });
      }
      toasts.show(raw.message, 'danger');
    }
  });

  try {
    const initialStatus = await client.getBridgeStatus();
    store.setBridgeStatus(initialStatus);
    if (initialStatus.state === 'running' && !store.getState().hardware) {
      const initRes = await client.init();
      store.applyInit(initRes);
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
      <img class="vvc-splash-logo" src="./assets/brand/vvc-emblem-256.png" alt="Viral Video Clipper" />
      <div class="vvc-splash-title">Viral Video Clipper</div>
    </div>
  `;
  document.body.appendChild(splash);

  window.requestAnimationFrame(() => api.signalReady());

  window.setTimeout(() => {
    splash.classList.add('is-hiding');
    window.setTimeout(() => splash.remove(), 300);
  }, 3750);
}

void bootstrap();
