import type { CaptionEventsResult, CaptionStyle, ExportSettings, ScoredClip } from '../api/types';

export interface CaptionCacheKeyParams {
  videoPath: string;
  clipId: number;
  start: number;
  end: number;
  lang: string;
  style?: Partial<CaptionStyle> | undefined;
  aspect?: string | undefined;
  fit?: string | undefined;
  outputHeight?: number | undefined;
}

/**
 * Build a cache key from ONLY the inputs that change caption events.
 * Position and colors are intentionally excluded so style tweaks keep cache hits.
 */
export function buildCaptionEventsCacheKey(p: CaptionCacheKeyParams): string {
  const s = p.style;
  return [
    p.videoPath,
    p.clipId,
    p.start.toFixed(3),
    p.end.toFixed(3),
    p.lang,
    s?.words_per_line ?? 4,
    (s?.size_ratio ?? 0.055).toFixed(4),
    s?.uppercase !== false ? 1 : 0,
    s?.highlight_active_word !== false ? 1 : 0,
    s?.font ?? '',
    p.aspect ?? '9:16 Vertical',
    p.fit ?? 'Crop to fill',
    p.outputHeight ?? 0,
  ].join('|');
}

export class CaptionEventsLruCache {
  private readonly map = new Map<string, CaptionEventsResult>();
  readonly maxEntries: number;

  constructor(maxEntries = 200) {
    this.maxEntries = Math.max(1, maxEntries);
  }

  get size(): number {
    return this.map.size;
  }

  get(key: string): CaptionEventsResult | undefined {
    const val = this.map.get(key);
    if (val === undefined) return undefined;
    // Refresh LRU recency
    this.map.delete(key);
    this.map.set(key, val);
    return val;
  }

  set(key: string, value: CaptionEventsResult): void {
    if (this.map.has(key)) {
      this.map.delete(key);
    }
    this.map.set(key, value);
    while (this.map.size > this.maxEntries) {
      const oldestKey = this.map.keys().next().value;
      if (oldestKey === undefined) break;
      this.map.delete(oldestKey);
    }
  }

  clear(): void {
    this.map.clear();
  }
}

export function waitForEventsReady(
  isReady: () => boolean,
  subscribe: (onReady: () => void) => () => void,
  timeoutMs = 3000,
): Promise<boolean> {
  if (isReady()) {
    return Promise.resolve(true);
  }
  return new Promise((resolve) => {
    let settled = false;
    let unsub = (): void => undefined;
    const timer = globalThis.setTimeout(() => {
      if (settled) return;
      settled = true;
      unsub();
      resolve(isReady());
    }, Math.max(0, timeoutMs));

    unsub = subscribe(() => {
      if (settled) return;
      if (!isReady()) return;
      settled = true;
      globalThis.clearTimeout(timer);
      unsub();
      resolve(true);
    });
  });
}

export function seedCaptionCacheFromBatch(
  cache: CaptionEventsLruCache,
  videoPath: string,
  clips: readonly ScoredClip[],
  lang: string,
  exportSettings: ExportSettings | undefined,
  byClipId: Record<string, CaptionEventsResult> | undefined,
): number {
  if (!byClipId || !videoPath) return 0;
  let count = 0;
  for (const clip of clips) {
    const entry = byClipId[String(clip.id)];
    if (!entry || !Array.isArray(entry.events)) continue;
    const key = buildCaptionEventsCacheKey({
      videoPath,
      clipId: clip.id,
      start: clip.start,
      end: clip.end,
      lang,
      style: exportSettings?.caption_style,
      aspect: exportSettings?.aspect,
      fit: exportSettings?.fit,
      outputHeight: exportSettings?.output_height,
    });
    cache.set(key, entry);
    count += 1;
  }
  return count;
}
