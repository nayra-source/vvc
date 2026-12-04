import type {
  AnalysisResultSummary,
  AppInitResult,
  AppSettings,
  BridgeEvent,
  BridgeStatus,
  CachedVideoEntry,
  CaptionEventsResult,
  CaptionStyle,
  DownloadEngineStatus,
  DownloadFormatMode,
  DownloadHistoryEntry,
  DownloadPlanSummary,
  DownloadPreflightResult,
  DownloadResult,
  DownloadSpeedMode,
  DownloadUserError,
  ExportNamingPrefs,
  ExportPreflightItem,
  ExportSettings,
  ReframePlanResult,
  ReframePreviewResult,
  RequirementsPlan,
  ScoredClip,
  SelfTestResult,
  StreamInfoSummary,
  VideoInfo,
  WindowVvcApi,
} from './types';

function getBridgeApi(): WindowVvcApi {
  const win = window as unknown as { vvc?: WindowVvcApi };
  if (!win.vvc) {
    throw new Error('window.vvc preload bridge is unavailable.');
  }
  return win.vvc;
}

function isRecord(val: unknown): val is Record<string, unknown> {
  return typeof val === 'object' && val !== null;
}

export function isBridgeStatus(val: unknown): val is BridgeStatus {
  if (!isRecord(val)) {
    return false;
  }
  return (
    (val.state === 'starting' ||
      val.state === 'handshaking' ||
      val.state === 'running' ||
      val.state === 'reconnecting' ||
      val.state === 'stopped' ||
      val.state === 'failed') &&
    (typeof val.pid === 'number' || val.pid === null)
  );
}

export function isAppInitResult(val: unknown): val is AppInitResult {
  if (!isRecord(val)) {
    return false;
  }
  return (
    typeof val.protocol_version === 'number' &&
    typeof val.vvc_version === 'string' &&
    isRecord(val.dirs) &&
    isRecord(val.settings) &&
    typeof val.tools_ok === 'boolean'
  );
}

export function isBridgeEvent(val: unknown): val is BridgeEvent {
  if (!isRecord(val)) {
    return false;
  }
  return typeof val.type === 'string' && typeof val.kind === 'string';
}

export function isStreamInfoSummary(val: unknown): val is StreamInfoSummary {
  return isRecord(val) && typeof val.url === 'string' && typeof val.title === 'string' && Array.isArray(val.available);
}

export function isDownloadPlanSummary(val: unknown): val is DownloadPlanSummary {
  return isRecord(val) && typeof val.video_action === 'string' && typeof val.audio_action === 'string' && typeof val.ext === 'string';
}

export function isDownloadResult(val: unknown): val is DownloadResult {
  return isRecord(val) && typeof val.ok === 'boolean' && typeof val.path === 'string' && typeof val.filename === 'string';
}

export function isDownloadUserError(val: unknown): val is DownloadUserError {
  return isRecord(val) && typeof val.code === 'string' && typeof val.message === 'string';
}

export function isDownloadEngineStatus(val: unknown): val is DownloadEngineStatus {
  return isRecord(val) && typeof val.yt_dlp_version === 'string' && isRecord(val.js_runtime);
}

export function toMediaUrl(filePath: string): string {
  const normalized = filePath.replaceAll('\\', '/');
  const prefixed = normalized.startsWith('/') ? normalized : `/${normalized}`;
  return `vvc-media://local${encodeURI(prefixed)}`;
}

export const client = {
  api: (): WindowVvcApi => getBridgeApi(),

  async getBridgeStatus(): Promise<BridgeStatus> {
    const raw = await getBridgeApi().bridgeStatus();
    if (!isBridgeStatus(raw)) {
      throw new Error('Invalid bridge status payload');
    }
    return raw;
  },

  async init(): Promise<AppInitResult> {
    const raw = await getBridgeApi().bridgeCall('app.init', { protocol_version: 1 });
    if (!isAppInitResult(raw)) {
      throw new Error('Invalid app.init payload');
    }
    return raw;
  },

  async getSettings(): Promise<AppSettings> {
    const raw = await getBridgeApi().bridgeCall('settings.get');
    if (!isRecord(raw)) {
      throw new Error('Invalid settings.get payload');
    }
    return raw as unknown as AppSettings;
  },

  async setSettings(settings: AppSettings): Promise<AppSettings> {
    const raw = await getBridgeApi().bridgeCall('settings.set', { settings });
    if (!isRecord(raw)) {
      throw new Error('Invalid settings.set payload');
    }
    return raw as unknown as AppSettings;
  },

  async runSelfTest(): Promise<SelfTestResult> {
    const raw = await getBridgeApi().bridgeCall('selftest.run');
    if (!isRecord(raw) || typeof raw.ok !== 'boolean' || !Array.isArray(raw.items)) {
      throw new Error('Invalid selftest.run payload');
    }
    return raw as unknown as SelfTestResult;
  },

  async videoProbe(path: string): Promise<VideoInfo> {
    const raw = await getBridgeApi().bridgeCall('video.probe', { path });
    if (!isRecord(raw) || typeof raw.path !== 'string') {
      throw new Error('Invalid video.probe payload');
    }
    return raw as unknown as VideoInfo;
  },

  async analysisStart(path: string, force = false): Promise<{ task_id: string }> {
    const raw = await getBridgeApi().bridgeCall('analysis.start', { path, force });
    if (!isRecord(raw) || typeof raw.task_id !== 'string') {
      throw new Error('Invalid analysis.start payload');
    }
    return raw as { task_id: string };
  },

  async analysisIsCached(path: string): Promise<boolean> {
    try {
      const raw = await getBridgeApi().bridgeCall('analysis.is_cached', { path });
      return isRecord(raw) && raw.cached === true;
    } catch {
      return false;
    }
  },

  async analysisListCached(): Promise<CachedVideoEntry[]> {
    try {
      const raw = await getBridgeApi().bridgeCall('analysis.list_cached');
      if (!isRecord(raw) || !Array.isArray(raw.items)) {
        return [];
      }
      return raw.items as CachedVideoEntry[];
    } catch {
      return [];
    }
  },

  async analysisLoadCached(path: string): Promise<{
    video: VideoInfo;
    analysis: AnalysisResultSummary;
    clips: ScoredClip[];
  }> {
    const raw = await getBridgeApi().bridgeCall('analysis.load_cached', { path });
    if (!isRecord(raw) || !isRecord(raw.video) || !isRecord(raw.analysis) || !Array.isArray(raw.clips)) {
      throw new Error('Could not load cached analysis');
    }
    return raw as unknown as {
      video: VideoInfo;
      analysis: AnalysisResultSummary;
      clips: ScoredClip[];
    };
  },

  async analysisRank(): Promise<{ task_id: string }> {
    const raw = await getBridgeApi().bridgeCall('analysis.rank');
    if (!isRecord(raw) || typeof raw.task_id !== 'string') {
      throw new Error('Invalid analysis.rank payload');
    }
    return raw as { task_id: string };
  },

  async analysisCancel(): Promise<{ cancelled: boolean }> {
    const raw = await getBridgeApi().bridgeCall('analysis.cancel');
    if (!isRecord(raw) || typeof raw.cancelled !== 'boolean') {
      throw new Error('Invalid analysis.cancel payload');
    }
    return raw as { cancelled: boolean };
  },

  async cacheInfo(): Promise<{ size_bytes: number }> {
    const raw = await getBridgeApi().bridgeCall('cache.info');
    if (!isRecord(raw) || typeof raw.size_bytes !== 'number') {
      throw new Error('Invalid cache.info payload');
    }
    return raw as { size_bytes: number };
  },

  async cacheClear(): Promise<{ removed: number; size_bytes: number }> {
    const raw = await getBridgeApi().bridgeCall('cache.clear');
    if (!isRecord(raw) || typeof raw.removed !== 'number') {
      throw new Error('Invalid cache.clear payload');
    }
    return raw as { removed: number; size_bytes: number };
  },

  async cacheDeleteVideo(path: string): Promise<{ removed: number; size_bytes: number }> {
    const raw = await getBridgeApi().bridgeCall('cache.delete_video', { path });
    if (!isRecord(raw) || typeof raw.removed !== 'number') {
      throw new Error('Invalid cache.delete_video payload');
    }
    return raw as { removed: number; size_bytes: number };
  },

  async ollamaTest(url: string, model: string): Promise<{ available: boolean }> {
    const raw = await getBridgeApi().bridgeCall('ollama.test', { url, model });
    if (!isRecord(raw) || typeof raw.available !== 'boolean') {
      throw new Error('Invalid ollama.test payload');
    }
    return raw as { available: boolean };
  },

  async thumbsGet(path: string, timestamps: number[], maxWidth = 240): Promise<Array<{ t: number; path: string }>> {
    const raw = await getBridgeApi().bridgeCall('thumbs.get', { path, timestamps, max_width: maxWidth });
    if (!isRecord(raw) || !Array.isArray(raw.thumbs)) {
      return [];
    }
    return raw.thumbs as Array<{ t: number; path: string }>;
  },

  async clipsUpdate(clips: ScoredClip[]): Promise<void> {
    await getBridgeApi().bridgeCall('clips.update', { clips });
  },

  async reframePreview(params: {
    aspect: string;
    fit: string;
    face_aware: boolean;
    output_height: number;
    t0: number;
    t1: number;
    t?: number;
  }): Promise<ReframePreviewResult> {
    const raw = await getBridgeApi().bridgeCall('reframe.preview', params);
    if (!isRecord(raw) || typeof raw.out_w !== 'number') {
      throw new Error('Invalid reframe.preview payload');
    }
    return raw as unknown as ReframePreviewResult;
  },

  async thumbsGetRanges(
    path: string,
    ranges: Array<[number, number]>,
    maxWidth = 160,
  ): Promise<Array<{ t: number; path: string }>> {
    const raw = await getBridgeApi().bridgeCall('thumbs.get', { path, ranges, max_width: maxWidth });
    if (!isRecord(raw) || !Array.isArray(raw.thumbs)) {
      return [];
    }
    return raw.thumbs as Array<{ t: number; path: string }>;
  },

  async clipsRemove(clipIds: number[]): Promise<{ clips: ScoredClip[]; removed_clips: ScoredClip[] }> {
    const raw = await getBridgeApi().bridgeCall('clips.remove', { clip_ids: clipIds });
    if (!isRecord(raw) || !Array.isArray(raw.clips)) {
      throw new Error('Invalid clips.remove payload');
    }
    return {
      clips: raw.clips as ScoredClip[],
      removed_clips: Array.isArray(raw.removed_clips) ? (raw.removed_clips as ScoredClip[]) : [],
    };
  },

  async clipsRestore(clipIds: number[]): Promise<{ clips: ScoredClip[]; removed_clips: ScoredClip[] }> {
    const raw = await getBridgeApi().bridgeCall('clips.restore', { clip_ids: clipIds });
    if (!isRecord(raw) || !Array.isArray(raw.clips)) {
      throw new Error('Invalid clips.restore payload');
    }
    return {
      clips: raw.clips as ScoredClip[],
      removed_clips: Array.isArray(raw.removed_clips) ? (raw.removed_clips as ScoredClip[]) : [],
    };
  },

  async reframePlan(params: {
    clip_id?: number;
    t0?: number;
    t1?: number;
    aspect: string;
    fit: string;
    face_aware: boolean;
    output_height: number;
  }): Promise<ReframePlanResult> {
    const raw = await getBridgeApi().bridgeCall('reframe.plan', params);
    if (!isRecord(raw) || typeof raw.out_w !== 'number') {
      throw new Error('Invalid reframe.plan payload');
    }
    return raw as unknown as ReframePlanResult;
  },

  async previewClip(path: string, start: number, end: number, maxHeight = 480): Promise<{ path: string }> {
    const raw = await getBridgeApi().bridgeCall('preview.clip', { path, start, end, max_height: maxHeight });
    if (!isRecord(raw) || typeof raw.path !== 'string') {
      throw new Error('Invalid preview.clip payload');
    }
    return raw as { path: string };
  },

  async previewPlayExternal(path: string, start: number, end: number): Promise<void> {
    await getBridgeApi().bridgeCall('preview.play_external', { path, start, end });
  },

  async assetsEnsure(opts?: { whisper_model?: string; include_deno?: boolean }): Promise<{ task_id: string }> {
    const raw = await getBridgeApi().bridgeCall('assets.ensure', opts ?? {});
    if (!isRecord(raw) || typeof raw.task_id !== 'string') {
      throw new Error('Invalid assets.ensure payload');
    }
    return raw as { task_id: string };
  },

  async requirementsCheck(opts?: { language?: string | null }): Promise<RequirementsPlan> {
    const raw = await getBridgeApi().bridgeCall('requirements.check', opts ?? {});
    if (!isRecord(raw) || typeof raw.all_ready !== 'boolean') {
      throw new Error('Invalid requirements.check payload');
    }
    return raw as unknown as RequirementsPlan;
  },

  async requirementsEnsure(opts?: { language?: string | null }): Promise<{ task_id?: string; started: boolean; all_ready: boolean; plan: RequirementsPlan }> {
    const raw = await getBridgeApi().bridgeCall('requirements.ensure', opts ?? {});
    if (!isRecord(raw) || typeof raw.started !== 'boolean') {
      throw new Error('Invalid requirements.ensure payload');
    }
    return raw as unknown as { task_id?: string; started: boolean; all_ready: boolean; plan: RequirementsPlan };
  },

  async frameGet(params: {
    path: string;
    t: number;
    max_width?: number;
    vf_prefix?: string;
  }): Promise<{ data_url: string; width: number; height: number }> {
    const raw = await getBridgeApi().bridgeCall('frame.get', params);
    if (!isRecord(raw) || typeof raw.data_url !== 'string') {
      return { data_url: '', width: 0, height: 0 };
    }
    return raw as { data_url: string; width: number; height: number };
  },

  async exportPreflight(
    settings: ExportSettings,
    naming?: ExportNamingPrefs,
    clipIds?: number[],
  ): Promise<{ items: ExportPreflightItem[] }> {
    const raw = await getBridgeApi().bridgeCall('export.preflight', {
      settings,
      naming,
      clip_ids: clipIds,
    });
    if (!isRecord(raw) || !Array.isArray(raw.items)) {
      return { items: [] };
    }
    return { items: raw.items as ExportPreflightItem[] };
  },

  async captionsEvents(params: {
    clip_id?: number;
    t0?: number;
    t1?: number;
    aspect: string;
    fit: string;
    output_height: number;
    style: CaptionStyle;
    word_edits?: Record<string, string>;
  }): Promise<CaptionEventsResult> {
    const raw = await getBridgeApi().bridgeCall('captions.events', params);
    if (!isRecord(raw) || !Array.isArray(raw.events)) {
      return { out_w: 0, out_h: 0, font_family: 'Helvetica Neue', events: [] };
    }
    return raw as unknown as CaptionEventsResult;
  },

  async captionsExactFrame(params: {
    clip_id?: number;
    t0?: number;
    t1?: number;
    t: number;
    aspect: string;
    fit: string;
    face_aware: boolean;
    output_height: number;
    captions: boolean;
    style: CaptionStyle;
    word_edits?: Record<string, string>;
  }): Promise<{ data_url: string; width: number; height: number }> {
    const raw = await getBridgeApi().bridgeCall('captions.exact_frame', params);
    if (!isRecord(raw) || typeof raw.data_url !== 'string') {
      return { data_url: '', width: 0, height: 0 };
    }
    return raw as { data_url: string; width: number; height: number };
  },

  async ollamaStatus(): Promise<{ connected: boolean; model: string | null }> {
    const raw = await getBridgeApi().bridgeCall('ollama.status', {});
    if (!isRecord(raw)) {
      return { connected: false, model: null };
    }
    const connected = Boolean(raw.connected);
    const model = typeof raw.model === 'string' && raw.model.trim() ? raw.model.trim() : null;
    return { connected, model };
  },

  async nllbStatus(): Promise<{ installed: boolean; model: string; approx_mb: number; license: string; path: string | null }> {
    const raw = await getBridgeApi().bridgeCall('nllb.status', {});
    if (!isRecord(raw)) {
      return { installed: false, model: 'nllb-200-distilled-600M', approx_mb: 650, license: 'CC-BY-NC-4.0', path: null };
    }
    return {
      installed: Boolean(raw.installed),
      model: typeof raw.model === 'string' ? raw.model : 'nllb-200-distilled-600M',
      approx_mb: typeof raw.approx_mb === 'number' ? raw.approx_mb : 650,
      license: typeof raw.license === 'string' ? raw.license : 'CC-BY-NC-4.0',
      path: typeof raw.path === 'string' ? raw.path : null,
    };
  },

  async nllbDownload(): Promise<{ task_id?: string; installed: boolean; started: boolean }> {
    const raw = await getBridgeApi().bridgeCall('nllb.download', {});
    if (!isRecord(raw)) {
      return { installed: false, started: false };
    }
    return {
      ...(typeof raw.task_id === 'string' ? { task_id: raw.task_id } : {}),
      installed: Boolean(raw.installed),
      started: Boolean(raw.started),
    };
  },

  async captionsRetranscribe(language: string | null): Promise<{ language: string; updated: boolean; clips?: ScoredClip[] }> {
    const raw = await getBridgeApi().bridgeCall('captions.retranscribe', { language });
    if (!isRecord(raw)) {
      return { language: language ?? 'auto', updated: false };
    }
    return {
      language: typeof raw.language === 'string' ? raw.language : (language ?? 'auto'),
      updated: Boolean(raw.updated),
      ...(Array.isArray(raw.clips) ? { clips: raw.clips as ScoredClip[] } : {}),
    };
  },

  async exportStart(
    settings: ExportSettings,
    opts?: {
      naming?: ExportNamingPrefs;
      conflict_mode?: string;
      clip_caption_overrides?: Record<string, { captions: boolean; caption_style: CaptionStyle }>;
      word_edits?: Record<string, string>;
    },
  ): Promise<{ task_id: string }> {
    const raw = await getBridgeApi().bridgeCall('export.start', {
      settings,
      naming: opts?.naming,
      conflict_mode: opts?.conflict_mode,
      clip_caption_overrides: opts?.clip_caption_overrides,
      word_edits: opts?.word_edits,
    });
    if (!isRecord(raw) || typeof raw.task_id !== 'string') {
      throw new Error('Invalid export.start payload');
    }
    return raw as { task_id: string };
  },

  async exportCancel(): Promise<{ cancelled: boolean }> {
    const raw = await getBridgeApi().bridgeCall('export.cancel');
    if (!isRecord(raw) || typeof raw.cancelled !== 'boolean') {
      return { cancelled: false };
    }
    return raw as { cancelled: boolean };
  },

  async reportOpen(outputDir?: string): Promise<{ csv_path: string | null; json_path: string | null }> {
    const raw = await getBridgeApi().bridgeCall('report.open', outputDir ? { output_dir: outputDir } : {});
    if (!isRecord(raw)) {
      return { csv_path: null, json_path: null };
    }
    return raw as { csv_path: string | null; json_path: string | null };
  },

  async downloadFetch(url: string, cap?: number | null): Promise<{ task_id: string }> {
    const raw = await getBridgeApi().bridgeCall('download.fetch', { url, cap: cap ?? null });
    if (!isRecord(raw) || typeof raw.task_id !== 'string') {
      throw new Error('Invalid download.fetch payload');
    }
    return raw as { task_id: string };
  },

  async downloadReselect(params: {
    url?: string;
    cap: number | null;
    mode: DownloadFormatMode;
    profile?: 2 | 3;
    speed?: DownloadSpeedMode;
  }): Promise<{ info: StreamInfoSummary; plan: DownloadPlanSummary }> {
    const raw = await getBridgeApi().bridgeCall('download.reselect', params);
    if (!isRecord(raw) || !isStreamInfoSummary(raw.info) || !isDownloadPlanSummary(raw.plan)) {
      throw new Error('Invalid download.reselect payload');
    }
    return { info: raw.info, plan: raw.plan };
  },

  async downloadPreflight(params: {
    url: string;
    folder: string;
    stem?: string;
    mode: DownloadFormatMode;
    cap: number | null;
    add_height_to_name: boolean;
  }): Promise<DownloadPreflightResult> {
    const raw = await getBridgeApi().bridgeCall('download.preflight', params);
    if (!isRecord(raw) || typeof raw.ok !== 'boolean') {
      throw new Error('Invalid download.preflight payload');
    }
    return raw as unknown as DownloadPreflightResult;
  },

  async downloadStart(params: {
    url: string;
    folder: string;
    file_stem?: string;
    mode: DownloadFormatMode;
    profile: 2 | 3;
    cap: number | null;
    speed: DownloadSpeedMode;
    conflict_policy: 'replace' | 'keep_both' | 'skip';
    add_height_to_name: boolean;
  }): Promise<{ task_id: string }> {
    const raw = await getBridgeApi().bridgeCall('download.start', params);
    if (!isRecord(raw) || typeof raw.task_id !== 'string') {
      throw new Error('Invalid download.start payload');
    }
    return raw as { task_id: string };
  },

  async downloadCancel(): Promise<{ cancelled: boolean }> {
    const raw = await getBridgeApi().bridgeCall('download.cancel');
    if (!isRecord(raw) || typeof raw.cancelled !== 'boolean') {
      return { cancelled: false };
    }
    return raw as { cancelled: boolean };
  },

  async downloadThumb(url: string): Promise<string | null> {
    const raw = await getBridgeApi().bridgeCall('download.thumb', { url });
    if (!isRecord(raw) || typeof raw.path !== 'string') {
      return null;
    }
    return raw.path;
  },

  async downloadHistoryList(): Promise<DownloadHistoryEntry[]> {
    const raw = await getBridgeApi().bridgeCall('download.history.list');
    if (!isRecord(raw) || !Array.isArray(raw.entries)) return [];
    return raw.entries as DownloadHistoryEntry[];
  },

  async downloadHistoryVerify(): Promise<DownloadHistoryEntry[]> {
    const raw = await getBridgeApi().bridgeCall('download.history.verify');
    if (!isRecord(raw) || !Array.isArray(raw.entries)) return [];
    return raw.entries as DownloadHistoryEntry[];
  },

  async downloadHistoryRemove(id: string): Promise<void> {
    await getBridgeApi().bridgeCall('download.history.remove', { id });
  },

  async downloadHistoryClear(): Promise<void> {
    await getBridgeApi().bridgeCall('download.history.clear');
  },

  async downloadEngineStatus(jsRuntimePath?: string): Promise<DownloadEngineStatus> {
    const raw = await getBridgeApi().bridgeCall('download.engine.status', jsRuntimePath ? { js_runtime_path: jsRuntimePath } : {});
    if (!isDownloadEngineStatus(raw)) {
      throw new Error('Invalid download.engine.status payload');
    }
    return raw;
  },

  async downloadEngineCheckUpdate(pypiBaseUrl?: string): Promise<{ current_version: string; latest_version: string | null; update_available: boolean; error?: string }> {
    const raw = await getBridgeApi().bridgeCall('download.engine.check_update', pypiBaseUrl ? { pypi_base_url: pypiBaseUrl } : {});
    if (!isRecord(raw) || typeof raw.current_version !== 'string') {
      throw new Error('Invalid download.engine.check_update payload');
    }
    return raw as { current_version: string; latest_version: string | null; update_available: boolean; error?: string };
  },

  async downloadEngineUpdate(pypiBaseUrl?: string): Promise<{ ok: boolean; version: string; message: string }> {
    const raw = await getBridgeApi().bridgeCall('download.engine.update', pypiBaseUrl ? { pypi_base_url: pypiBaseUrl } : {});
    if (!isRecord(raw) || typeof raw.ok !== 'boolean') {
      throw new Error('Invalid download.engine.update payload');
    }
    return raw as { ok: boolean; version: string; message: string };
  },

  async downloadEngineRevert(): Promise<{ ok: boolean; version: string }> {
    const raw = await getBridgeApi().bridgeCall('download.engine.revert');
    if (!isRecord(raw) || typeof raw.ok !== 'boolean') {
      throw new Error('Invalid download.engine.revert payload');
    }
    return raw as { ok: boolean; version: string };
  },

  async downloadEngineRestart(): Promise<{ ok: boolean; restart_required: boolean }> {
    const raw = await getBridgeApi().bridgeCall('download.engine.restart');
    if (!isRecord(raw)) return { ok: false, restart_required: false };
    return raw as { ok: boolean; restart_required: boolean };
  },
};
