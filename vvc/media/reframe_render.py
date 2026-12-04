from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

from vvc.core.events import CancelToken
from vvc.platform_utils import popen_kwargs


def render_reframed(
    ffmpeg_path: Path,
    src: Path,
    t0: float,
    t1: float,
    path: np.ndarray,
    fps: float,
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    enc_input_args: list[str],
    enc_args: list[str],
    audio_args: list[str],
    dst: Path,
    vf_extra: list[str] | None = None,
    faststart: bool = True,
    cwd: Path | None = None,
    on_frac: Callable[[float], None] | None = None,
    cancel: CancelToken | None = None,
) -> None:
    """Render a reframed clip with sub-pixel cv2.warpAffine via ffmpeg decode/encode pipes.

    Raises RuntimeError if decoding or encoding fails so the caller can fall back to libx264.
    """
    dur = max(0.05, t1 - t0)
    dec_cmd = [
        str(ffmpeg_path),
        "-v",
        "error",
        "-ss",
        f"{t0:.3f}",
        "-i",
        str(src),
        "-t",
        f"{dur:.3f}",
        "-vf",
        f"fps={fps:.4f}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-",
    ]
    enc_cmd = [
        str(ffmpeg_path),
        "-y",
        "-v",
        "error",
        *enc_input_args,
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{out_w}x{out_h}",
        "-r",
        f"{fps:.4f}",
        "-i",
        "-",
        "-ss",
        f"{t0:.3f}",
        "-t",
        f"{dur:.3f}",
        "-i",
        str(src),
        "-map",
        "0:v",
        "-map",
        "1:a?",
    ]
    if vf_extra:
        enc_cmd.extend(["-vf", ",".join(vf_extra)])
    enc_cmd.extend([*enc_args, *audio_args, "-shortest"])
    if faststart:
        enc_cmd.extend(["-movflags", "+faststart"])
    enc_cmd.append(str(dst))

    dec = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **popen_kwargs())
    enc = subprocess.Popen(
        enc_cmd,
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(cwd) if cwd else None,
        **popen_kwargs(),
    )

    err_chunks: list[bytes] = []

    def _drain_stderr() -> None:
        if enc.stderr is None:
            return
        try:
            while True:
                chunk = enc.stderr.read(4096)
                if not chunk:
                    break
                err_chunks.append(chunk)
        except Exception:
            pass

    err_thread = threading.Thread(target=_drain_stderr, daemon=True)
    err_thread.start()

    fsize = src_w * src_h * 3
    total_frames = max(1, len(path))
    try:
        assert dec.stdout is not None and enc.stdin is not None
        for i in range(len(path)):
            if cancel is not None and (i % 10) == 0:
                cancel.raise_if_cancelled()
            buf = dec.stdout.read(fsize)
            if len(buf) < fsize:
                break
            frame = np.frombuffer(buf, np.uint8).reshape(src_h, src_w, 3)
            cx, cy, cw, ch = path[i]
            s = out_w / max(cw, 1.0)
            # Sub-pixel affine warp: crop + resize in one step without integer rounding shimmer
            mat = np.float32([
                [s, 0.0, -(cx - cw / 2.0) * s],
                [0.0, s, -(cy - ch / 2.0) * s],
            ])
            out = cv2.warpAffine(
                frame,
                mat,
                (out_w, out_h),
                flags=cv2.INTER_CUBIC,
                borderMode=cv2.BORDER_REPLICATE,
            )
            enc.stdin.write(out.tobytes())
            if on_frac is not None and (i % 15 == 0 or i == total_frames - 1):
                on_frac(min(0.99, (i + 1) / total_frames))
    finally:
        if enc.stdin:
            try:
                enc.stdin.close()
            except Exception:
                pass
        if dec.stdout:
            try:
                dec.stdout.close()
            except Exception:
                pass
        try:
            dec.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            dec.terminate()
            try:
                dec.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                dec.kill()
                dec.wait()
        enc_rc = enc.wait()
        err_thread.join(timeout=2.0)
        if enc.stderr:
            try:
                enc.stderr.close()
            except Exception:
                pass
        enc_err = b"".join(err_chunks).decode("utf-8", errors="replace").strip()
        if enc_rc != 0:
            raise RuntimeError(enc_err or f"Encoder exited with code {enc_rc}")
