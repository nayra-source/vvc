from __future__ import annotations

import logging
import math
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import scipy.io.wavfile
import scipy.signal

from typing import Any

from vvc.core.events import CancelToken
from vvc.models import AudioFeatures, Cancelled, VVCError
from vvc.platform_utils import popen_kwargs

logger = logging.getLogger("vvc.analysis.audio")


def clamp01(x: float) -> float:
    """Clamp float value to [0.0, 1.0]."""
    return float(min(1.0, max(0.0, x)))


def norm(x: float, lo: float, hi: float) -> float:
    """Linearly map x from [lo, hi] to [0.0, 1.0] (clamped)."""
    if hi == lo:
        return 0.0
    return clamp01((x - lo) / (hi - lo))


def pace_score(wpm: float) -> float:
    """0..1 score for speaking pace (ported from viral_clip_detector; 130-190 WPM ideal)."""
    if wpm <= 0.0:
        return 0.0
    if wpm < 130.0:
        return wpm / 130.0
    if wpm <= 190.0:
        return 1.0
    return 1.0 - 0.4 * norm(wpm, 190.0, 260.0)


@contextmanager
def temp_wav(ffmpeg: Path, video: Path, cancel: CancelToken) -> Iterator[Path | None]:
    """Extract a 16 kHz mono 16-bit PCM WAV to a temporary file.

    Registers process with cancel token. Yields None if audio stream is missing or empty.
    Always cleans up the temporary file on exit.
    """
    cancel.raise_if_cancelled()
    temp_dir = Path(tempfile.gettempdir())
    wav_path = temp_dir / f"vvc_audio_{video.stem}_{abs(hash(str(video)))}.wav"

    cmd = [
        str(ffmpeg),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(video),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(wav_path),
    ]

    proc: subprocess.Popen[Any] | None = None
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **popen_kwargs())
        cancel.register_process(proc)
        _, stderr = proc.communicate()
        cancel.unregister_process(proc)

        cancel.raise_if_cancelled()

        if proc.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size < 1000:
            yield None
        else:
            yield wav_path
    except Cancelled:
        raise
    except Exception as exc:
        cancel.raise_if_cancelled()
        logger.warning(f"Audio extraction failed for '{video.name}': {exc}")
        yield None
    finally:
        if proc is not None:
            cancel.unregister_process(proc)
        if wav_path.exists():
            wav_path.unlink(missing_ok=True)


def load_wav_mono(path: Path) -> tuple[np.ndarray, int]:
    """Load a WAV file using scipy.io.wavfile into a float32 mono array in [-1.0, 1.0]."""
    try:
        sr, data = scipy.io.wavfile.read(str(path))
    except Exception as exc:
        raise VVCError(f"Failed to read WAV file '{path}': {exc}") from exc

    if data.size == 0:
        return np.zeros(0, dtype=np.float32), sr

    # Handle multi-channel
    if data.ndim > 1:
        data = data.mean(axis=1)

    # Normalize based on dtype
    if np.issubdtype(data.dtype, np.integer):
        if data.dtype == np.int16:
            samples = data.astype(np.float32) / 32768.0
        elif data.dtype == np.int32:
            samples = data.astype(np.float32) / 2147483648.0
        elif data.dtype == np.uint8:
            samples = (data.astype(np.float32) - 128.0) / 128.0
        else:
            max_val = float(np.iinfo(data.dtype.type).max)
            samples = data.astype(np.float32) / max_val
    else:
        samples = data.astype(np.float32)

    samples = np.clip(samples, -1.0, 1.0)
    return samples, int(sr)


def analyze_audio(
    samples: np.ndarray,
    sr: int,
    hop_s: float = 0.1,
    cancel: CancelToken | None = None,
) -> AudioFeatures:
    """Compute per-hop RMS, silence flags, loudness spikes, and onset flux."""
    if cancel is not None:
        cancel.raise_if_cancelled()

    duration = float(len(samples) / sr) if (sr > 0 and len(samples) > 0) else 0.0
    if len(samples) == 0 or sr <= 0:
        return AudioFeatures(
            hop_s=hop_s,
            duration=duration,
            rms_db=np.zeros(0, dtype=np.float32),
            silent=np.zeros(0, dtype=bool),
            spikes=np.zeros(0, dtype=bool),
            onset=np.zeros(0, dtype=np.float32),
        )

    hop_len = max(1, int(round(hop_s * sr)))
    frame_len = hop_len * 2
    n_hops = max(1, int(math.ceil(len(samples) / hop_len)))

    # 1. Compute RMS per hop (frame = 2 * hop)
    padded = np.pad(samples, (0, frame_len), mode="constant")
    window_starts = np.arange(n_hops) * hop_len
    # Slice windows into a 2D array
    indices = window_starts[:, None] + np.arange(frame_len)[None, :]
    windows = padded[indices]
    rms = np.sqrt(np.mean(windows**2, axis=1)).astype(np.float32)

    if cancel is not None:
        cancel.raise_if_cancelled()

    # 2. RMS dB relative to global peak (floor -80 dB, max 0 dB)
    max_rms = float(np.max(rms)) if rms.size > 0 else 0.0
    ref_rms = max(max_rms, 1e-9)
    rms_ratio = np.maximum(rms / ref_rms, 1e-4)  # 1e-4 -> -80 dB
    rms_db = 20.0 * np.log10(rms_ratio).astype(np.float32)
    silent = rms_db < -40.0

    # 3. Spikes (rising edges above mean + 1.5 * std)
    mean_rms = float(np.mean(rms))
    std_rms = float(np.std(rms))
    spike_thresh = mean_rms + 1.5 * std_rms
    above = rms > spike_thresh
    spikes = np.zeros(n_hops, dtype=bool)
    if n_hops > 0:
        spikes[0] = above[0]
        if n_hops > 1:
            spikes[1:] = above[1:] & (~above[:-1])

    if cancel is not None:
        cancel.raise_if_cancelled()

    # 4. Onset spectral flux via STFT (~25 ms window)
    nperseg = min(len(samples), max(64, int(round(0.025 * sr))))
    noverlap = nperseg // 2

    try:
        _, stft_times, zxx = scipy.signal.stft(
            samples,
            fs=sr,
            nperseg=nperseg,
            noverlap=noverlap,
        )
        mag = np.abs(zxx)
        if mag.shape[1] > 1:
            diff = np.diff(mag, axis=1)
            flux = np.sum(np.maximum(diff, 0.0), axis=0)
            flux = np.pad(flux, (1, 0), mode="edge")
        else:
            flux = np.zeros(mag.shape[1], dtype=np.float32)

        # Resample flux onto hop time grid
        hop_times = np.arange(n_hops) * hop_s
        interp_flux = np.interp(hop_times, stft_times, flux).astype(np.float32)
        max_flux = float(np.max(interp_flux)) if interp_flux.size > 0 else 0.0
        if max_flux > 1e-9:
            onset = np.clip(interp_flux / max_flux, 0.0, 1.0).astype(np.float32)
        else:
            onset = np.zeros(n_hops, dtype=np.float32)
    except Exception as exc:
        logger.warning(f"Spectral flux computation error: {exc}")
        onset = np.zeros(n_hops, dtype=np.float32)

    return AudioFeatures(
        hop_s=hop_s,
        duration=duration,
        rms_db=rms_db,
        silent=silent,
        spikes=spikes,
        onset=onset,
    )


def window_audio_score(feats: AudioFeatures, t0: float, t1: float, wpm: float = 150.0) -> float:
    """Compute audio dynamics score (0..100) for time window [t0, t1].

    Weights:
      0.20 * loudness (active frames -32..-12 dB)
      0.20 * variance (active frames std 2..10)
      0.15 * spike_rate (2..15 spikes/min)
      0.20 * (1 - silence_ratio)
      0.05 * onset_density
      0.20 * pace_score(wpm)
    """
    dur = max(t1 - t0, 1e-3)
    if feats.rms_db.size == 0 or feats.hop_s <= 0:
        return round(100.0 * 0.20 * pace_score(wpm), 1)

    i0 = max(0, int(math.floor(t0 / feats.hop_s)))
    i1 = min(feats.rms_db.size, max(i0 + 1, int(math.ceil(t1 / feats.hop_s))))

    sub_rms_db = feats.rms_db[i0:i1]
    sub_silent = feats.silent[i0:i1]
    sub_spikes = feats.spikes[i0:i1]
    sub_onset = feats.onset[i0:i1]

    if sub_rms_db.size == 0:
        return 0.0

    # 1. Silence ratio
    silence_ratio = float(np.mean(sub_silent))
    silence_pts = 1.0 - norm(silence_ratio, 0.05, 0.60)

    # 2. Active loudness & variance
    active_mask = ~sub_silent
    active_count = int(np.sum(active_mask))
    if active_count >= 5:
        active_db = sub_rms_db[active_mask]
    else:
        active_db = sub_rms_db

    loudness_pts = norm(float(np.mean(active_db)), -32.0, -12.0)
    variance_pts = norm(float(np.std(active_db)), 2.0, 10.0)

    # 3. Spikes per minute
    spike_count = int(np.sum(sub_spikes))
    spikes_per_min = spike_count / (dur / 60.0)
    spike_pts = norm(spikes_per_min, 2.0, 15.0)

    # 4. Onset density
    onset_density = float(np.mean(sub_onset)) if sub_onset.size > 0 else 0.0
    onset_pts = norm(onset_density, 0.05, 0.40)

    # 5. Pace score
    pace_pts = pace_score(wpm)

    total = (
        0.20 * loudness_pts
        + 0.20 * variance_pts
        + 0.15 * spike_pts
        + 0.20 * silence_pts
        + 0.05 * onset_pts
        + 0.20 * pace_pts
    )
    return round(100.0 * clamp01(total), 1)
