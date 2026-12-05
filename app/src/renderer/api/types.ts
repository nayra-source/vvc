export type WorkspaceId = 'source' | 'analyze' | 'review' | 'export';

export type BridgeConnectionState =
  | 'starting'
  | 'handshaking'
  | 'running'
  | 'reconnecting'
  | 'stopped'
  | 'failed';

export interface BridgeStatus {
  state: BridgeConnectionState;
  pid: number | null;
  error: string | null;
  hint?: string | null;
  reconnectAttempt: number;
}

export interface AppDirs {
  config: string;
  cache: string;
  logs: string;
  models: string;
  temp: string;
}

export interface VideoInfo {
  path: string;
  duration: number;
  width: number;
  height: number;
  fps: number;
  video_codec: string;
  audio_codec: string | null;
  has_audio: boolean;
  size_bytes: number;
  bit_rate: number;
  rotation: number;
}

export interface Word {
  text: string;
  start: number;
  end: number;
  prob: number;
}

export interface Segment {
  text: string;
  start: number;
  end: number;
  words: Word[];
}

export interface ScoredClip {
  id: number;
  rank: number;
  start: number;
  end: number;
  final_score: number;
  text_score: number;
  audio_score: number;
  visual_score: number;
  sentiment: number;
  wpm: number;
  boundary_quality: number;
  hook_text: string;
  text: string;
  hook_mode: string;
  approved: boolean;
}

export interface CachedVideoEntry {
  path: string;
  title: string;
  duration: number;
  clip_count: number;
  created_at: number;
}

export interface AnalysisResultSummary {
  video: VideoInfo;
  whisper_model: string;
  language: string;
  language_hint: string | null;
  pipeline_version: number;
  created_at: number;
  counts: {
    words: number;
    spikes: number;
    faces: number;
    cuts: number;
  };
  signals: {
    duration: number;
    speech_intervals: Array<[number, number]>;
    face_track: {
      step_s: number;
      frame_w: number;
      frame_h: number;
      face_backend: string;
      cx: Array<number | null>;
      cy: Array<number | null>;
      w: Array<number | null>;
      h: Array<number | null>;
    };
  };
  transcript_segments: Segment[];
}

export interface ExportResult {
  clip_id: number;
  ok: boolean;
  path: string | null;
  mode: string;
  encoder: string;
  seconds: number;
  error: string | null;
  notes: string[];
}

export interface AnalysisSettings {
  min_duration: number;
  max_duration: number;
  top_n: number;
  min_score: number;
  whisper_model: 'tiny' | 'base' | 'small' | 'medium' | 'large-v3' | string;
  device: 'auto' | 'cpu' | 'cuda' | string;
  language: string | null;
  hindi_caption_style?: 'hinglish' | 'devanagari' | string;
  chinese_script?: 'simplified' | 'traditional' | string;
  auto_model_for_language?: boolean;
  use_llm: boolean;
  ollama_model: string;
  ollama_url: string;
}

export interface CaptionStyle {
  font: string;
  size_ratio: number;
  primary_color: string;
  highlight_color: string;
  outline_color: string;
  outline: number;
  position: 'bottom' | 'middle' | 'top' | string;
  margin_v_ratio: number;
  words_per_line: number;
  uppercase: boolean;
  highlight_active_word: boolean;
}

export interface ExportSettings {
  output_dir: string | null;
  ext: string;
  quality: 0 | 1 | 2 | number;
  fast_copy: boolean;
  aspect: string;
  fit: string;
  face_aware: boolean;
  speaker_focus: boolean;
  captions: boolean;
  caption_style: CaptionStyle;
  use_hw_encoder: boolean;
  name_template: string;
  output_height: number;
}

export interface AppSettings {
  analysis: AnalysisSettings;
  export: ExportSettings;
  ffmpeg_override: string;
  ffprobe_override: string;
  appearance: string;
  last_input_dir: string;
  force_cpu: boolean;
  recent_videos: string[];
  window_geometry: string;
}

export interface HardwareInfoSummary {
  os_name: string;
  arch: string;
  ffmpeg_path: string;
  ffprobe_path: string;
  ffmpeg_version: string;
  encoders: string[];
  has_libx264: boolean;
  has_subtitles_filter: boolean;
  cuda_available: boolean;
  cuda_device_name: string;
  whisper_device: string;
  whisper_compute: string;
  h264_encoder: {
    name: string;
    hardware: boolean;
  };
  notes: string[];
  summary: string;
}

export interface AspectPresetMeta {
  key: string;
  label: string;
  ratio: [number, number] | null;
  hint: string;
}

export interface RequirementItem {
  id: string;
  kind: string;
  model_name: string;
  name: string;
  why: string;
  approx_mb: number;
  source: string;
  installed: boolean;
}

export interface RequirementsPlan {
  asr_engine: string;
  whisper_model: string;
  items: RequirementItem[];
  missing: RequirementItem[];
  total_download_mb: number;
  free_disk_mb: number;
  disk_ok: boolean;
  all_ready: boolean;
  error: string | null;
}

export interface LanguageCatalogItem {
  id: string;
  label: string;
  asr_code: string | null;
  nllb_code: string | null;
  script: string;
  rtl: boolean;
  cjk: boolean;
  post_process: string;
  preview_words: string[];
}

export interface BackendCatalog {
  aspects: AspectPresetMeta[];
  fit_modes: Array<{ key: string; hint: string }>;
  formats: Array<{ ext: string; label: string; desc: string }>;
  quality_levels: string[];
  resolution_presets: Array<{ label: string; height: number }>;
  mode_hints: Record<string, string>;
  languages?: LanguageCatalogItem[];
}

export interface AppInitResult {
  protocol_version: number;
  vvc_version: string;
  dirs: AppDirs;
  settings: AppSettings;
  hardware: HardwareInfoSummary | null;
  tools_ok: boolean;
  assets_ready?: boolean;
  tools_error: string | null;
  catalog: BackendCatalog;
}

export interface ReframePreviewResult {
  out_w: number;
  out_h: number;
  vf_prefix: string;
  face_presence_pct: number | null;
  face_backend: string;
  crop_rect: { x: number; y: number; w: number; h: number };
  face_rect: { x: number; y: number; w: number; h: number } | null;
}

export interface ReframePlanResult {
  out_w: number;
  out_h: number;
  aspect: string;
  fit: string;
  mode: 'crop' | 'bars' | 'blur' | 'original';
  dynamic: boolean;
  keyframes: Array<[number, number, number, number, number]>;
  face_presence_pct: number | null;
  fallback_reason: string | null;
}

export interface CaptionEventWord {
  text: string;
  start: number;
  end: number;
  active: boolean;
}

export interface CaptionEventItem {
  start: number;
  end: number;
  line_index: number;
  words: CaptionEventWord[];
}

export interface CaptionEventsResult {
  out_w: number;
  out_h: number;
  font_family: string;
  rtl?: boolean;
  cjk?: boolean;
  events: CaptionEventItem[];
}

export interface SelfTestItem {
  name: string;
  ok: boolean;
  detail: string;
  fatal: boolean;
}

export interface SelfTestResult {
  ok: boolean;
  items: SelfTestItem[];
  formatted: string;
}

export interface ProgressTelemetry {
  subStage?: string;
  realPercent?: number;
  durationSec?: number;
  sampleRateHz?: number;
  segmentCount?: number;
  peakCount?: number;
  candidateCount?: number;
  keptCount?: number;
  timestampHint?: string;
  clipIndex?: number;
  totalClips?: number;
}

export type BridgeEvent =
  | { type: 'log'; kind: string; task_id?: string; level: string; text: string }
  | {
      type: 'progress';
      kind: string;
      task_id?: string;
      stage: string;
      fraction: number;
      message: string;
      eta_s: number | null;
      telemetry?: ProgressTelemetry;
    }
  | { type: 'item'; kind: string; task_id?: string; name: string; payload: unknown }
  | { type: 'done'; kind: string; task_id?: string; cancelled: boolean; payload: unknown }
  | {
      type: 'error';
      kind: string;
      task_id?: string;
      message: string;
      traceback: string;
      code?: string;
      user_message?: string;
      user_hint?: string;
      retryable?: boolean;
      technical_detail?: string;
    };

export interface ExportNamingPrefs {
  base_name: string;
  add_score_prefix: boolean;
  add_source_stem: boolean;
  advanced_enabled: boolean;
  advanced_template: string;
}

export type ConflictPolicy = 'ask' | 'replace' | 'keep_both' | 'skip';

export interface UiPrefs {
  naming: ExportNamingPrefs;
  conflict_policy: ConflictPolicy;
  last_export_mb_per_s?: number;
  download_source_mode?: 'file' | 'link';
  downloader_terms_accepted?: boolean;
  download_add_resolution?: boolean;
  js_runtime_path?: string;
}

export type DownloadFormatMode = 'auto' | 'prores' | 'copy' | 'original_mkv';
export type DownloadSpeedMode = 'fast' | 'balanced' | 'best';
export type DownloadConflictPolicy = 'replace' | 'keep_both' | 'skip';

export interface StreamInfoSummary {
  url: string;
  video_id: string;
  title: string;
  channel: string;
  site: string;
  live_status: string;
  is_live: boolean;
  is_playlist_url?: boolean;
  duration: number;
  width: number;
  height: number;
  fps: number;
  vcodec_raw: string;
  vfamily: string;
  acodec_raw: string;
  afamily: string;
  has_audio: boolean;
  hdr: boolean;
  size: number;
  size_exact: boolean;
  max_width: number;
  max_height: number;
  copy_width: number;
  copy_height: number;
  copy_family: string;
  cap: number | null;
  available: Array<[number, number]>;
  prediction: { height: number; fps: number; offered: boolean } | null;
  thumbnail_url: string | null;
  thumbnail_path: string | null;
}

export interface DownloadPlanSummary {
  video_action: string;
  audio_action: string;
  est_bytes: number;
  est_seconds: number;
  warnings: string[];
  mode: string;
  ext: string;
}

export interface DownloadPreflightResult {
  ok: boolean;
  target_path?: string;
  filename?: string;
  exists?: boolean;
  size_bytes?: number;
  mtime_ms?: number | null;
  free_bytes?: number;
  estimated_needed_bytes?: number;
  enough_space?: boolean;
  code?: string;
  message?: string;
}

export interface DownloadProgressPayload {
  stage: string;
  fraction: number;
  downloaded_bytes: number;
  total_bytes: number | null;
  speed_bps: number | null;
  eta_s: number | null;
}

export interface DownloadUserError {
  code: string;
  message: string;
  hint: string;
  action: string;
}

export interface DownloadResult {
  ok: boolean;
  skipped: boolean;
  replaced: boolean;
  path: string;
  filename: string;
  size_bytes: number;
  duration: number;
  width: number;
  height: number;
  vcodec: string;
  acodec: string;
  format_mode: string;
  seconds: number;
  notes: string[];
}

export interface DownloadHistoryEntry {
  id: string;
  url: string;
  title: string;
  channel: string;
  site: string;
  duration: number;
  width: number;
  height: number;
  fps: number;
  vcodec: string;
  size_bytes: number;
  path: string;
  thumb: string | null;
  created_at: number;
  missing: boolean;
}

export interface DownloadEngineStatus {
  yt_dlp_version: string;
  source: 'bundled' | 'user-updated' | string;
  ejs_version: string;
  js_runtime: {
    found: boolean;
    name: string | null;
    version: string | null;
    path: string | null;
    source: string | null;
  };
  engine_dir: string;
}

export interface ExportPreflightItem {
  clip_id: number;
  rank: number;
  filename: string;
  path: string;
  exists: boolean;
  size_bytes: number;
  mtime_ms: number;
}

export interface WindowVvcApi {
  bridgeCall: (method: string, params?: Record<string, unknown>) => Promise<unknown>;
  bridgeStatus: () => Promise<unknown>;
  onBridgeStatus: (cb: (status: unknown) => void) => () => void;
  onBridgeEvent: (cb: (event: unknown) => void) => () => void;
  onInitData: (cb: (data: unknown) => void) => () => void;
  onShortcut: (cb: (action: string) => void) => () => void;
  openVideoDialog: () => Promise<string | null>;
  getPathForFile?: (file: File) => string;
  chooseFolderDialog: (initialDir?: string) => Promise<string | null>;
  revealInFolder: (targetPath: string) => Promise<void>;
  trashItem: (targetPath: string) => Promise<boolean>;
  getUiPrefs: () => Promise<Record<string, unknown>>;
  setUiPrefs: (prefs: Record<string, unknown>) => Promise<Record<string, unknown>>;
  openPath: (targetPath: string) => Promise<string>;
  clipboardWrite: (text: string) => Promise<void>;
  clipboardRead: () => Promise<string>;
  appPaths: () => Promise<{
    userData: string;
    logs: string;
    temp: string;
    home: string;
    videos?: string;
    platform: string;
    arch: string;
    isPackaged?: boolean;
  }>;
  windowControl: (action: 'minimize' | 'maximize' | 'close') => Promise<boolean>;
  isWindowMaximized: () => Promise<boolean>;
  diskSpace: (targetDir: string) => Promise<{ exists: boolean; writable: boolean; freeBytes: number }>;
  mkdir: (targetDir: string) => Promise<boolean>;
  getPythonConfig: () => Promise<{ pythonPath: string }>;
  setPythonConfig: (pythonPath: string) => Promise<boolean>;
  testPython: (candidatePath?: string) => Promise<{
    ok: boolean;
    pythonPath: string;
    pythonVersion: string;
    vvcVersion: string;
    error: string | null;
  }>;
  restartBridge: () => Promise<boolean>;
  debugMainErrors?: () => Promise<{ count: number }>;
  signalReady: () => void;
}

export type TranslationUnavailableReason =
  | 'ollama_offline'
  | 'nllb_not_installed'
  | 'unsupported_language'
  | 'translation_failed';

export interface TranslationStatusPayload {
  engine: 'ollama' | 'nllb' | 'mixed' | 'none' | 'source';
  target_lang: string | null;
  reason: TranslationUnavailableReason | null;
}

export interface NllbStatusResult {
  installed: boolean;
  model: string;
  approx_mb: number;
  license: string;
  path: string | null;
}
