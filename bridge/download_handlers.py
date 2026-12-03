from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import time
import urllib.request
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image

from vvc.core.events import CancelToken, Emitter
from vvc.core.workers import BackgroundTask
from vvc.download.engine import download_video, resolve_destination
from vvc.download.engine_mgmt import (
    check_update,
    engine_status,
    revert_engine,
    update_engine,
)
from vvc.download.errors import friendly_error
from vvc.download.formats import (
    MODE_AUTO,
    SPEED_FAST,
    mode_ext,
    normalize_mode,
    normalize_speed,
    sanitize_title,
)
from vvc.download.info import (
    classify_url,
    fetch_stream_info,
    normalize_url,
    redact_url,
    reselect,
    summarize,
)
from vvc.download.models import DownloadError, DownloadRequest, DownloadResult, StreamInfo
from vvc.download.plan import describe_plan, plan_download
from vvc.hardware import HardwareInfo, SelfTestItem
from vvc.models import Cancelled, VVCError
from vvc.platform_utils import free_disk_bytes

from bridge.export_helpers import atomic_backup_replace

if TYPE_CHECKING:
    from bridge.handlers import BridgeContext

logger = logging.getLogger("vvc.bridge.download")

MAX_HISTORY_ENTRIES = 100
MAX_THUMB_BYTES = 2 * 1024 * 1024


def _history_path(ctx: BridgeContext) -> Path:
    return ctx.dirs.config / "downloads.json"


def _load_history(ctx: BridgeContext) -> list[dict[str, Any]]:
    hp = _history_path(ctx)
    if not hp.is_file():
        return []
    try:
        data = json.loads(hp.read_text(encoding="utf-8"))
        return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save_history(ctx: BridgeContext, entries: list[dict[str, Any]]) -> None:
    hp = _history_path(ctx)
    hp.parent.mkdir(parents=True, exist_ok=True)
    tmp = hp.with_name(f"downloads_{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(entries[:MAX_HISTORY_ENTRIES], indent=2), encoding="utf-8")
    os.replace(tmp, hp)


def _record_history(ctx: BridgeContext, info: StreamInfo | None, res: DownloadResult) -> None:
    if res.skipped:
        return
    vi = res.video_info
    entry = {
        "id": uuid.uuid4().hex[:12],
        "url": redact_url(info.url) if info else "",
        "title": (info.title if info else res.path.stem) or res.path.stem,
        "channel": info.channel if info else "",
        "site": info.site if info else "",
        "duration": float(vi.duration if vi else (info.duration if info else 0.0)),
        "width": int(vi.width if vi else (info.width if info else 0)),
        "height": int(vi.height if vi else (info.height if info else 0)),
        "fps": float(vi.fps if vi else (info.fps if info else 0.0)),
        "vcodec": str(vi.video_codec if vi else (info.vfamily if info else "")),
        "size_bytes": int(vi.size_bytes if vi else (res.path.stat().st_size if res.path.is_file() else 0)),
        "path": str(res.path),
        "thumb": str(info.thumbnail_path) if (info and info.thumbnail_path) else None,
        "created_at": time.time(),
        "missing": False,
    }
    entries = _load_history(ctx)
    entries.insert(0, entry)
    _save_history(ctx, entries[:MAX_HISTORY_ENTRIES])


def _get_cached_info(ctx: BridgeContext, url: str | None = None) -> StreamInfo | None:
    if url:
        try:
            norm = normalize_url(url)
        except DownloadError:
            norm = url
        cached = ctx.download_cache.get(norm)
        if cached is not None and cached.fresh(norm):
            return cached
        ctx.download_cache.pop(norm, None)
        return None
    for k, v in list(ctx.download_cache.items()):
        if v.fresh(k):
            return v
        ctx.download_cache.pop(k, None)
    return None


def _serialize_download_result(res: DownloadResult) -> dict[str, Any]:
    return {
        "ok": True,
        "skipped": bool(res.skipped),
        "replaced": bool(res.replaced),
        "path": str(res.path),
        "filename": res.path.name,
        "size_bytes": int(res.video_info.size_bytes if res.video_info else (res.path.stat().st_size if res.path.is_file() else 0)),
        "duration": float(res.video_info.duration if res.video_info else 0.0),
        "width": int(res.video_info.width if res.video_info else 0),
        "height": int(res.video_info.height if res.video_info else 0),
        "vcodec": str(res.video_info.video_codec if res.video_info else ""),
        "acodec": str(res.video_info.audio_codec or "" if res.video_info else ""),
        "format_mode": str(res.plan_summary.mode),
        "seconds": float(res.seconds),
        "notes": list(res.notes),
    }


def _emit_user_error(emit: Emitter, exc: BaseException) -> DownloadError:
    ue = friendly_error(exc)
    emit.item("error_detail", asdict(ue))
    return DownloadError(ue.message, code=ue.code, hint=ue.hint, action=ue.action)


def handle_download_fetch(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from bridge.handlers import RpcError

    if ctx.busy():
        raise RpcError(-32003, "Another background task is already running.")

    raw_url = str(params.get("url") or "")
    cap = params.get("cap")
    cap_int = int(cap) if isinstance(cap, int) and cap > 0 else None

    norm_url = normalize_url(raw_url)
    url_meta = classify_url(norm_url)
    cached = _get_cached_info(ctx, norm_url)

    def task(cancel: CancelToken, emit: Emitter) -> dict[str, Any]:
        try:
            info = fetch_stream_info(norm_url, cap_int, emit, cancel, cached=cached)
            ctx.download_cache.clear()
            ctx.download_cache[norm_url] = info
            summary = summarize(info)
            summary["is_playlist_url"] = bool(url_meta["is_playlist"])
            emit.item("stream_info", summary)
            return summary
        except Cancelled:
            raise
        except Exception as exc:
            logger.exception("download.fetch failed")
            raise _emit_user_error(emit, exc) from exc

    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(kind="download_fetch", target=task, bridge=ctx.bridge)
    ctx.task.start()
    return {"task_id": task_id}


def handle_download_reselect(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    raw_url = params.get("url")
    cached = _get_cached_info(ctx, str(raw_url) if raw_url else None)
    if cached is None:
        raise VVCError("No cached stream info available. Fetch the link first.")

    cap = params.get("cap")
    cap_int = int(cap) if isinstance(cap, int) and cap > 0 else None
    mode = normalize_mode(str(params.get("mode") or MODE_AUTO))
    profile = int(params.get("profile") or 3)
    speed = normalize_speed(str(params.get("speed") or SPEED_FAST))

    updated = reselect(cached, cap_int, mode)
    ctx.download_cache[cached.url] = updated
    hw = ctx.hw or HardwareInfo(
        os_name="", arch="", ffmpeg_path=Path("ffmpeg"), ffprobe_path=Path("ffprobe"),
        ffmpeg_version="", encoders=frozenset(), has_libx264=True, has_subtitles_filter=False,
        cuda_available=False, cuda_device_name="", whisper_device="cpu", whisper_compute="int8",
        h264_encoder=__import__("vvc.hardware", fromlist=["EncoderChoice"]).EncoderChoice("libx264"),
        notes=(),
    )
    req = DownloadRequest(url=updated.url, out_dir=Path("."), mode=mode, profile=profile, cap=cap_int, speed=speed)
    plan = plan_download(updated, req, hw)
    plan_sum = describe_plan(plan, updated, hw)
    return {"info": summarize(updated), "plan": asdict(plan_sum)}


def handle_download_preflight(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    folder_raw = str(params.get("folder") or "").strip()
    if not folder_raw:
        return {"ok": False, "code": "folder_required", "message": "Choose a download folder first."}

    out_dir = Path(folder_raw).expanduser()
    writable = True
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        writable = os.access(out_dir, os.W_OK)
    except OSError:
        writable = False
    if not writable:
        return {"ok": False, "code": "folder_not_writable", "message": "The chosen folder is not writable."}

    raw_url = str(params.get("url") or "")
    norm_url = normalize_url(raw_url)
    cached = _get_cached_info(ctx, norm_url)
    mode = normalize_mode(str(params.get("mode") or MODE_AUTO))
    add_height = bool(params.get("add_height_to_name", True))
    stem_raw = str(params.get("stem") or (cached.title if cached else "video"))
    stem = sanitize_title(stem_raw, fallback=(cached.video_id if cached else "video"))
    if add_height and cached and cached.height > 0:
        stem = f"{stem} [{cached.height}p]"
    ext = mode_ext(mode)
    target = out_dir / f"{stem}{ext}"
    if not target.is_file() and add_height and (not cached or cached.height <= 0):
        try:
            for p in out_dir.iterdir():
                if p.is_file() and p.name.startswith(f"{stem} [") and p.name.endswith(f"p]{ext}"):
                    target = p
                    break
        except OSError:
            pass

    exists = target.is_file()
    size_bytes = 0
    mtime_ms: int | None = None
    if exists:
        try:
            st = target.stat()
            size_bytes = int(st.st_size)
            mtime_ms = int(st.st_mtime * 1000)
        except OSError:
            pass

    est_needed = float(cached.size * 2.2 + 50e6) if cached else 50e6
    free_bytes = int(free_disk_bytes(out_dir))
    return {
        "ok": True,
        "target_path": str(target),
        "filename": target.name,
        "exists": exists,
        "size_bytes": size_bytes,
        "mtime_ms": mtime_ms,
        "free_bytes": free_bytes,
        "estimated_needed_bytes": int(est_needed),
        "enough_space": free_bytes >= est_needed,
    }


def handle_download_start(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    from bridge.handlers import RpcError

    if ctx.busy():
        raise RpcError(-32003, "Another background task is already running.")

    folder_raw = str(params.get("folder") or params.get("out_dir") or "").strip()
    if not folder_raw:
        raise DownloadError("Choose a download folder first.", code="folder_required", action="choose_folder")

    norm_url = normalize_url(str(params.get("url") or ""))
    out_dir = Path(folder_raw).expanduser()
    mode = normalize_mode(str(params.get("mode") or MODE_AUTO))
    profile = int(params.get("profile") or 3)
    cap = params.get("cap")
    cap_int = int(cap) if isinstance(cap, int) and cap > 0 else None
    speed = normalize_speed(str(params.get("speed") or SPEED_FAST))
    conflict_policy = str(params.get("conflict_policy") or "keep_both").strip().lower()
    add_height = bool(params.get("add_height_to_name", True))
    file_stem = str(params.get("file_stem") or params.get("filename") or "").strip()
    cached = _get_cached_info(ctx, norm_url)

    req = DownloadRequest(
        url=norm_url,
        out_dir=out_dir,
        file_stem=file_stem,
        mode=mode,
        profile=profile,
        cap=cap_int,
        speed=speed,
        conflict_policy=conflict_policy,
        add_height_to_name=add_height,
        cached=cached,
    )
    hw = ctx.hw

    def task(cancel: CancelToken, emit: Emitter) -> dict[str, Any]:
        try:
            from vvc.core.assets import ensure_deno_runtime, ensure_ffmpeg_tools
            from vvc.hardware import detect_hardware

            eff_hw = hw
            if eff_hw is None:
                ensure_ffmpeg_tools(ctx.dirs.bin, cancel=cancel)
                eff_hw = detect_hardware(settings=ctx.settings, force_cpu=ctx.settings.force_cpu)
                ctx.hw = eff_hw
            ensure_deno_runtime(ctx.dirs.bin, cancel=cancel)

            def _run() -> DownloadResult:
                return download_video(req, eff_hw, emit, cancel, ctx.dirs.temp)

            if conflict_policy == "replace" and cached is not None:
                stem = sanitize_title(file_stem or cached.title, fallback=cached.video_id or "video")
                if add_height and cached.height > 0:
                    stem = f"{stem} [{cached.height}p]"
                pred_target, _, _ = resolve_destination(out_dir, stem, mode_ext(mode), "replace")
                res, _replaced = atomic_backup_replace(pred_target, _run)
            else:
                res = _run()

            latest_info = _get_cached_info(ctx, norm_url) or cached
            _record_history(ctx, latest_info, res)
            return _serialize_download_result(res)
        except Cancelled:
            raise
        except Exception as exc:
            logger.exception("download.start failed")
            raise _emit_user_error(emit, exc) from exc

    task_id = ctx.next_task_id()
    ctx.active_task_id = task_id
    ctx.task = BackgroundTask(kind="download", target=task, bridge=ctx.bridge)
    ctx.task.start()
    return {"task_id": task_id}


def handle_download_thumb(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    raw_url = str(params.get("url") or "").strip()
    if not raw_url:
        return {"path": None}
    try:
        norm_url = normalize_url(raw_url)
        digest = hashlib.sha1(norm_url.encode("utf-8")).hexdigest()[:16]
        thumbs_dir = ctx.dirs.cache / "thumbs"
        thumbs_dir.mkdir(parents=True, exist_ok=True)
        out_path = thumbs_dir / f"dl_{digest}.jpg"
        if out_path.is_file() and out_path.stat().st_size > 0:
            return {"path": str(out_path)}

        req = urllib.request.Request(norm_url, headers={"User-Agent": "ViralVideoClipper/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if not ctype.startswith("image/"):
                return {"path": None}
            data = resp.read(MAX_THUMB_BYTES + 1)
        if len(data) > MAX_THUMB_BYTES or len(data) == 0:
            return {"path": None}

        with Image.open(io.BytesIO(data)) as img:
            rgb = img.convert("RGB")
            tmp = out_path.with_name(f"dl_{digest}_{uuid.uuid4().hex[:6]}.tmp")
            rgb.save(tmp, format="JPEG", quality=88)
            os.replace(tmp, out_path)
        return {"path": str(out_path)}
    except Exception:
        return {"path": None}


def handle_download_history_list(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    return {"entries": _load_history(ctx)}


def handle_download_history_verify(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    entries = _load_history(ctx)
    changed = False
    for entry in entries:
        p = Path(str(entry.get("path") or ""))
        missing = not p.is_file()
        if entry.get("missing") != missing:
            entry["missing"] = missing
            changed = True
    if changed:
        _save_history(ctx, entries)
    return {"entries": entries}


def handle_download_history_remove(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    entry_id = str(params.get("id") or "")
    entries = [e for e in _load_history(ctx) if e.get("id") != entry_id]
    _save_history(ctx, entries)
    return {"ok": True}


def handle_download_history_clear(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    _save_history(ctx, [])
    return {"ok": True}


def handle_download_engine_status(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    override = str(params.get("js_runtime_path") or "")
    return engine_status(ctx.dirs.config, js_runtime_override=override)


def handle_download_engine_check_update(_ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    base = str(params.get("pypi_base_url") or "https://pypi.org")
    allowed = {"127.0.0.1", "localhost", "::1"} if base.startswith("http://127.0.0.1") or base.startswith("http://localhost") else None
    return check_update(pypi_base_url=base, allowed_hosts=allowed)


def handle_download_engine_update(ctx: BridgeContext, params: dict[str, Any]) -> dict[str, Any]:
    base = str(params.get("pypi_base_url") or "https://pypi.org")
    allowed = {"127.0.0.1", "localhost", "::1"} if base.startswith("http://127.0.0.1") or base.startswith("http://localhost") else None
    return update_engine(ctx.dirs.config, pypi_base_url=base, allowed_hosts=allowed)


def handle_download_engine_revert(ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    return revert_engine(ctx.dirs.config)


def handle_download_engine_restart(_ctx: BridgeContext, _params: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "restart_required": True}


def extend_selftest_items(ctx: BridgeContext, items: list[SelfTestItem]) -> None:
    """Append non-fatal downloader diagnostics to selftest.run."""
    st = engine_status(ctx.dirs.config)
    items.append(
        SelfTestItem(
            name="Downloader (yt-dlp)",
            ok=bool(st["yt_dlp_version"] and st["yt_dlp_version"] != "unknown"),
            detail=f"yt-dlp {st['yt_dlp_version']} ({st['source']}), yt-dlp-ejs {st['ejs_version']}",
            fatal=False,
        )
    )
    js = st["js_runtime"]
    items.append(
        SelfTestItem(
            name="JS Runtime (Deno)",
            ok=bool(js["found"]),
            detail=(
                f"deno {js['version']} ({js['source']}) at {js['path']}"
                if js["found"]
                else "Not found — some YouTube formats may be missing without it"
            ),
            fatal=False,
        )
    )
    if ctx.hw is not None:
        has_prores = "prores_ks" in ctx.hw.encoders
        items.append(
            SelfTestItem(
                name="Downloader Encoders",
                ok=ctx.hw.has_libx264,
                detail=(
                    f"H.264: {ctx.hw.h264_encoder.name} "
                    f"({'hardware' if ctx.hw.h264_encoder.hardware else 'software'}), "
                    f"ProRes (prores_ks): {'available' if has_prores else 'missing'}"
                ),
                fatal=False,
            )
        )
    items.append(
        SelfTestItem(
            name="Downloader Network",
            ok=True,
            detail="Network reachability is not tested in offline self-test.",
            fatal=False,
        )
    )
