import type { ProgressTelemetry } from '../api/types';

export interface ProgressSnapshot {
  displayPercent: number;
  headline: string;
  detail: string;
  etaText: string;
}

type TickCallback = (snap: ProgressSnapshot) => void;

function fmtMmSs(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, '0')}`;
}

function fmtVerboseDuration(sec: number): string {
  const s = Math.max(1, Math.round(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  if (m === 0) return `${rem}s`;
  return `${m}m ${String(rem).padStart(2, '0')}s`;
}

const HEADLINES: Readonly<Record<string, readonly string[]>> = {
  probe: ['Inspecting your video...', 'Reading media stream...'],
  audio_extract: ['Preparing audio track...', 'Isolating speech waveform...'],
  visual: ['Scanning scenes & framing...', 'Tracking subjects across frames...'],
  transcribe: ['Indexing spoken dialogue...', 'Listening for key moments...'],
  audio_features: ['Analyzing vocal energy...', 'Detecting audio dynamics...'],
  rank: ['Scoring viral moments...', 'Selecting top high-retention clips...'],
};

export class OrganicProgressEngine {
  private readonly onTick: TickCallback;
  private microTimer: number | null = null;
  private msgTimer: number | null = null;
  private running = false;
  private startedAt = 0;
  private durationSec = 60;
  private realPercent = 0;
  private displayPercent = 0;
  private stage = 'probe';
  private subStage = '';
  private telemetry: ProgressTelemetry = {};
  private smoothedEta: number | null = null;
  private currentHeadline = 'Finding your best moments...';
  private currentDetail = 'Inspecting video stream and metadata...';
  private readonly lastTemplateByKey = new Map<string, number>();

  constructor(onTick: TickCallback) {
    this.onTick = onTick;
  }

  start(durationSec: number): void {
    this.stop();
    this.running = true;
    this.startedAt = Date.now();
    this.durationSec = Math.max(5, durationSec || 60);
    this.realPercent = 0;
    this.displayPercent = 1;
    this.stage = 'probe';
    this.subStage = '';
    this.telemetry = { durationSec: this.durationSec };
    this.smoothedEta = null;
    this.lastTemplateByKey.clear();
    this.refreshHeadline('probe');
    this.refreshDetail();
    this.emit();
    this.scheduleMicroTick();
    this.scheduleMsgTick();
  }

  stop(): void {
    this.running = false;
    if (this.microTimer !== null) {
      window.clearTimeout(this.microTimer);
      this.microTimer = null;
    }
    if (this.msgTimer !== null) {
      window.clearTimeout(this.msgTimer);
      this.msgTimer = null;
    }
  }

  isRunning(): boolean {
    return this.running;
  }

  ingest(
    stage: string,
    fraction: number,
    etaS: number | null,
    telemetry?: ProgressTelemetry,
  ): void {
    if (!this.running) return;
    const prevStage = this.stage;
    const prevSub = this.subStage;

    this.stage = stage || this.stage;
    const nextReal = Math.max(this.realPercent, Math.min(100, fraction * 100));
    this.realPercent = nextReal;

    if (telemetry) {
      this.telemetry = { ...this.telemetry, ...telemetry };
      if (telemetry.durationSec && telemetry.durationSec > 0) {
        this.durationSec = telemetry.durationSec;
      }
      if (telemetry.subStage) {
        this.subStage = telemetry.subStage;
      }
    }

    if (etaS !== null && Number.isFinite(etaS) && etaS >= 0) {
      this.smoothedEta = this.smoothedEta === null ? etaS : this.smoothedEta * 0.72 + etaS * 0.28;
    }

    if (fraction >= 1) {
      this.displayPercent = 100;
      this.currentHeadline = 'All done! Opening your clips...';
      this.refreshDetail();
      this.stop();
      this.emit();
      return;
    }

    if (this.displayPercent < this.realPercent) {
      this.displayPercent = Math.min(99, this.displayPercent + (this.realPercent - this.displayPercent) * 0.65);
    }

    if (this.stage !== prevStage) {
      this.refreshHeadline(this.stage);
    }
    if (this.stage !== prevStage || this.subStage !== prevSub) {
      this.refreshDetail();
    }
    this.emit();
  }

  getSnapshot(): ProgressSnapshot {
    return {
      displayPercent: Math.max(0, Math.min(100, Math.round(this.displayPercent))),
      headline: this.currentHeadline,
      detail: this.currentDetail,
      etaText: this.buildEtaText(),
    };
  }

  private emit(): void {
    this.onTick(this.getSnapshot());
  }

  private scheduleMicroTick(): void {
    if (!this.running) return;
    const fast = this.stage === 'probe' || this.stage === 'audio_extract';
    const delayMs = fast ? 320 + Math.random() * 480 : 650 + Math.random() * 1150;
    this.microTimer = window.setTimeout(() => {
      if (!this.running) return;
      const ceiling = this.computeCeiling();
      if (this.displayPercent < ceiling) {
        const pace = Math.max(0.35, Math.min(1.4, 180 / Math.max(this.durationSec, 30)));
        const gap = ceiling - this.displayPercent;
        const step = Math.max(0.15, gap * (0.08 + Math.random() * 0.14) * pace);
        this.displayPercent = Math.min(ceiling, this.displayPercent + step);
      }
      this.emit();
      this.scheduleMicroTick();
    }, delayMs);
  }

  private scheduleMsgTick(): void {
    if (!this.running) return;
    const delayMs = 2400 + Math.random() * 2300;
    this.msgTimer = window.setTimeout(() => {
      if (!this.running) return;
      this.refreshDetail();
      this.emit();
      this.scheduleMsgTick();
    }, delayMs);
  }

  private computeCeiling(): number {
    let headroom = 8;
    if (this.stage === 'probe') headroom = 2;
    else if (this.stage === 'audio_extract') headroom = 4;
    else if (this.stage === 'visual' || this.stage === 'transcribe') headroom = 11;
    else if (this.stage === 'audio_features') headroom = 5;
    else if (this.stage === 'rank') headroom = 7;
    return Math.min(98.5, Math.max(this.realPercent, this.realPercent + headroom));
  }

  private refreshHeadline(stage: string): void {
    const pool = HEADLINES[stage] ?? ['Finding your best moments...'];
    const idx = Math.floor(Math.random() * pool.length);
    this.currentHeadline = pool[idx] ?? 'Finding your best moments...';
  }

  private pickNonRepeating(key: string, pool: readonly string[]): string {
    if (pool.length <= 1) return pool[0] ?? '';
    const lastIdx = this.lastTemplateByKey.get(key) ?? -1;
    let nextIdx = Math.floor(Math.random() * pool.length);
    if (nextIdx === lastIdx) {
      nextIdx = (nextIdx + 1 + Math.floor(Math.random() * (pool.length - 1))) % pool.length;
    }
    this.lastTemplateByKey.set(key, nextIdx);
    return pool[nextIdx] ?? '';
  }

  private refreshDetail(): void {
    const t = this.telemetry;
    const dur = fmtVerboseDuration(t.durationSec ?? this.durationSec);
    const ts = t.timestampHint;
    const phaseKey = this.subStage || this.stage;

    const pools: Record<string, string[]> = {
      probe_done: [
        `Inspecting ${dur} source stream and audio channels...`,
        `Verified media container (${dur}) — preparing pipeline...`,
        `Mapping video timeline across ${dur} source...`,
      ],
      audio_extracting: [
        `Extracting audio stream from ${dur} source...`,
        `Decoding soundtrack for speech & energy analysis...`,
        `Isolating dialogue frequencies across ${dur}...`,
      ],
      audio_extracted: [
        `Prepared ${Math.round((t.sampleRateHz ?? 16000) / 1000)}kHz mono waveform from ${dur} source...`,
        `Audio stream ready — launching speech & scene scanners...`,
        `Waveform normalized across ${dur} — starting deep scan...`,
      ],
      visual_scanning: ts
        ? [
            `Scanning scene framing & subject movement near ${ts}...`,
            `Tracking active speaker focus around ${ts} of ${dur}...`,
            `Evaluating visual cuts and motion at ${ts}...`,
            `Checking face framing stability near ${ts}...`,
          ]
        : [
            `Scanning scene framing across ${dur} source...`,
            `Tracking active subjects and visual cuts...`,
            `Analyzing shot composition for vertical framing...`,
          ],
      transcription_chunk:
        t.segmentCount && ts
          ? [
              `Transcribing speech — ${t.segmentCount} dialogue segments indexed...`,
              `Mapping word-level timestamps near ${ts} (${t.segmentCount} segments)...`,
              `Listening through ${ts} of ${dur} — ${t.segmentCount} phrases captured...`,
              `Indexing conversational hooks around ${ts}...`,
            ]
          : ts
            ? [
                `Transcribing spoken dialogue around ${ts} of ${dur}...`,
                `Aligning word-level captions near ${ts}...`,
                `Capturing speech cadence through ${ts}...`,
              ]
            : [
                `Listening to speech patterns across ${dur} source...`,
                `Running neural speech recognition on dialogue track...`,
                `Indexing spoken phrases for hook detection...`,
              ],
      audio_peaks_detected:
        t.peakCount !== undefined && t.peakCount > 0 && ts
          ? [
              `Detected ${t.peakCount} vocal energy spikes (strongest near ${ts})...`,
              `Pinpointed ${t.peakCount} high-energy audio moments around ${ts}...`,
              `Mapped ${t.peakCount} dynamic emphasis peaks across ${dur}...`,
            ]
          : [
              `Analyzing vocal energy & pacing across ${dur}...`,
              `Measuring speech cadence and silence boundaries...`,
              `Scoring audio excitement curves...`,
            ],
      candidates_generated: t.candidateCount
        ? [
            `Evaluating hook retention potential across ${t.candidateCount} candidate moments...`,
            `Assembled ${t.candidateCount} potential clip windows from ${dur} source...`,
            `Comparing ${t.candidateCount} story arcs for engagement...`,
          ]
        : [
            `Generating candidate clip boundaries...`,
            `Aligning sentence endings with natural scene cuts...`,
          ],
      hook_scoring:
        t.clipIndex && t.totalClips && ts
          ? [
              `Scoring candidate ${t.clipIndex} of ${t.totalClips} (${ts})...`,
              `Testing opening hook strength on window ${t.clipIndex}/${t.totalClips} at ${ts}...`,
              `Measuring retention curve for ${ts} (${t.clipIndex} of ${t.totalClips})...`,
            ]
          : t.candidateCount
            ? [
                `Evaluating ${t.candidateCount} candidate hooks for retention...`,
                `Cross-referencing dialogue hooks with visual & vocal peaks...`,
                `Ranking top moments by shareability score...`,
              ]
            : [
                `Scoring candidate hooks and pacing...`,
                `Ranking strongest opening lines...`,
              ],
      candidate_filtered:
        t.keptCount !== undefined && t.candidateCount
          ? [
              `Filtered ${t.candidateCount} windows — keeping top ${t.keptCount} high-retention cuts...`,
              `Selected ${t.keptCount} standout clips ready for review...`,
            ]
          : [`Selected your top high-retention clips...`],
      ranking_done: [
        `Completed scan across ${dur} source...`,
        `Finished evaluating all candidate windows...`,
      ],
    };

    const chosenPool = pools[phaseKey] ?? pools[this.stage] ?? [
      `Analyzing ${dur} source for standout moments...`,
      `Evaluating speech, pacing, and visual framing...`,
      `Looking for high-retention hooks...`,
    ];
    this.currentDetail = this.pickNonRepeating(phaseKey, chosenPool);
  }

  private buildEtaText(): string {
    const elapsedS = Math.max(0, Math.round((Date.now() - this.startedAt) / 1000));
    const elapsedStr = `Elapsed ${fmtMmSs(elapsedS)}`;
    if (this.realPercent >= 8 && this.realPercent < 99 && this.smoothedEta !== null && this.smoothedEta >= 1) {
      return `${elapsedStr} · ~${fmtMmSs(this.smoothedEta)} remaining`;
    }
    return elapsedStr;
  }
}
