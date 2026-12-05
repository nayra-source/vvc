export type ErrorCode =
  | 'NETWORK_OFFLINE'
  | 'DISK_FULL'
  | 'FILE_NOT_FOUND'
  | 'FILE_UNREADABLE'
  | 'UNSUPPORTED_FORMAT'
  | 'PERMISSION_DENIED'
  | 'DOWNLOAD_FAILED'
  | 'DOWNLOAD_UNAVAILABLE'
  | 'ASSET_DOWNLOAD_FAILED'
  | 'OUT_OF_MEMORY'
  | 'FFMPEG_FAILED'
  | 'EXPORT_FAILED'
  | 'OLLAMA_UNAVAILABLE'
  | 'TRANSLATION_FAILED'
  | 'CANCELLED'
  | 'BACKEND_UNAVAILABLE'
  | 'INVALID_INPUT'
  | 'UNKNOWN';

export interface FormattedError {
  code: ErrorCode;
  userMessage: string;
  userHint: string;
  technicalDetail: string;
  retryable: boolean;
}

const CODE_COPY: Record<ErrorCode, { userMessage: string; userHint: string; retryable: boolean }> = {
  NETWORK_OFFLINE: {
    userMessage: "We couldn't reach the internet.",
    userHint: 'Please check your connection and try again.',
    retryable: true,
  },
  DISK_FULL: {
    userMessage: 'Your disk is almost full.',
    userHint: 'Free up some space and try again.',
    retryable: true,
  },
  FILE_NOT_FOUND: {
    userMessage: "We couldn't find that file.",
    userHint: "Check that the file still exists and wasn't moved, then try again.",
    retryable: true,
  },
  FILE_UNREADABLE: {
    userMessage: "This file couldn't be read.",
    userHint: "Make sure the file isn't corrupted or in use by another app, then try again.",
    retryable: true,
  },
  UNSUPPORTED_FORMAT: {
    userMessage: "This video file couldn't be opened.",
    userHint: 'Try a different file or convert it to MP4.',
    retryable: false,
  },
  PERMISSION_DENIED: {
    userMessage: 'Permission was denied to access this file or folder.',
    userHint: 'Choose a folder you have permission to write to, or check your system privacy settings.',
    retryable: true,
  },
  DOWNLOAD_FAILED: {
    userMessage: "The video download didn't finish.",
    userHint: 'Check the link and your internet connection, then try again.',
    retryable: true,
  },
  DOWNLOAD_UNAVAILABLE: {
    userMessage: "This video isn't available to download.",
    userHint: 'Make sure the video is public and the link is still active.',
    retryable: false,
  },
  ASSET_DOWNLOAD_FAILED: {
    userMessage: "A required component couldn't be downloaded.",
    userHint: 'Check your internet connection and click Retry to finish setup.',
    retryable: true,
  },
  OUT_OF_MEMORY: {
    userMessage: 'Your computer ran low on memory while processing.',
    userHint: 'Close other heavy apps or choose a smaller Whisper model in Creating, then try again.',
    retryable: true,
  },
  FFMPEG_FAILED: {
    userMessage: 'Video processing ran into a snag.',
    userHint: 'Try exporting again or check that the source video plays normally.',
    retryable: true,
  },
  EXPORT_FAILED: {
    userMessage: "Your clip couldn't be exported.",
    userHint: 'Check that the destination folder has space and try exporting again.',
    retryable: true,
  },
  OLLAMA_UNAVAILABLE: {
    userMessage: "Ollama isn't responding on this computer.",
    userHint: 'Start Ollama if you want local AI scoring, or continue without it.',
    retryable: true,
  },
  TRANSLATION_FAILED: {
    userMessage: "Caption translation couldn't be completed.",
    userHint: 'Keeping your original-language captions instead. You can still export normally.',
    retryable: true,
  },
  CANCELLED: {
    userMessage: 'This task was cancelled.',
    userHint: "You can start again whenever you're ready.",
    retryable: true,
  },
  BACKEND_UNAVAILABLE: {
    userMessage: "The background engine isn't responding right now.",
    userHint: 'Please try again. If this keeps happening, restart the app.',
    retryable: true,
  },
  INVALID_INPUT: {
    userMessage: "Something in that request wasn't valid.",
    userHint: 'Check your selection or link and try again.',
    retryable: false,
  },
  UNKNOWN: {
    userMessage: 'Something went wrong on our side. Your video and clips are safe.',
    userHint: 'Please try again.',
    retryable: true,
  },
};

export function isKnownErrorCode(value: unknown): value is ErrorCode {
  return typeof value === 'string' && value in CODE_COPY;
}

export function copyForCode(code: ErrorCode): { userMessage: string; userHint: string; retryable: boolean } {
  return CODE_COPY[code] ?? CODE_COPY.UNKNOWN;
}

function stripIpcWrapper(raw: string): string {
  return raw
    .replace(/^Error invoking remote method '[^']+':\s*/i, '')
    .replace(/^Error:\s*/i, '')
    .trim();
}

export function formatError(err: unknown, context?: string): FormattedError {
  if (err && typeof err === 'object') {
    const obj = err as Record<string, unknown>;
    if (isKnownErrorCode(obj.code)) {
      const defaults = copyForCode(obj.code);
      return {
        code: obj.code,
        userMessage: typeof obj.user_message === 'string' && obj.user_message ? obj.user_message : defaults.userMessage,
        userHint: typeof obj.user_hint === 'string' && obj.user_hint ? obj.user_hint : defaults.userHint,
        technicalDetail:
          typeof obj.technical_detail === 'string' && obj.technical_detail
            ? obj.technical_detail
            : typeof obj.message === 'string'
              ? obj.message
              : obj.code,
        retryable: typeof obj.retryable === 'boolean' ? obj.retryable : defaults.retryable,
      };
    }
  }

  const rawText = err instanceof Error ? err.message : typeof err === 'string' ? err : String(err ?? '');
  const markerIdx = rawText.indexOf('VVC_ERR:');
  if (markerIdx !== -1) {
    try {
      const parsed = JSON.parse(rawText.slice(markerIdx + 'VVC_ERR:'.length)) as Record<string, unknown>;
      if (isKnownErrorCode(parsed.code)) {
        const defaults = copyForCode(parsed.code);
        return {
          code: parsed.code,
          userMessage:
            typeof parsed.user_message === 'string' && parsed.user_message ? parsed.user_message : defaults.userMessage,
          userHint: typeof parsed.user_hint === 'string' && parsed.user_hint ? parsed.user_hint : defaults.userHint,
          technicalDetail:
            typeof parsed.technical_detail === 'string' && parsed.technical_detail
              ? parsed.technical_detail
              : rawText,
          retryable: typeof parsed.retryable === 'boolean' ? parsed.retryable : defaults.retryable,
        };
      }
    } catch {
      // Fall through to pattern mapping
    }
  }

  const cleaned = stripIpcWrapper(rawText);
  const lower = cleaned.toLowerCase();

  const pick = (code: ErrorCode): FormattedError => {
    const d = copyForCode(code);
    return {
      code,
      userMessage: d.userMessage,
      userHint: d.userHint,
      technicalDetail: cleaned || 'Unknown error',
      retryable: d.retryable,
    };
  };

  if (lower.includes('rpc timeout') || lower.includes('bridgeunavailable') || lower.includes('not connected')) {
    return pick('BACKEND_UNAVAILABLE');
  }
  if (lower.includes('enospc') || lower.includes('no space') || lower.includes('disk full')) {
    return pick('DISK_FULL');
  }
  if (lower.includes('eacces') || lower.includes('eperm') || lower.includes('permission denied')) {
    return pick('PERMISSION_DENIED');
  }
  if (lower.includes('enoent') || lower.includes('no such file') || lower.includes('file not found')) {
    return pick('FILE_NOT_FOUND');
  }
  if (
    lower.includes('offline') ||
    lower.includes('no internet') ||
    lower.includes('econnrefused') ||
    lower.includes('etimedout') ||
    lower.includes('timed out') ||
    lower.includes('network')
  ) {
    return pick(context === 'assets' ? 'ASSET_DOWNLOAD_FAILED' : 'NETWORK_OFFLINE');
  }
  if (
    lower.includes('unsupported') ||
    lower.includes('moov atom') ||
    lower.includes('invalid data') ||
    lower.includes('could not probe') ||
    lower.includes('no video stream')
  ) {
    return pick('UNSUPPORTED_FORMAT');
  }
  if (lower.includes('out of memory')) {
    return pick('OUT_OF_MEMORY');
  }
  if (lower.includes('ffmpeg') || lower.includes('ffprobe') || lower.includes('libass')) {
    return pick('FFMPEG_FAILED');
  }
  if (context === 'download') {
    return pick('DOWNLOAD_FAILED');
  }
  if (context === 'export') {
    return pick('EXPORT_FAILED');
  }
  if (context === 'assets') {
    return pick('ASSET_DOWNLOAD_FAILED');
  }
  return pick('UNKNOWN');
}

export function buildCopyDetailsText(
  formatted: FormattedError,
  meta?: { version?: string; platform?: string; arch?: string },
): string {
  const lines = [
    `Code: ${formatted.code}`,
    `Message: ${formatted.userMessage} ${formatted.userHint}`.trim(),
  ];
  if (meta?.version) lines.push(`App version: ${meta.version}`);
  if (meta?.platform) lines.push(`OS: ${meta.platform}${meta.arch ? ` (${meta.arch})` : ''}`);
  if (formatted.technicalDetail) lines.push(`Technical details: ${formatted.technicalDetail}`);
  return lines.join('\n');
}
