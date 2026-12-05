"""Newline-delimited JSON-RPC 2.0 stdio server for Viral Video Clipper."""
from __future__ import annotations

import argparse
import errno
import json
import logging
import multiprocessing
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

from bridge.frozen import configure_bundled_ffmpeg, configure_frozen_env, is_frozen

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")

for _stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

configure_frozen_env()
configure_bundled_ffmpeg()

_STDOUT_LOCK = threading.Lock()
_PROTOCOL_OUT = sys.stdout
_PIPE_BROKEN = False
# Redirect sys.stdout -> sys.stderr so third-party prints/progress bars never corrupt JSON-RPC stdout.
sys.stdout = sys.stderr


def _emit_fatal_and_exit(message: str, hint: str) -> None:
    try:
        sys.stderr.write(f"[vvc-bridge] FATAL: {message} ({hint})\n")
        sys.stderr.flush()
    except OSError:
        pass
    try:
        payload = json.dumps(
            {"jsonrpc": "2.0", "method": "bridge.fatal", "params": {"message": message, "hint": hint}},
            separators=(",", ":"),
            ensure_ascii=False,
        )
        _PROTOCOL_OUT.write(payload + "\n")
        _PROTOCOL_OUT.flush()
    except OSError:
        pass
    raise SystemExit(1)


def _startup_error_hint(*, version_too_old: bool = False) -> str:
    if is_frozen():
        return (
            "Please reinstall Viral Video Clipper and check the log file in your "
            "ViralVideoClipper Logs folder."
        )
    if version_too_old:
        return "Select your project .venv Python 3.10–3.12 in Settings & System Setup."
    return "Ensure PYTHONPATH includes the app resources and requirements.txt is installed in .venv."


if sys.version_info < (3, 10):
    _emit_fatal_and_exit(
        f"Python {sys.version_info.major}.{sys.version_info.minor} found; Python 3.10+ required.",
        _startup_error_hint(version_too_old=True),
    )

try:
    import vvc
    from vvc.config import default_settings, save_settings
    from vvc.download.engine_mgmt import activate_engine_at_startup
    from vvc.hardware import detect_hardware, format_self_test, run_self_test, self_test_ok
    from vvc.logging_setup import install_excepthooks, log_environment, setup_logging
    from vvc.models import ToolMissingError, VVCError
    from vvc.platform_utils import get_app_dirs, kill_active_processes

    # Prepend user-updated yt-dlp engine before importing bridge.handlers (which imports yt_dlp).
    _early_cfg: Path | None = None
    for _i, _arg in enumerate(sys.argv[1:]):
        if _arg == "--config-dir" and _i + 2 < len(sys.argv):
            _early_cfg = Path(sys.argv[_i + 2]).resolve()
            break
    activate_engine_at_startup(_early_cfg or get_app_dirs().config)

    from bridge.handlers import HANDLERS, BridgeContext, RpcError
except Exception as exc:
    _emit_fatal_and_exit(
        f"Failed to import backend: {exc}",
        _startup_error_hint(),
    )


def _write_message(msg: dict[str, Any]) -> None:
    global _PIPE_BROKEN
    if _PIPE_BROKEN:
        return
    line = json.dumps(msg, separators=(",", ":"), ensure_ascii=False)
    with _STDOUT_LOCK:
        if _PIPE_BROKEN:
            return
        try:
            _PROTOCOL_OUT.write(line + "\n")
            _PROTOCOL_OUT.flush()
        except BrokenPipeError:
            _PIPE_BROKEN = True
            kill_active_processes()
            os._exit(2)
        except OSError as exc:
            if exc.errno in (errno.EPIPE, errno.EINVAL):
                _PIPE_BROKEN = True
                kill_active_processes()
                os._exit(2)
            raise


def _send_notification(method: str, params: dict[str, Any]) -> None:
    _write_message({"jsonrpc": "2.0", "method": method, "params": params})


def _send_response(req_id: Any, result: Any) -> None:
    _write_message({"jsonrpc": "2.0", "id": req_id, "result": result})


def _send_error(req_id: Any, code: int, message: str, data: Any = None) -> None:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    _write_message({"jsonrpc": "2.0", "id": req_id, "error": err})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vvc-bridge", description="VVC JSON-RPC 2.0 sidecar")
    parser.add_argument("--version", action="version", version=f"%(prog)s {vvc.__version__}")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--reset-settings", action="store_true")
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    parser.add_argument("--cpu", action="store_true")
    parser.add_argument("--ffmpeg", default=None)
    parser.add_argument("--ffprobe", default=None)
    parser.add_argument("--config-dir", default=None)
    args = parser.parse_args(argv)

    # Keep stdout strictly protocol-only by routing Python prints/logs to stderr
    sys.stdout = sys.stderr

    dirs = get_app_dirs()
    try:
        cutoff = time.time() - 12 * 3600
        if os.path.isdir(dirs.temp):
            for entry in os.scandir(dirs.temp):
                try:
                    if entry.is_dir() and entry.name.startswith("dl_") and entry.stat().st_mtime < cutoff:
                        shutil.rmtree(entry.path, ignore_errors=True)
                    elif entry.is_file() and (entry.name.endswith(".part") or entry.stat().st_mtime < cutoff):
                        os.unlink(entry.path)
                except OSError:
                    pass
    except OSError:
        pass
    log_lvl = getattr(logging, args.log_level.upper(), logging.INFO)
    logger = setup_logging(dirs.logs, level=log_lvl, console=False)
    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    logging.getLogger().addHandler(stderr_handler)
    install_excepthooks()
    log_environment(logger)

    if args.reset_settings:
        save_settings(default_settings(), dirs.config)
        sys.stderr.write(f"Settings reset in {dirs.config}\n")
        return 0

    if args.self_test:
        hw = detect_hardware()
        report = run_self_test(hw, dirs)
        sys.stderr.write(format_self_test(report) + "\n")
        return 0 if self_test_ok(report) else 1

    ctx = BridgeContext(
        notify_fn=_send_notification,
        config_dir=args.config_dir,
        force_cpu=bool(args.cpu),
        ffmpeg_override=args.ffmpeg,
        ffprobe_override=args.ffprobe,
    )
    try:
        from bridge.task_handlers import cleanup_preview_cache_async

        cleanup_preview_cache_async(ctx.dirs.cache)
    except Exception:
        pass
    logger.info("VVC bridge server ready on stdio")

    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue

            req_id: Any = None
            try:
                req = json.loads(line)
                if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
                    _send_error(None, -32600, "Invalid JSON-RPC 2.0 request.")
                    continue
                req_id = req.get("id")
                method = req.get("method")
                params = req.get("params") or {}
                if not isinstance(method, str) or not isinstance(params, dict):
                    _send_error(req_id, -32600, "Invalid method or params.")
                    continue

                handler = HANDLERS.get(method)
                if handler is None:
                    _send_error(req_id, -32601, f"Method not found: {method}")
                    continue

                result = handler(ctx, params)
                if req_id is not None:
                    _send_response(req_id, result)
            except json.JSONDecodeError as exc:
                _send_error(None, -32700, f"Parse error: {exc}")
            except RpcError as exc:
                if req_id is not None:
                    _send_error(req_id, exc.code, exc.message, exc.data)
            except ToolMissingError as exc:
                logger.warning("Tool missing in RPC handler '%s': %s", method, exc)
                if req_id is not None:
                    from vvc.errors import map_exception

                    friendly = map_exception(exc)
                    _send_error(req_id, -32002, friendly.user_message, friendly.to_dict())
            except VVCError as exc:
                logger.warning("User error in RPC handler '%s': %s", method, exc)
                if req_id is not None:
                    from vvc.errors import map_exception

                    friendly = map_exception(exc)
                    _send_error(req_id, -32001, friendly.user_message, friendly.to_dict())
            except Exception as exc:
                logger.exception("Unhandled error in RPC handler '%s'", method)
                if req_id is not None:
                    from vvc.errors import map_exception

                    friendly = map_exception(exc)
                    _send_error(req_id, -32603, friendly.user_message, friendly.to_dict())
    finally:
        ctx.shutdown()
        kill_active_processes()

    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
