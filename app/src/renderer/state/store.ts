import type {
  AnalysisResultSummary,
  AppDirs,
  AppInitResult,
  AppSettings,
  BackendCatalog,
  BridgeStatus,
  CaptionStyle,
  DownloadEngineStatus,
  DownloadFormatMode,
  DownloadHistoryEntry,
  DownloadPlanSummary,
  DownloadPreflightResult,
  DownloadProgressPayload,
  DownloadResult,
  DownloadSpeedMode,
  DownloadUserError,
  ExportResult,
  HardwareInfoSummary,
  ProgressTelemetry,
  ScoredClip,
  StreamInfoSummary,
  UiPrefs,
  VideoInfo,
  WorkspaceId,
} from '../api/types';

export interface DownloadSlice {
  sourceMode: 'file' | 'link';
  termsAccepted: boolean;
  url: string;
  fetchState: 'idle' | 'fetching' | 'ready' | 'error';
  summary: StreamInfoSummary | null;
  cap: number | null;
  formatMode: DownloadFormatMode;
  proresProfile: 2 | 3;
  speed: DownloadSpeedMode;
  plan: DownloadPlanSummary | null;
  folder: string | null;
  folderExists: boolean;
  folderWritable: boolean;
  folderFreeBytes: number | null;
  fileStem: string;
  addResolution: boolean;
  preflight: DownloadPreflightResult | null;
  progress: DownloadProgressPayload | null;
  result: DownloadResult | null;
  error: DownloadUserError | null;
  pendingAnalyzeAfterDownload: boolean;
  history: DownloadHistoryEntry[];
  engineStatus: DownloadEngineStatus | null;
}

export const DEFAULT_DOWNLOAD_SLICE: DownloadSlice = {
  sourceMode: 'file',
  termsAccepted: false,
  url: '',
  fetchState: 'idle',
  summary: null,
  cap: null,
  formatMode: 'auto',
  proresProfile: 3,
  speed: 'fast',
  plan: null,
  folder: null,
  folderExists: false,
  folderWritable: false,
  folderFreeBytes: null,
  fileStem: '',
  addResolution: true,
  preflight: null,
  progress: null,
  result: null,
  error: null,
  pendingAnalyzeAfterDownload: false,
  history: [],
  engineStatus: null,
};

export const DEFAULT_UI_PREFS: UiPrefs = {
  naming: {
    base_name: 'Clip',
    add_score_prefix: false,
    add_source_stem: false,
    advanced_enabled: false,
    advanced_template: 'score_{score}_{stem}_{rank:02d}',
  },
  conflict_policy: 'ask',
};

export interface ExportQueueItem {
  clipId: number;
  rank: number;
  filename: string;
  duration: number;
  status: 'pending' | 'running' | 'done' | 'failed' | 'skipped' | 'deleted';
  encoder: string;
  seconds: number | null;
  error: string | null;
  notes: string[];
  path: string | null;
}

export interface ActiveTaskState {
  kind: string;
  stage: string;
  fraction: number;
  message: string;
  eta_s: number | null;
  telemetry?: ProgressTelemetry | undefined;
}

export interface RankParamsSnapshot {
  min_duration: number;
  max_duration: number;
  top_n: number;
  min_score: number;
}

export interface AppStoreState {
  workspace: WorkspaceId;
  bridgeStatus: BridgeStatus;
  vvcVersion: string;
  dirs: AppDirs | null;
  settings: AppSettings | null;
  hardware: HardwareInfoSummary | null;
  catalog: BackendCatalog | null;
  toolsOk: boolean;
  toolsError: string | null;
  video: VideoInfo | null;
  videoOrigin: { kind: 'file' | 'link'; site?: string; url?: string } | null;
  videoThumbPath: string | null;
  outputDirExists: boolean;
  outputDirWritable: boolean;
  outputFreeBytes: number | null;
  uiPrefs: UiPrefs;
  clipCaptionOverrides: Record<number, { captions: boolean; caption_style: CaptionStyle }>;
  wordEdits: Record<string, string>;
  reviewInspectorTab: 'clip' | 'captions';
  analysis: AnalysisResultSummary | null;
  clips: ScoredClip[];
  removedClips: ScoredClip[];
  results: ExportResult[];
  exportQueue: ExportQueueItem[];
  lastRankedParams: RankParamsSnapshot | null;
  activeTask: ActiveTaskState | null;
  analysisError: string | null;
  statusMessage: string;
  logDrawerOpen: boolean;
  logs: Array<{ level: string; text: string }>;
  cacheBytes: number;
  ollamaStatus: 'untested' | 'ok' | 'offline';
  ollamaModel: string | null;
  assetProvisioning: {
    status: 'idle' | 'running' | 'completed' | 'error' | 'ready';
    fraction: number;
    message: string;
    error: string | null;
  };
  download: DownloadSlice;
}

const initialState: AppStoreState = {
  workspace: 'source',
  bridgeStatus: { state: 'starting', pid: null, error: null, hint: null, reconnectAttempt: 0 },
  vvcVersion: '1.0.0',
  dirs: null,
  settings: null,
  hardware: null,
  catalog: null,
  toolsOk: true,
  toolsError: null,
  video: null,
  videoOrigin: null,
  videoThumbPath: null,
  outputDirExists: false,
  outputDirWritable: false,
  outputFreeBytes: null,
  uiPrefs: structuredClone(DEFAULT_UI_PREFS),
  clipCaptionOverrides: {},
  wordEdits: {},
  reviewInspectorTab: 'clip',
  analysis: null,
  clips: [],
  removedClips: [],
  results: [],
  exportQueue: [],
  lastRankedParams: null,
  activeTask: null,
  analysisError: null,
  statusMessage: 'Starting…',
  logDrawerOpen: false,
  logs: [],
  cacheBytes: 0,
  ollamaStatus: 'untested',
  ollamaModel: null,
  assetProvisioning: {
    status: 'idle',
    fraction: 0,
    message: '',
    error: null,
  },
  download: structuredClone(DEFAULT_DOWNLOAD_SLICE),
};

type Listener = (state: AppStoreState) => void;

class Store {
  private state: AppStoreState = initialState;
  private listeners = new Set<Listener>();

  public getState(): AppStoreState {
    return this.state;
  }

  public subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private emit(): void {
    for (const listener of this.listeners) {
      listener(this.state);
    }
  }

  public update(partial: Partial<AppStoreState>): void {
    this.state = { ...this.state, ...partial };
    this.emit();
  }

  public setBridgeStatus(bridgeStatus: BridgeStatus): void {
    this.update({ bridgeStatus });
  }

  public applyInit(init: AppInitResult): void {
    this.update({
      vvcVersion: init.vvc_version,
      dirs: init.dirs,
      settings: init.settings,
      hardware: init.hardware,
      catalog: init.catalog,
      toolsOk: init.tools_ok,
      toolsError: init.tools_error,
      statusMessage: init.tools_ok ? 'Ready' : 'Tools missing',
    });
  }

  public setWorkspace(workspace: WorkspaceId): void {
    if (this.state.workspace !== workspace) {
      this.update({ workspace });
    }
  }

  public setSettings(settings: AppSettings): void {
    this.update({ settings });
  }

  public setVideo(video: VideoInfo, origin: { kind: 'file' | 'link'; site?: string; url?: string } = { kind: 'file' }): void {
    this.update({
      video,
      videoOrigin: origin,
      videoThumbPath: null,
      analysis: null,
      clips: [],
      removedClips: [],
      results: [],
      lastRankedParams: null,
      analysisError: null,
      statusMessage: `Loaded ${video.path.split(/[/\\]/).pop() ?? video.path}`,
    });
  }

  public resetSessionState(): void {
    this.update({
      workspace: 'source',
      video: null,
      videoOrigin: { kind: 'file' },
      videoThumbPath: null,
      analysis: null,
      clips: [],
      removedClips: [],
      results: [],
      lastRankedParams: null,
      activeTask: null,
      analysisError: null,
      statusMessage: 'Ready',
      cacheBytes: 0,
    });
  }

  public toggleLogDrawer(): void {
    this.update({ logDrawerOpen: !this.state.logDrawerOpen });
  }

  public appendLog(level: string, text: string): void {
    const next = [...this.state.logs, { level, text }];
    if (next.length > 2000) {
      next.shift();
    }
    this.update({ logs: next });
  }

  public updateDownload(partial: Partial<DownloadSlice>): void {
    this.update({ download: { ...this.state.download, ...partial } });
  }
}

export const store = new Store();
