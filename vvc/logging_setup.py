from __future__ import annotations

import importlib.metadata
import logging
import platform
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

_LOGGING_INITIALIZED: bool = False


def setup_logging(
    logs_dir: Path,
    level: int = logging.INFO,
    console: bool = True,
) -> logging.Logger:
    """Configure root logger for vvc with RotatingFileHandler and optional console output.

    Idempotent: avoids adding duplicate handlers on repeated calls.
    Falls back to console logging if logs_dir cannot be created or written to.
    """
    global _LOGGING_INITIALIZED

    logger = logging.getLogger("vvc")
    logger.setLevel(level)

    if _LOGGING_INITIALIZED:
        return logger

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler_added = False
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
        log_file = logs_dir / "vvc.log"
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=1_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        file_handler_added = True
    except OSError:
        # Fall back to console if dir is not writable
        console = True

    if console:
        # Ensure only one StreamHandler on vvc
        has_stream = any(
            isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler)
            for h in logger.handlers
        )
        if not has_stream:
            stream_handler = logging.StreamHandler(sys.stdout)
            stream_handler.setLevel(level)
            stream_handler.setFormatter(formatter)
            logger.addHandler(stream_handler)

    _LOGGING_INITIALIZED = True
    if not file_handler_added:
        logger.warning(f"Could not initialize file logging in '{logs_dir}'. Falling back to console only.")

    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced logger under the 'vvc' hierarchy."""
    return logging.getLogger(f"vvc.{name}")


def install_excepthooks() -> None:
    """Install sys.excepthook and threading.excepthook to log uncaught exceptions."""
    def _sys_excepthook(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        log = get_logger("crash")
        log.critical("Uncaught top-level exception", exc_info=(exc_type, exc_value, exc_traceback))

    def _threading_excepthook(args):
        if issubclass(args.exc_type, KeyboardInterrupt):
            return
        thread_name = args.thread.name if args.thread else "unknown"
        log = get_logger("crash")
        log.critical(
            f"Uncaught exception in thread '{thread_name}'",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _sys_excepthook
    threading.excepthook = _threading_excepthook


def get_package_version(pkg_name: str) -> str:
    """Return installed package version via importlib.metadata, or 'not installed'."""
    aliases: dict[str, list[str]] = {
        "cv2": ["opencv-python-headless", "opencv-python", "opencv-contrib-python", "opencv-contrib-python-headless"],
        "PIL": ["Pillow", "pillow"],
        "faster_whisper": ["faster-whisper"],
    }
    candidates = aliases.get(pkg_name, [pkg_name])
    for cand in candidates:
        try:
            return importlib.metadata.version(cand)
        except importlib.metadata.PackageNotFoundError:
            continue
    return "not installed"


def log_environment(logger: logging.Logger) -> None:
    """Log OS, architecture, Python version, frozen state, and dependency package versions."""
    logger.info("=== System Environment ===")
    logger.info(f"OS: {platform.system()} ({platform.release()})")
    logger.info(f"Architecture: {platform.machine()}")
    logger.info(
        f"Python: {platform.python_version()} "
        f"(sys.executable={sys.executable}, sys.frozen={bool(getattr(sys, 'frozen', False))})"
    )

    try:
        import numpy as _np

        numpy_ver = getattr(_np, "__version__", get_package_version("numpy"))
    except Exception:
        numpy_ver = get_package_version("numpy")
    logger.info(f"numpy (runtime): {numpy_ver}")

    packages = [
        "numpy",
        "scipy",
        "cv2",
        "faster_whisper",
        "ctranslate2",
        "customtkinter",
        "PIL",
        "requests",
        "vaderSentiment",
        "platformdirs",
    ]
    logger.info("=== Dependency Packages ===")
    for pkg in packages:
        ver = get_package_version(pkg)
        logger.info(f"  {pkg:16s} : {ver}")
