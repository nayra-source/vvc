import type { WorkspaceId } from '../api/types';
import type { AppStoreState } from './store';
import { plural } from '../utils/format';

export function selectHardwareBadge(state: AppStoreState): { label: string; kind: 'ok' | 'neutral' | 'danger' | 'warn' } {
  if (!state.toolsOk) {
    return { label: 'Setup Needed', kind: 'danger' };
  }
  const hw = state.hardware;
  if (!hw) {
    return { label: 'Checking system…', kind: 'neutral' };
  }
  if (hw.h264_encoder.hardware) {
    return { label: 'Fast Export · GPU', kind: 'ok' };
  }
  return { label: 'Standard Export · CPU', kind: 'neutral' };
}

export function selectWhisperBadge(state: AppStoreState): { label: string; kind: 'ok' | 'neutral' } {
  const hw = state.hardware;
  if (!hw) {
    return { label: 'Speech AI · Pending', kind: 'neutral' };
  }
  if (hw.cuda_available) {
    return { label: 'Speech AI · GPU', kind: 'ok' };
  }
  return { label: 'Speech AI · CPU', kind: 'neutral' };
}

export function selectWorkspaceStepState(
  state: AppStoreState,
  ws: WorkspaceId,
): { glyph: 'state-lock' | 'state-ready' | 'state-active' | 'state-done'; locked: boolean; tooltip: string } {
  const hasVideo = state.video !== null;
  const hasAnalysis = state.analysis !== null;
  const approvedCount = state.clips.filter((c) => c.approved).length;
  const hasExported = state.results.some((r) => r.ok);

  if (ws === 'source') {
    if (state.workspace === 'source') {
      return { glyph: 'state-active', locked: false, tooltip: 'Select a source video' };
    }
    return hasVideo
      ? { glyph: 'state-done', locked: false, tooltip: 'Video loaded' }
      : { glyph: 'state-ready', locked: false, tooltip: 'Open a video to begin' };
  }

  if (ws === 'analyze') {
    if (!hasVideo) {
      return { glyph: 'state-lock', locked: true, tooltip: 'Open a video first' };
    }
    if (state.workspace === 'analyze') {
      return { glyph: 'state-active', locked: false, tooltip: 'Configure and run AI clip discovery' };
    }
    return hasAnalysis
      ? { glyph: 'state-done', locked: false, tooltip: 'Analysis complete' }
      : { glyph: 'state-ready', locked: false, tooltip: 'Ready to find clips' };
  }

  if (ws === 'review') {
    if (!hasAnalysis) {
      return { glyph: 'state-lock', locked: true, tooltip: 'Analyze a video first' };
    }
    if (state.workspace === 'review') {
      return { glyph: 'state-active', locked: false, tooltip: 'Review and trim candidate clips' };
    }
    return approvedCount > 0
      ? { glyph: 'state-done', locked: false, tooltip: `${plural(approvedCount, 'clip')} approved for export` }
      : { glyph: 'state-ready', locked: false, tooltip: 'Review and approve clips' };
  }

  // export
  if (state.clips.length === 0) {
    return { glyph: 'state-lock', locked: true, tooltip: 'Analyze a video first' };
  }
  if (state.workspace === 'export') {
    return { glyph: 'state-active', locked: false, tooltip: 'Reframe, captions, and batch export' };
  }
  return hasExported
    ? { glyph: 'state-done', locked: false, tooltip: 'Export completed' }
    : { glyph: 'state-ready', locked: false, tooltip: 'Ready to export' };
}

export function selectNeedsRerank(state: AppStoreState): boolean {
  if (!state.analysis || !state.lastRankedParams || !state.settings) {
    return false;
  }
  const a = state.settings.analysis;
  const p = state.lastRankedParams;
  return (
    a.min_duration !== p.min_duration ||
    a.max_duration !== p.max_duration ||
    a.top_n !== p.top_n ||
    a.min_score !== p.min_score
  );
}

export function selectDownloadReady(state: AppStoreState): { canDownload: boolean; disabledReason: string | null } {
  const dl = state.download;
  if (state.activeTask) {
    return { canDownload: false, disabledReason: 'Another background task is running' };
  }
  if (!dl.termsAccepted) {
    return { canDownload: false, disabledReason: 'Accept the first-use notice to download' };
  }
  if (!dl.url.trim() || dl.fetchState === 'error' || !dl.summary) {
    return { canDownload: false, disabledReason: 'Paste and fetch a valid video link first' };
  }
  if (!dl.folder || !dl.folderExists || !dl.folderWritable) {
    return { canDownload: false, disabledReason: 'Choose a writable download folder' };
  }
  if (!dl.fileStem.trim()) {
    return { canDownload: false, disabledReason: 'Enter a valid file name' };
  }
  if (dl.preflight && dl.preflight.enough_space === false) {
    return { canDownload: false, disabledReason: 'Not enough free disk space in the chosen folder' };
  }
  if (dl.formatMode === 'copy' && dl.summary.vfamily && !['h264', 'hevc', 'prores', 'mpeg4', 'mjpeg', 'unknown'].includes(dl.summary.vfamily) && dl.summary.copy_height <= 0) {
    return { canDownload: false, disabledReason: 'Direct copy is not available for this video' };
  }
  return { canDownload: true, disabledReason: null };
}
