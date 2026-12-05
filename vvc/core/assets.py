"""Unified runtime asset provisioner for Viral Video Clipper.

Auto-downloads missing binaries (ffmpeg, ffprobe, deno) and AI model weights
(YuNet ONNX, Light-ASD) into the per-user app data directory on first need.
Supports HTTPS-only pinned URLs, fallback mirrors, SHA-256 verification,
Range resumable downloads, retries with backoff, atomic writes, disk-space
checks, and proxy environment variables (via requests).
"""
from __future__ import annotations

import hashlib
import logging
import os
import platform
import shutil
import stat
import sys
import tarfile
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from vvc import __version__ as VVC_VERSION
from vvc.core.events import CancelToken
from vvc.models import VVCError
from vvc.platform_utils import AppDirs, assets_dir, bundled_models_dir, free_disk_bytes, resolve_tool

logger = logging.getLogger("vvc.core.assets")

ProgressCallback = Callable[[float, str], None]

YUNET_NAME = "face_detection_yunet_2023mar.onnx"
LIGHT_ASD_NAME = "light_asd_ava.model"


@dataclass(frozen=True)
class AssetSpec:
    name: str
    urls: tuple[str, ...]
    sha256: str = ""
    min_bytes: int = 1
    approx_mb: int = 1
    required: bool = True


YUNET_SPEC = AssetSpec(
    name=YUNET_NAME,
    urls=(
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx",
    ),
    sha256="",
    min_bytes=100_000,
    approx_mb=1,
    required=False,
)

LIGHT_ASD_SPEC = AssetSpec(
    name=LIGHT_ASD_NAME,
    urls=(
        "https://raw.githubusercontent.com/Junhua-Liao/Light-ASD/main/weight/pretrain_AVA_CVPR.model",
        "https://github.com/Junhua-Liao/Light-ASD/raw/main/weight/pretrain_AVA_CVPR.model",
    ),
    sha256="",
    min_bytes=1_000_000,
    approx_mb=5,
    required=False,
)

# Pinned ffmpeg/ffprobe archive specs (matching packaging/ffmpeg-manifest.json)
_FFMPEG_ARCHIVES: dict[str, dict[str, str]] = {
    "darwin-arm64": {
        "ffmpeg_url": "https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1/ffmpeg.zip",
        "ffmpeg_sha256": "1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1",
        "ffprobe_url": "https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1/ffprobe.zip",
        "ffprobe_sha256": "6ef2df5f575042923a28537ab37adf936f28bf3e7b85de23a1447ed447ec1dbd",
    },
    "windows-x64": {
        "ffmpeg_url": "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-11-29-12-41/ffmpeg-n9.1-7-gb19b76de55-win64-gpl-9.1.zip",
        "ffmpeg_sha256": "46b093e55b410f03e94479fe810a377a123be5339aa55bd61cf3ba9158972183",
        "ffprobe_url": "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-11-29-12-41/ffmpeg-n9.1-7-gb19b76de55-win64-gpl-9.1.zip",
        "ffprobe_sha256": "46b093e55b410f03e94479fe810a377a123be5339aa55bd61cf3ba9158972183",
    },
    "linux-x64": {
        "ffmpeg_url": "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-11-29-12-41/ffmpeg-n9.1-7-gb19b76de55-linux64-gpl-9.1.tar.xz",
        "ffmpeg_sha256": "174d3aa86fef2000c7546fca7c6a6d30430c2eba0eaf4cbfa82dc494ce9d7171",
        "ffprobe_url": "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-11-29-12-41/ffmpeg-n9.1-7-gb19b76de55-linux64-gpl-9.1.tar.xz",
        "ffprobe_sha256": "174d3aa86fef2000c7546fca7c6a6d30430c2eba0eaf4cbfa82dc494ce9d7171",
    },
}

_DENO_ARCHIVES: dict[str, dict[str, str]] = {
    "darwin-arm64": {
        "url": "https://github.com/denoland/deno/releases/download/v2.9.8/deno-aarch64-apple-darwin.zip",
        "sha256": "9f0bf660393da2eaff044cdc7444cb08c73f235849b61d224d825a194ce7c98e",
        "binary": "deno",
    },
    "darwin-x64": {
        "url": "https://github.com/denoland/deno/releases/download/v2.9.8/deno-x86_64-apple-darwin.zip",
        "sha256": "4b2f5edd2639b7470f034238b321d7002d8dfb4726d8558f52c17afac370eb2c",
        "binary": "deno",
    },
    "win32-x64": {
        "url": "https://github.com/denoland/deno/releases/download/v2.9.8/deno-x86_64-pc-windows-msvc.zip",
        "sha256": "cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf",
        "binary": "deno.exe",
    },
    "linux-x64": {
        "url": "https://github.com/denoland/deno/releases/download/v2.9.8/deno-x86_64-unknown-linux-gnu.zip",
        "sha256": "e890975bc2549807bbcc0b584ffafda72cc7c93349dd99c80483dd784f6c4609",
        "binary": "deno",
    },
}


def host_target_key() -> str:
    sys_plat = sys.platform
    arch = platform.machine().lower()
    if sys_plat == "darwin":
        return "darwin-arm64" if arch in ("arm64", "aarch64") else "darwin-x64"
    if sys_plat.startswith("win"):
        return "win32-x64"
    return "linux-x64"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _is_valid_file(path: Path, *, sha256: str = "", min_bytes: int = 1) -> bool:
    if not path.is_file():
        return False
    try:
        size = path.stat().st_size
    except OSError:
        return False
    if size < min_bytes:
        return False
    if sha256:
        return _sha256_file(path) == sha256.lower()
    return True


def _check_disk_space(dest_dir: Path, required_bytes: int) -> None:
    if required_bytes <= 0:
        return
    free = free_disk_bytes(dest_dir)
    if free < required_bytes:
        need_mb = max(1, required_bytes // (1024 * 1024))
        free_mb = free // (1024 * 1024)
        raise VVCError(
            f"Not enough free disk space to download required components "
            f"(need ~{need_mb} MB, only {free_mb} MB free)."
        )


def download_file(
    urls: tuple[str, ...],
    dest: Path,
    *,
    sha256: str = "",
    min_bytes: int = 1,
    approx_mb: int = 1,
    max_retries: int = 3,
    timeout: tuple[float, float] = (15.0, 60.0),
    on_progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
    label: str = "",
) -> Path:
    """Download a file via HTTPS with Range resume, retries, SHA-256 check, and atomic rename."""
    if _is_valid_file(dest, sha256=sha256, min_bytes=min_bytes):
        return dest

    # Remove corrupt existing file before re-downloading
    if dest.exists():
        dest.unlink(missing_ok=True)

    dest.parent.mkdir(parents=True, exist_ok=True)
    _check_disk_space(dest.parent, max(min_bytes, approx_mb * 1024 * 1024 * 2))

    if os.environ.get("VVC_OFFLINE") == "1":
        raise VVCError(
            f"Could not download '{dest.name}'. Check your internet connection and try again."
        )

    part = dest.with_name(f"{dest.name}.part")
    last_exc: Exception | None = None

    for url in urls:
        if not url.startswith("https://"):
            raise VVCError(f"Refusing non-HTTPS asset URL: {url}")

        for attempt in range(1, max_retries + 1):
            if cancel is not None:
                cancel.raise_if_cancelled()

            existing = part.stat().st_size if part.is_file() else 0
            headers = {"User-Agent": f"ViralVideoClipper/{VVC_VERSION}"}
            if existing > 0:
                headers["Range"] = f"bytes={existing}-"

            try:
                with requests.get(url, headers=headers, stream=True, timeout=timeout) as resp:
                    if resp.status_code == 416:
                        part.unlink(missing_ok=True)
                        existing = 0
                        continue
                    resp.raise_for_status()

                    append_mode = resp.status_code == 206 and existing > 0
                    mode = "ab" if append_mode else "wb"
                    downloaded = existing if append_mode else 0
                    content_len = int(resp.headers.get("Content-Length") or 0)
                    total = (downloaded + content_len) if content_len > 0 else 0

                    last_emit_t = 0.0
                    last_emit_frac = -1.0
                    with part.open(mode) as fh:
                        for chunk in resp.iter_content(chunk_size=65536):
                            if cancel is not None:
                                cancel.raise_if_cancelled()
                            if not chunk:
                                continue
                            fh.write(chunk)
                            downloaded += len(chunk)
                            if on_progress is not None and total > 0:
                                frac = min(0.99, downloaded / total)
                                now = time.monotonic()
                                if (now - last_emit_t) >= 0.25 or (frac - last_emit_frac) >= 0.05:
                                    last_emit_t = now
                                    last_emit_frac = frac
                                    on_progress(frac, label or "Downloading required components…")

                if not _is_valid_file(part, sha256=sha256, min_bytes=min_bytes):
                    part.unlink(missing_ok=True)
                    raise VVCError("A downloaded component failed verification. Please retry.")

                os.replace(part, dest)
                if on_progress is not None:
                    on_progress(1.0, label or "Component ready")
                return dest
            except VVCError:
                raise
            except Exception as exc:
                last_exc = exc
                logger.warning("Download attempt %d/%d failed for %s: %s", attempt, max_retries, url, exc)
                if attempt < max_retries:
                    time.sleep(min(4.0, 1.0 * (2 ** (attempt - 1))))

    part.unlink(missing_ok=True)
    raise VVCError(
        f"Could not download '{dest.name}'. Check your internet connection and try again."
    ) from last_exc


def _make_executable(path: Path) -> None:
    if not sys.platform.startswith("win"):
        os.chmod(path, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)


def _extract_binary_from_zip(zip_path: Path, binary_name: str, dest: Path) -> Path:
    with zipfile.ZipFile(zip_path, "r") as zf:
        matches = [
            m for m in zf.infolist()
            if not m.is_dir() and Path(m.filename).name.lower() == binary_name.lower()
        ]
        if not matches:
            raise VVCError(f"'{binary_name}' not found inside archive.")
        member = matches[0]
        tmp_bin = dest.with_name(f".{dest.name}.tmp")
        with zf.open(member, "r") as src, tmp_bin.open("wb") as out:
            shutil.copyfileobj(src, out)
        _make_executable(tmp_bin)
        os.replace(tmp_bin, dest)
    return dest


def _extract_binary_from_tar_xz(tar_path: Path, binary_name: str, dest: Path) -> Path:
    with tarfile.open(tar_path, "r:xz") as tf:
        matches = [
            m for m in tf.getmembers()
            if m.isfile() and Path(m.name).name == binary_name
        ]
        if not matches:
            raise VVCError(f"'{binary_name}' not found inside archive.")
        src = tf.extractfile(matches[0])
        if src is None:
            raise VVCError(f"Could not read '{binary_name}' from archive.")
        tmp_bin = dest.with_name(f".{dest.name}.tmp")
        with src, tmp_bin.open("wb") as out:
            shutil.copyfileobj(src, out)
        _make_executable(tmp_bin)
        os.replace(tmp_bin, dest)
    return dest


def ensure_ffmpeg_tools(
    bin_dir: Path,
    *,
    on_progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
) -> tuple[Path, Path]:
    """Ensure ffmpeg and ffprobe are available, auto-downloading into bin_dir if missing."""
    ff = resolve_tool("ffmpeg")
    fp = resolve_tool("ffprobe")
    if ff is not None and fp is not None:
        return ff, fp

    target = host_target_key()
    if target == "win32-x64":
        spec = _FFMPEG_ARCHIVES["windows-x64"]
    elif target.startswith("darwin"):
        spec = _FFMPEG_ARCHIVES["darwin-arm64"]
    else:
        spec = _FFMPEG_ARCHIVES["linux-x64"]

    ff_name = "ffmpeg.exe" if sys.platform.startswith("win") else "ffmpeg"
    fp_name = "ffprobe.exe" if sys.platform.startswith("win") else "ffprobe"
    bin_dir.mkdir(parents=True, exist_ok=True)
    ff_dest = bin_dir / ff_name
    fp_dest = bin_dir / fp_name

    with tempfile.TemporaryDirectory(prefix="vvc_ffmpeg_dl_") as td:
        td_path = Path(td)
        if ff is None:
            if on_progress is not None:
                on_progress(0.1, "Setting up video engine…")
            arc_name = "ffmpeg.tar.xz" if spec["ffmpeg_url"].endswith(".tar.xz") else "ffmpeg.zip"
            arc = download_file(
                (spec["ffmpeg_url"],),
                td_path / arc_name,
                sha256=spec["ffmpeg_sha256"],
                min_bytes=1_000_000,
                approx_mb=40,
                on_progress=on_progress,
                cancel=cancel,
                label="Setting up video engine…",
            )
            if arc_name.endswith(".tar.xz"):
                _extract_binary_from_tar_xz(arc, ff_name, ff_dest)
                if fp is None:
                    _extract_binary_from_tar_xz(arc, fp_name, fp_dest)
            else:
                _extract_binary_from_zip(arc, ff_name, ff_dest)
                if fp is None and spec["ffprobe_url"] == spec["ffmpeg_url"]:
                    _extract_binary_from_zip(arc, fp_name, fp_dest)
            ff = ff_dest

        if fp is None and not fp_dest.is_file():
            if on_progress is not None:
                on_progress(0.6, "Setting up video engine…")
            arc_name = "ffprobe.tar.xz" if spec["ffprobe_url"].endswith(".tar.xz") else "ffprobe.zip"
            arc = download_file(
                (spec["ffprobe_url"],),
                td_path / arc_name,
                sha256=spec["ffprobe_sha256"],
                min_bytes=1_000_000,
                approx_mb=30,
                on_progress=on_progress,
                cancel=cancel,
                label="Setting up video engine…",
            )
            if arc_name.endswith(".tar.xz"):
                _extract_binary_from_tar_xz(arc, fp_name, fp_dest)
            else:
                _extract_binary_from_zip(arc, fp_name, fp_dest)
        if fp is None:
            fp = fp_dest

    os.environ["VVC_FFMPEG"] = str(ff)
    os.environ["VVC_FFPROBE"] = str(fp)
    logger.info("Provisioned ffmpeg=%s ffprobe=%s", ff, fp)
    return ff, fp


def ensure_deno_runtime(
    bin_dir: Path,
    *,
    on_progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
) -> Path | None:
    """Ensure Deno JS runtime is available in bin_dir, downloading if missing. Never raises."""
    from vvc.download.engine_mgmt import resolve_js_runtime

    existing = resolve_js_runtime()
    if existing.get("found") and existing.get("path"):
        return Path(str(existing["path"]))

    target = host_target_key()
    spec = _DENO_ARCHIVES.get(target)
    if spec is None:
        return None

    bin_name = spec["binary"]
    dest = bin_dir / bin_name
    bin_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="vvc_deno_dl_") as td:
            arc = download_file(
                (spec["url"],),
                Path(td) / "deno.zip",
                sha256=spec["sha256"],
                min_bytes=10_000_000,
                approx_mb=42,
                on_progress=on_progress,
                cancel=cancel,
            )
            _extract_binary_from_zip(arc, bin_name, dest)
        os.environ["VVC_DENO"] = str(dest)
        return dest
    except Exception as exc:
        logger.warning("Could not auto-download Deno runtime: %s", exc)
        return None


def ensure_yunet_model(
    models_dir: Path,
    assets: Path | None = None,
    *,
    on_progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
) -> Path | None:
    """Locate or download YuNet ONNX face model into models_dir. Returns None on failure."""
    asset_root = assets if assets is not None else assets_dir()
    bundled = asset_root / YUNET_NAME
    if _is_valid_file(bundled, sha256=YUNET_SPEC.sha256, min_bytes=YUNET_SPEC.min_bytes):
        return bundled

    dest = models_dir / YUNET_NAME
    try:
        return download_file(
            YUNET_SPEC.urls,
            dest,
            sha256=YUNET_SPEC.sha256,
            min_bytes=YUNET_SPEC.min_bytes,
            approx_mb=YUNET_SPEC.approx_mb,
            on_progress=on_progress,
            cancel=cancel,
        )
    except Exception as exc:
        logger.warning("YuNet model unavailable (%s); falling back to Haar cascade.", exc)
        return None


def ensure_light_asd_model(
    models_dir: Path,
    assets: Path | None = None,
    *,
    on_progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
) -> Path | None:
    """Locate or download Light-ASD weights into models_dir. Returns None on failure."""
    asset_root = assets if assets is not None else assets_dir()
    bundled = asset_root / LIGHT_ASD_NAME
    if _is_valid_file(bundled, sha256=LIGHT_ASD_SPEC.sha256, min_bytes=LIGHT_ASD_SPEC.min_bytes):
        return bundled

    bm_dir = bundled_models_dir()
    if bm_dir is not None:
        bm_file = bm_dir / LIGHT_ASD_NAME
        if _is_valid_file(bm_file, sha256=LIGHT_ASD_SPEC.sha256, min_bytes=LIGHT_ASD_SPEC.min_bytes):
            return bm_file

    dest = models_dir / LIGHT_ASD_NAME
    try:
        return download_file(
            LIGHT_ASD_SPEC.urls,
            dest,
            sha256=LIGHT_ASD_SPEC.sha256,
            min_bytes=LIGHT_ASD_SPEC.min_bytes,
            approx_mb=LIGHT_ASD_SPEC.approx_mb,
            on_progress=on_progress,
            cancel=cancel,
        )
    except Exception as exc:
        logger.warning("Light-ASD weights unavailable (%s); falling back to standard framing.", exc)
        return None


def ensure_all_required_assets(
    dirs: AppDirs,
    *,
    whisper_model: str = "base",
    include_deno: bool = False,
    emit: Any | None = None,
    cancel: CancelToken | None = None,
) -> dict[str, Any]:
    """Ensure all runtime assets are provisioned in per-user dirs, emitting progress & warnings."""
    warnings: list[dict[str, str]] = []

    def _prog(base: float, span: float, msg: str) -> ProgressCallback:
        def _cb(frac: float, detail: str = "") -> None:
            if emit is not None:
                emit.progress("assets", min(0.99, base + frac * span), detail or msg)
        return _cb

    if emit is not None:
        emit.progress("assets", 0.02, "Getting things ready...")

    ff, fp = ensure_ffmpeg_tools(
        dirs.bin,
        on_progress=_prog(0.05, 0.35, "Setting up video engine…"),
        cancel=cancel,
    )

    deno_path: Path | None = None
    if include_deno:
        deno_path = ensure_deno_runtime(
            dirs.bin,
            on_progress=_prog(0.40, 0.15, "Preparing link downloader…"),
            cancel=cancel,
        )

    yunet_path = ensure_yunet_model(
        dirs.models,
        on_progress=_prog(0.55, 0.12, "Preparing smart face framing…"),
        cancel=cancel,
    )
    if yunet_path is None:
        w = {
            "asset": YUNET_NAME,
            "fallback": "haar",
            "message": "Smart face framing unavailable offline; using built-in framing.",
        }
        warnings.append(w)
        if emit is not None:
            emit.item("asset_warning", w)

    asd_path = ensure_light_asd_model(
        dirs.models,
        on_progress=_prog(0.67, 0.13, "Preparing speaker focus…"),
        cancel=cancel,
    )
    if asd_path is None:
        w = {
            "asset": LIGHT_ASD_NAME,
            "fallback": "visual_reframe",
            "message": "Speaker-focus model unavailable; using standard reframing.",
        }
        warnings.append(w)
        if emit is not None:
            emit.item("asset_warning", w)

    if emit is not None:
        emit.progress("assets", 0.85, "Almost ready…")

    return {
        "ok": True,
        "ffmpeg": str(ff),
        "ffprobe": str(fp),
        "deno": str(deno_path) if deno_path else None,
        "yunet": str(yunet_path) if yunet_path else None,
        "light_asd": str(asd_path) if asd_path else None,
        "whisper_model": whisper_model,
        "warnings": warnings,
    }
