#!/usr/bin/env python3
"""
Viral Video Clipper — 100% Local AI Video Clipper & Reframer

Usage:
    python main.py                  # Launch desktop UI
    python main.py --self-test      # Run headless system & dependency self-test
    python main.py --probe PATH     # Probe video metadata as JSON and exit
    python main.py --version        # Print version and exit
    python main.py --reset-settings # Reset configuration to defaults
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import os
import sys
import tkinter as tk

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
from pathlib import Path
from tkinter import messagebox

if sys.version_info < (3, 10):  # noqa: UP036
    sys.exit(
        f"Viral Video Clipper requires Python 3.10 or higher.\n"
        f"You are running Python {sys.version_info.major}.{sys.version_info.minor}."
    )

import vvc
from vvc.config import default_settings, load_settings, save_settings
from vvc.hardware import detect_hardware, format_self_test, run_self_test, self_test_ok
from vvc.logging_setup import install_excepthooks, log_environment, setup_logging
from vvc.platform_utils import get_app_dirs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="viral-video-clipper",
        description="Viral Video Clipper — 100% offline desktop AI video clipper & reframer.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {vvc.__version__}")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run headless system, hardware, and dependency diagnostics and exit.",
    )
    parser.add_argument(
        "--reset-settings",
        action="store_true",
        help="Reset user configuration files to factory defaults.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Set terminal and file logging verbosity.",
    )
    parser.add_argument("--probe", metavar="PATH", help="Probe video metadata, print JSON, and exit.")
    parser.add_argument("--input", metavar="PATH", help="Preload an input video path.")
    parser.add_argument("--cpu", action="store_true", help="Force CPU execution for Whisper & encoding.")
    parser.add_argument("--ffmpeg", metavar="PATH", help="Override path to ffmpeg executable.")
    parser.add_argument("--ffprobe", metavar="PATH", help="Override path to ffprobe executable.")
    parser.add_argument("--config-dir", metavar="PATH", help="Override configuration directory.")

    args = parser.parse_args(argv)

    dirs = get_app_dirs()
    if args.config_dir:
        cfg_dir = Path(args.config_dir).resolve()
        cfg_dir.mkdir(parents=True, exist_ok=True)
        dirs = dataclasses.replace(dirs, config=cfg_dir)

    log_lvl = getattr(logging, args.log_level.upper(), logging.INFO)
    logger = setup_logging(dirs.logs, level=log_lvl, console=not bool(args.probe))
    install_excepthooks()
    log_environment(logger)

    if args.reset_settings:
        save_settings(default_settings(), dirs.config)
        print(f"Settings successfully reset to defaults in {dirs.config}")
        return 0

    settings = load_settings(dirs.config)
    if args.cpu:
        settings.force_cpu = True
    if args.ffmpeg:
        settings.ffmpeg_override = args.ffmpeg
    if args.ffprobe:
        settings.ffprobe_override = args.ffprobe
    if args.input:
        in_path = str(Path(args.input).resolve())
        settings.recent_videos = [in_path] + [p for p in settings.recent_videos if p != in_path][:7]
    if args.cpu or args.ffmpeg or args.ffprobe or args.input:
        save_settings(settings, dirs.config)

    if args.probe:
        from vvc.media.probe import probe

        hw = detect_hardware(settings=settings, force_cpu=settings.force_cpu)
        try:
            info = probe(hw.ffprobe_path, Path(args.probe).resolve())
            print(json.dumps(dataclasses.asdict(info), indent=2, default=str))
            return 0
        except Exception as exc:
            print(f"Probe failed: {exc}", file=sys.stderr)
            return 1

    if args.self_test:
        hw = detect_hardware(settings=settings, force_cpu=settings.force_cpu)
        report = run_self_test(hw, dirs)
        print(format_self_test(report))
        return 0 if self_test_ok(report) else 1

    try:
        from vvc.gui.app import run_app
        return run_app()
    except ImportError:
        print("Legacy Tk GUI is not installed. Start the Electron Studio UI with: cd app && npm run dev")
        return 0
    except Exception as exc:
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror("Viral Video Clipper Startup Error", f"Fatal startup error:\n\n{exc}")
            root.destroy()
        except Exception:
            pass
        raise


if __name__ == "__main__":
    sys.exit(main())
