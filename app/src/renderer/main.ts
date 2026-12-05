import {
  client,
  isAppInitResult,
  isBridgeEvent,
  isBridgeStatus,
  isDownloadResult,
  isDownloadUserError,
  isStreamInfoSummary,
} from './api/client';
import type {
  AnalysisResultSummary,
  CaptionEventsResult,
  DownloadProgressPayload,
  ExportResult,
  ScoredClip,
  WorkspaceId,
} from './api/types';
import {
  flushAnalyzeCaptionSettings,
  renderAnalyzeScreen,
  syncAnalyzeCaptionConfig,
  updateAnalyzeProgress,
} from './screens/analyzeScreen';
import { renderExportScreen, seedCaptionEvents, seedClipPreview, syncExportCaptions } from './screens/exportScreen';
import { sanitizeFileStemClient } from './screens/sourceDownload';
import { probeAndLoadVideo, renderSourceScreen } from './screens/sourceScreen';
import { store, type AppStoreState } from './state/store';
import { createAppHeader, openConfirmModal, showError, ToastManager, type StepId, type StepStatus } from './ui';
import { waitForEventsReady } from './utils/captionCache';
import { formatError } from './utils/errors';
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
  if (
    state.video !== null &&
    (state.workspace === 'analyze' ||
      state.analysis !== null ||
      state.activeTask?.kind === 'analyze' ||
      state.analysisError !== null)
  ) {
    return 2;
  }
  return 1;
}

function deriveStepStatuses(
  state: AppStoreState,
  currentStep: StepId,
  maxStep: StepId,
): Record<StepId, StepStatus> {
  const step1: StepStatus = currentStep === 1 ? 'active' : 'completed';
  const step2: StepStatus =
    maxStep < 2
      ? 'disabled'
      : state.analysisError !== null && currentStep === 2
        ? 'error'
        : currentStep === 2
          ? 'active'
          : 'completed';
  const step3: StepStatus =
    maxStep < 3
      ? 'disabled'
      : currentStep === 3
        ? 'active'
        : 'completed';
  return { 1: step1, 2: step2, 3: step3 };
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
    const maxStep = getMaxReachableStep(store.getState());
    if (step > maxStep) return;
    if (step === 1) store.setWorkspace('source');
    else if (step === 2) store.setWorkspace('analyze');
    else if (step === 3) store.setWorkspace('export');
  });

  const mainHost = document.createElement('main');
  mainHost.className = 'app-main';
  mainHost.id = 'app-main';

  const coldStartBanner = document.createElement('div');
  coldStartBanner.id = 'vvc-cold-start-banner';
  coldStartBanner.className = 'vvc-cold-start-banner';
  coldStartBanner.setAttribute('role', 'status');
  coldStartBanner.setAttribute('aria-live', 'polite');
  coldStartBanner.hidden = true;
  const coldStartText = document.createElement('div');
  coldStartText.className = 'vvc-cold-start-banner__text';
  const coldStartBar = document.createElement('div');
  coldStartBar.className = 'vvc-cold-start-banner__bar';
  coldStartBanner.append(coldStartText, coldStartBar);

  root.replaceChildren(header.el, mainHost, coldStartBanner);

  let lastWorkspace: WorkspaceId | null = null;
  let lastVideoPath: string | null = null;
  let lastThumbPath: string | null = null;
  let lastSettingsJson = '';
  let lastClipsRef: ScoredClip[] | null = null;
  let lastResultsRef: ExportResult[] | null = null;
  let lastActiveKind: string | null = null;
  let lastAnalysisComplete = false;
  let lastAnalysisError: string | null = null;
  let lastDlUrl = '';
  let lastAssetStatus: string = 'idle';
  let lastAssetError: string | null = null;
  let lastOllamaStatus: string = 'untested';
  let lastOllamaModel: string | null = null;

  const render = (state: AppStoreState): void => {
    const currentStep = workspaceToStep(state.workspace);
    const maxStep = getMaxReachableStep(state);
    header.update(currentStep, maxStep, deriveStepStatuses(state, currentStep, maxStep));

    const activeKind = state.activeTask?.kind ?? null;
    const analysisComplete = state.analysis !== null;
    const settingsJson = JSON.stringify({
      recent_videos: state.settings?.recent_videos ?? [],
      captions: state.settings?.export.captions ?? true,
      caption_style: state.settings?.export.caption_style ?? null,
      speaker_focus: state.settings?.export.speaker_focus ?? true,
      language: state.settings?.analysis.language ?? 'en',
    });

    // Keep Creating-tab video & color pickers mounted in-place while styling captions
    const inCreatingCaptionConfig =
      state.workspace === 'analyze' &&
      lastWorkspace === 'analyze' &&
      state.video !== null &&
      state.video.path === lastVideoPath &&
      activeKind === null &&
      lastActiveKind === null &&
      !analysisComplete &&
      !lastAnalysisComplete &&
      state.analysisError === null &&
      lastAnalysisError === null;

    if (
      inCreatingCaptionConfig &&
      (settingsJson !== lastSettingsJson || state.videoThumbPath !== lastThumbPath) &&
      syncAnalyzeCaptionConfig(mainHost, state)
    ) {
      lastSettingsJson = settingsJson;
      lastThumbPath = state.videoThumbPath;
      return;
    }

    // Keep Export-tab clip players mounted in-place while changing caption style or language
    const clipsStructurallySame =
      lastClipsRef !== null &&
      state.clips.length === lastClipsRef.length &&
      state.clips.every((c, i) => {
        const prev = lastClipsRef![i];
        return (
          prev !== undefined &&
          c.id === prev.id &&
          c.start === prev.start &&
          c.end === prev.end &&
          c.approved === prev.approved &&
          c.rank === prev.rank
        );
      });

    const inExportCaptionOnlyUpdate =
      state.workspace === 'export' &&
      lastWorkspace === 'export' &&
      state.video !== null &&
      state.video.path === lastVideoPath &&
      activeKind === null &&
      lastActiveKind === null &&
      state.results === lastResultsRef &&
      clipsStructurallySame &&
      (settingsJson !== lastSettingsJson || state.clips !== lastClipsRef);

    if (inExportCaptionOnlyUpdate && syncExportCaptions(mainHost, state, state.clips !== lastClipsRef)) {
      lastSettingsJson = settingsJson;
      lastClipsRef = state.clips;
      return;
    }

    const needsFullRender =
      state.workspace !== lastWorkspace ||
      (state.video?.path ?? null) !== lastVideoPath ||
      state.videoThumbPath !== lastThumbPath ||
      settingsJson !== lastSettingsJson ||
      state.clips !== lastClipsRef ||
      state.results !== lastResultsRef ||
      activeKind !== lastActiveKind ||
      analysisComplete !== lastAnalysisComplete ||
      state.analysisError !== lastAnalysisError ||
      state.assetProvisioning.status !== lastAssetStatus ||
      state.assetProvisioning.error !== lastAssetError ||
      (state.workspace === 'source' && state.download.url !== lastDlUrl && !document.activeElement?.matches('#dl-url-input'));

    if (!needsFullRender && state.workspace === 'source' && state.assetProvisioning.status === 'running') {
      const msgEl = mainHost.querySelector<HTMLElement>('[data-testid="asset-provisioning-msg"]');
      if (msgEl) msgEl.textContent = state.assetProvisioning.message || 'Starting first-time setup…';
      return;
    }

    if (!needsFullRender && state.workspace === 'analyze' && activeKind !== null) {
      updateAnalyzeProgress(mainHost, state);
      return;
    }

    if (!needsFullRender && state.workspace === 'export' && activeKind === 'export') {
      const btn = mainHost.querySelector<HTMLButtonElement>('#btn-export-download');
      if (btn) {
        const pct = Math.round((state.activeTask?.fraction ?? 0) * 100);
        btn.textContent = `Exporting… ${pct}%`;
        btn.setAttribute('aria-busy', 'true');
      }
      return;
    }

    if (
      state.workspace === 'analyze' &&
      state.ollamaStatus !== 'untested' &&
      (state.ollamaStatus !== lastOllamaStatus || state.ollamaModel !== lastOllamaModel)
    ) {
      lastOllamaStatus = state.ollamaStatus;
      lastOllamaModel = state.ollamaModel;
      if (state.ollamaStatus === 'ok') {
        const modelLabel = state.ollamaModel ? ` (${state.ollamaModel})` : '';
        toasts.show(
          `Ollama connected${modelLabel} — AI hook scoring & local translation active.`,
          'ok',
          5000,
        );
      } else if (state.ollamaStatus === 'offline') {
        const tips = [
          'Ollama is offline — Tip: install Ollama for smarter AI hook scoring & local caption translation.',
          'Tip: Download Ollama to unlock local AI hook ranking and high-quality caption translation.',
          'Using fast standard scoring — start Ollama anytime for AI-powered hook selection.',
        ];
        const tip = tips[Math.floor(Math.random() * tips.length)] ?? tips[0];
        if (tip) {
          toasts.show(tip, 'info', 5000);
        }
      }
    }

    if (!needsFullRender) return;

    if (state.workspace !== lastWorkspace) {
      if (lastWorkspace === 'analyze') {
        void flushAnalyzeCaptionSettings();
      }
      releaseMediaElements(mainHost);
      if (state.workspace === 'analyze') {
        void client.ollamaStatus()
          .then((st) => {
            store.update({
              ollamaStatus: st.connected ? 'ok' : 'offline',
              ollamaModel: st.model,
            });
          })
          .catch(() => {
            store.update({ ollamaStatus: 'offline', ollamaModel: null });
          });
      }
    }

    lastWorkspace = state.workspace;
    lastVideoPath = state.video?.path ?? null;
    lastThumbPath = state.videoThumbPath;
    lastSettingsJson = settingsJson;
    lastClipsRef = state.clips;
    lastResultsRef = state.results;
    lastActiveKind = activeKind;
    lastAnalysisComplete = analysisComplete;
    lastAnalysisError = state.analysisError;
    lastDlUrl = state.download.url;
    lastAssetStatus = state.assetProvisioning.status;
    lastAssetError = state.assetProvisioning.error;

    if (state.workspace === 'source') {
      renderSourceScreen(mainHost, state, toasts);
    } else if (state.workspace === 'analyze') {
      renderAnalyzeScreen(mainHost, state, toasts);
    } else {
      renderExportScreen(mainHost, state, toasts);
    }
  };

  store.subscribe(render);
  render(store.getState());

  // Prevent Electron from navigating when a file is dropped outside the drop zone
  window.addEventListener('dragover', (e) => {
    e.preventDefault();
  });
  window.addEventListener('drop', (e) => {
    e.preventDefault();
  });

  const handleShortcutAction = (action: string): void => {
    const state = store.getState();
    const maxStep = getMaxReachableStep(state);
    if (action === 'open-video') {
      if (state.activeTask) return;
      if (state.workspace !== 'source') {
        store.setWorkspace('source');
      }
      void client.api().openVideoDialog().then((picked) => {
        if (picked) void probeAndLoadVideo(picked, toasts);
      });
    } else if (action === 'download-from-link') {
      if (state.activeTask) return;
      if (state.workspace !== 'source') {
        store.setWorkspace('source');
      }
      requestAnimationFrame(() => {
        const input = document.getElementById('dl-url-input') as HTMLInputElement | null;
        input?.focus();
        input?.select();
      });
    } else if (action === 'workspace:source') {
      if (maxStep >= 1) store.setWorkspace('source');
    } else if (action === 'workspace:analyze') {
      if (maxStep >= 2) store.setWorkspace('analyze');
    } else if (action === 'workspace:export') {
      if (maxStep >= 3) store.setWorkspace('export');
    }
  };

  window.addEventListener('keydown', (e) => {
    const mod = e.metaKey || e.ctrlKey;
    if (mod && !e.shiftKey && e.key.toLowerCase() === 'o') {
      e.preventDefault();
      handleShortcutAction('open-video');
    } else if (mod && e.shiftKey && e.key.toLowerCase() === 'd') {
      e.preventDefault();
      handleShortcutAction('download-from-link');
    } else if (mod && !e.shiftKey && !e.altKey && (e.key === '1' || e.key === '2' || e.key === '3')) {
      e.preventDefault();
      if (e.key === '1') handleShortcutAction('workspace:source');
      else if (e.key === '2') handleShortcutAction('workspace:analyze');
      else if (e.key === '3') handleShortcutAction('workspace:export');
    } else if (e.key === 'Escape' && store.getState().activeTask && !document.querySelector('.vvc-modal-backdrop')) {
      const kind = store.getState().activeTask?.kind ?? '';
      openConfirmModal({
        title: 'Cancel active task?',
        message: 'A task is currently running. Are you sure you want to cancel it?',
        confirmLabel: 'Cancel task',
        cancelLabel: 'Continue',
        onConfirm: () => {
          if (kind.startsWith('download')) void client.downloadCancel();
          else if (kind === 'export') void client.exportCancel();
          else void client.analysisCancel();
        },
      });
    }
  });

  const api = client.api();

  api.onShortcut((action) => {
    handleShortcutAction(action);
  });

  const syncColdStartBanner = (status: { state: string; hint?: string | null }): void => {
    if (status.state === 'handshaking' && status.hint) {
      coldStartText.textContent = status.hint;
      coldStartBanner.hidden = false;
    } else {
      coldStartBanner.hidden = true;
    }
  };

  api.onBridgeStatus((raw) => {
    if (isBridgeStatus(raw)) {
      const prevTask = store.getState().activeTask;
      if ((raw.state === 'reconnecting' || raw.state === 'failed' || raw.state === 'stopped') && prevTask) {
        store.update({ activeTask: null, statusMessage: 'Task interrupted' });
        toasts.show('Background engine restarted — please try again', 'warn');
      }
      store.setBridgeStatus(raw);
      syncColdStartBanner(raw);
    }
  });

  api.onInitData((raw) => {
    if (isAppInitResult(raw)) {
      store.applyInit(raw);
      const curState = store.getState();
      const hasActiveWork = curState.video !== null || curState.analysis !== null || curState.clips.length > 0;
      if (
        (!raw.tools_ok || raw.assets_ready === false) &&
        curState.assetProvisioning.status !== 'ready' &&
        curState.assetProvisioning.status !== 'completed' &&
        !hasActiveWork
      ) {
        store.update({
          assetProvisioning: {
            status: 'running',
            fraction: 0,
            message: 'Starting first-time setup…',
            error: null,
          },
        });
        void client.assetsEnsure().catch((err) => {
          const formatted = formatError(err, 'assets');
          store.update({
            assetProvisioning: {
              status: 'error',
              fraction: 0,
              message: 'Internet connection needed to finish first-time setup',
              error: `${formatted.userMessage} ${formatted.userHint}`,
            },
          });
        });
      }
    }
  });

  let captionEventsReady = false;
  let pendingCaptionEvents: Record<string, CaptionEventsResult> | undefined;
  const eventsReadyListeners = new Set<() => void>();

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
      } else if (raw.name === 'ollama_status' && raw.payload && typeof raw.payload === 'object') {
        const p = raw.payload as { connected?: unknown; model?: unknown };
        const connected = Boolean(p.connected);
        const model = typeof p.model === 'string' && p.model.trim() ? p.model.trim() : null;
        store.update({ ollamaStatus: connected ? 'ok' : 'offline', ollamaModel: model });
      } else if (raw.name === 'translation_status' && raw.payload && typeof raw.payload === 'object') {
        const p = raw.payload as { engine?: unknown; reason?: unknown };
        if (p.engine === 'none') {
          const reason = typeof p.reason === 'string' ? p.reason : 'nllb_not_installed';
          const msgMap: Record<string, string> = {
            ollama_offline: 'Ollama is offline — keeping original-language captions.',
            nllb_not_installed: 'Translation model not installed — keeping original-language captions.',
            unsupported_language: 'Selected caption language is unsupported for offline translation — keeping original-language captions.',
            translation_failed: 'Offline translation failed — keeping original-language captions.',
          };
          toasts.show(msgMap[reason] ?? 'Translation unavailable — keeping original-language captions.', 'info', 6000);
        }
      } else if (raw.name === 'asset_warning' && raw.payload && typeof raw.payload === 'object') {
        const w = raw.payload as { message?: unknown };
        if (typeof w.message === 'string' && w.message) {
          toasts.show(w.message, 'info', 6000);
        }
      } else if (raw.name === 'script_guard_notice' && raw.payload && typeof raw.payload === 'object') {
        const n = raw.payload as { message?: unknown };
        if (typeof n.message === 'string' && n.message) {
          toasts.show(n.message, 'info', 6000);
        }
      } else if (raw.name === 'preview_ready' && raw.payload && typeof raw.payload === 'object') {
        seedClipPreview(raw.payload as {
          video_path?: string;
          clip_id?: number;
          start?: number;
          end?: number;
          aspect?: string;
          fit?: string;
          speaker_focus?: boolean;
          path?: string;
        });
      } else if (raw.name === 'events_ready' && raw.payload && typeof raw.payload === 'object') {
        const evp = raw.payload as { events_ready?: unknown; caption_events?: Record<string, CaptionEventsResult> };
        if (evp.caption_events && typeof evp.caption_events === 'object') {
          pendingCaptionEvents = evp.caption_events;
        }
        captionEventsReady = evp.events_ready !== false;
        eventsReadyListeners.forEach((cb) => cb());
      }
    } else if (raw.type === 'progress') {
      if (raw.kind === 'analyze' && raw.fraction <= 0.05) {
        captionEventsReady = false;
        pendingCaptionEvents = undefined;
      }
      if (raw.kind === 'assets') {
        const prevFrac = store.getState().assetProvisioning.fraction;
        store.update({
          assetProvisioning: {
            status: 'running',
            fraction: Math.max(prevFrac, raw.fraction),
            message: raw.message || 'Getting things ready…',
            error: null,
          },
        });
      }
      store.update({
        activeTask: {
          kind: raw.kind,
          stage: raw.stage,
          fraction: raw.fraction,
          message: raw.message,
          eta_s: raw.eta_s,
          telemetry: raw.telemetry,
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
        const p = raw.payload as {
          analysis: AnalysisResultSummary;
          clips: ScoredClip[];
          events_ready?: boolean;
          caption_events?: Record<string, CaptionEventsResult>;
        };
        const batch = p.caption_events ?? pendingCaptionEvents;
        const curState = store.getState();
        const videoPath = curState.video?.path ?? '';
        const rawLang = p.analysis?.language || curState.settings?.analysis.language;
        const lang = rawLang === null ? 'auto' : (rawLang || 'en');
        if (batch && videoPath) {
          seedCaptionEvents(videoPath, p.clips, lang, curState.settings?.export, batch);
        }
        if (p.events_ready) {
          captionEventsReady = true;
        }
        store.update({
          activeTask: null,
          analysis: p.analysis,
          clips: p.clips,
          statusMessage: `Found ${plural(p.clips.length, 'clip')}`,
        });
        const minBeat = new Promise<void>((r) => window.setTimeout(r, 600));
        const waitReady = waitForEventsReady(
          () => captionEventsReady,
          (cb) => {
            eventsReadyListeners.add(cb);
            return () => eventsReadyListeners.delete(cb);
          },
          3000,
        );
        void Promise.all([minBeat, waitReady]).then(() => {
          if (store.getState().workspace === 'analyze') {
            if (store.getState().clips.length > 0) {
              store.setWorkspace('export');
            } else {
              toasts.show('No clip-worthy moments were found in this video', 'warn');
              store.setWorkspace('source');
            }
          }
        });
      } else if (raw.kind === 'export' && Array.isArray(raw.payload)) {
        const results = raw.payload as ExportResult[];
        const okCount = results.filter((r) => r.ok && r.mode !== 'skipped').length;
        const skippedCount = results.filter((r) => r.ok && r.mode === 'skipped').length;
        const failedResults = results.filter((r) => !r.ok);
        const failedCount = failedResults.length;
        store.update({
          activeTask: null,
          results,
          statusMessage: `Exported ${okCount} of ${plural(results.length, 'clip')}`,
        });
        const folderName = store.getState().settings?.export.output_dir?.split(/[/\\]/).filter(Boolean).pop();
        const savedLabel = folderName ? `Saved to "${folderName}"` : 'Clips exported';
        if (failedCount > 0) {
          const firstErr = failedResults[0]?.error;
          const summary = okCount > 0
            ? `${okCount} exported, ${failedCount} failed`
            : `Export failed${firstErr ? `: ${firstErr}` : ''}`;
          toasts.show(summary, okCount > 0 ? 'warn' : 'danger');
        } else if (okCount > 0) {
          toasts.show(savedLabel, 'ok');
        } else if (skippedCount > 0) {
          toasts.show('All selected clips were skipped (already exist)', 'info');
        }
      } else if (raw.kind === 'assets') {
        store.update({
          activeTask: null,
          toolsOk: true,
          toolsError: null,
          statusMessage: 'Ready',
          assetProvisioning: {
            status: 'completed',
            fraction: 1,
            message: 'Everything is ready',
            error: null,
          },
        });
      } else {
        store.update({ activeTask: null, statusMessage: 'Ready' });
      }
    } else if (raw.type === 'error') {
      const formatted = formatError(raw, raw.kind);
      if (raw.kind === 'assets') {
        store.update({
          activeTask: null,
          statusMessage: 'Setup paused',
          assetProvisioning: {
            status: 'error',
            fraction: 0,
            message: 'Internet connection needed to finish first-time setup',
            error: `${formatted.userMessage} ${formatted.userHint}`,
          },
        });
        return;
      }
      if (raw.kind === 'analyze') {
        store.update({
          activeTask: null,
          analysisError: `${formatted.userMessage} ${formatted.userHint}`,
          statusMessage: 'Analysis failed',
        });
      } else {
        store.update({ activeTask: null, statusMessage: 'Error' });
      }
      if (raw.kind.startsWith('download')) {
        const curErr = store.getState().download.error;
        store.updateDownload({
          fetchState: 'error',
          progress: null,
          error: curErr ?? {
            code: formatted.code,
            message: formatted.userMessage,
            hint: formatted.userHint,
            action: formatted.retryable ? 'retry' : 'none',
          },
        });
      }
      showError(toasts, raw, { context: raw.kind });
    }
  });

  try {
    const initialStatus = await client.getBridgeStatus();
    store.setBridgeStatus(initialStatus);
    syncColdStartBanner(initialStatus);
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
  }, 1150);
}

void bootstrap();
