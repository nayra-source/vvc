from __future__ import annotations

import atexit
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import platformdirs

from vvc.config import KNOWN_EXTS
from vvc.logging_setup import get_logger
from vvc.models import ToolMissingError

log = get_logger("platform")

_NUM = re.compile(r"^\d+(?:\.\d*)?$|^\.\d+$")
_ILLEGAL_FILENAME_CHARS = re.compile(r'[\<\>\:"/\\\|\?\*\x00-\x1f]')
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}

_ACTIVE_PROCESSES: set[subprocess.Popen[Any]] = set()


def register_process(proc: subprocess.Popen[Any]) -> None:
    """Register an active subprocess for tracking and central cleanup."""
    _ACTIVE_PROCESSES.add(proc)


def unregister_process(proc: subprocess.Popen[Any]) -> None:
    """Unregister a finished subprocess."""
    _ACTIVE_PROCESSES.discard(proc)


def kill_active_processes() -> None:
    """Terminate and reap any running tracked subprocesses."""
    for proc in list(_ACTIVE_PROCESSES):
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except Exception:
            pass
    _ACTIVE_PROCESSES.clear()


atexit.register(kill_active_processes)


def purge_stale_temp(temp_dir: Path, max_age_hours: float = 24.0) -> None:
    """Purge temporary directories and files older than max_age_hours."""
    if not temp_dir.exists() or not temp_dir.is_dir():
        return
    cutoff = time.time() - (max_age_hours * 3600.0)
    for entry in temp_dir.iterdir():
        try:
            mtime = entry.stat().st_mtime
            if mtime < cutoff:
                if entry.is_dir():
                    shutil.rmtree(entry, ignore_errors=True)
                else:
                    entry.unlink(missing_ok=True)
        except Exception:
            pass


@dataclass(frozen=True)
class AppDirs:
    config: Path
    cache: Path
    logs: Path
    models: Path
    temp: Path
    bin: Path


def get_app_dirs() -> AppDirs:
    """Return standard platform directories for Viral Video Clipper, ensuring they exist."""
    import tempfile

    app_name = "ViralVideoClipper"
    config_dir = Path(platformdirs.user_config_path(appname=app_name))
    cache_dir = Path(platformdirs.user_cache_path(appname=app_name))
    logs_dir = Path(platformdirs.user_log_path(appname=app_name))
    data_dir = Path(platformdirs.user_data_path(appname=app_name))
    models_dir = data_dir / "models"
    bin_dir = data_dir / "bin"
    temp_dir = cache_dir / "tmp"

    try:
        for d in (config_dir, cache_dir, logs_dir, models_dir, bin_dir, temp_dir):
            d.mkdir(parents=True, exist_ok=True)
            probe = d / ".write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
    except OSError:
        base: Path
        try:
            base = Path.home() / ".vvc"
            base.mkdir(parents=True, exist_ok=True)
            probe = base / ".write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError:
            base = Path(tempfile.gettempdir()) / "ViralVideoClipper"
            base.mkdir(parents=True, exist_ok=True)

        config_dir = base / "config"
        cache_dir = base / "cache"
        logs_dir = base / "logs"
        models_dir = base / "models"
        bin_dir = base / "bin"
        temp_dir = cache_dir / "tmp"

        for d in (config_dir, cache_dir, logs_dir, models_dir, bin_dir, temp_dir):
            d.mkdir(parents=True, exist_ok=True)

    return AppDirs(
        config=config_dir,
        cache=cache_dir,
        logs=logs_dir,
        models=models_dir,
        temp=temp_dir,
        bin=bin_dir,
    )


def assets_dir() -> Path:
    """Return the bundled ``assets`` directory across source, PyInstaller, and Nuitka builds."""
    candidates: list[Path] = []

    # 1. PyInstaller bundle (_MEIPASS)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        mp = Path(meipass)
        candidates.append(mp / "assets")
        candidates.append(mp)

    # 2. Nuitka / generic frozen executable directories
    if getattr(sys, "frozen", False) or "__compiled__" in globals():
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "assets")
        candidates.append(exe_dir.parent / "assets")
        candidates.append(exe_dir.parent / "Resources" / "assets")
        candidates.append(Path(__file__).resolve().parent.parent / "assets")
        candidates.append(exe_dir)

    # 3. Development source checkout
    candidates.append(Path(__file__).resolve().parent.parent / "assets")

    for cand in candidates:
        if cand.is_dir():
            return cand
    return candidates[-1]


def bundled_models_dir() -> Path | None:
    """Return the bundled ``models`` directory if present (frozen app or build/models)."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        mp = Path(meipass)
        candidates.append(mp / "models")
    if getattr(sys, "frozen", False) or "__compiled__" in globals():
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([
            exe_dir / "models",
            exe_dir.parent / "models",
            exe_dir.parent / "Resources" / "models",
        ])
    candidates.append(assets_dir().parent / "models")
    candidates.append(Path(__file__).resolve().parent.parent / "build" / "models")
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def resolve_bundled_whisper_model(model_name: str, models_root: Path | None = None) -> Path | None:
    """Locate a pre-bundled faster-whisper model directory (containing model.bin) for offline use."""
    root = models_root if models_root is not None else bundled_models_dir()
    if root is None or not root.is_dir():
        return None
    model_dir = root / model_name
    if not model_dir.is_dir():
        return None
    if (model_dir / "model.bin").is_file():
        return model_dir
    for hit in model_dir.rglob("model.bin"):
        if hit.is_file():
            return hit.parent
    return None


def asset_path(filename: str) -> Path | None:
    """Locate an asset file in ``assets_dir()`` (with source-root fallback)."""
    primary = assets_dir() / filename
    if primary.is_file():
        return primary
    root_fallback = Path(__file__).resolve().parent.parent / filename
    if root_fallback.is_file():
        return root_fallback
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        mp_file = Path(meipass) / filename
        if mp_file.is_file():
            return mp_file
    return None


def os_name() -> str:
    """Return normalized OS identifier: 'windows' | 'macos' | 'linux'."""
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def popen_kwargs() -> dict:
    """Subprocess keyword arguments to prevent opening console windows on Windows."""
    if sys.platform.startswith("win"):
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return {"creationflags": creationflags}
    return {}


def extra_search_dirs() -> list[Path]:
    """Return standard executable search directories where ffmpeg/ffprobe often reside."""
    if os.environ.get("VVC_NO_SYSTEM_TOOLS") == "1":
        return []
    current_os = os_name()
    if current_os == "macos":
        return [
            Path("/") / "opt" / "homebrew" / "bin",
            Path("/") / "usr" / "local" / "bin",
            Path("/") / "opt" / "local" / "bin",
            Path("/") / "usr" / "bin",
        ]
    if current_os == "linux":
        return [
            Path("/") / "usr" / "local" / "bin",
            Path("/") / "usr" / "bin",
            Path("/") / "snap" / "bin",
            Path.home() / ".local" / "bin",
        ]

    # Windows
    candidates: list[Path] = []
    pf = os.environ.get("ProgramFiles")
    if pf:
        candidates.append(Path(pf) / "ffmpeg" / "bin")
    localapp = os.environ.get("LOCALAPPDATA")
    if localapp:
        candidates.append(Path(localapp) / "Microsoft" / "WinGet" / "Links")
    candidates.append(Path("C:") / "ffmpeg" / "bin")
    candidates.append(Path.home() / "scoop" / "shims")
    program_data = os.environ.get("ProgramData")
    if program_data:
        candidates.append(Path(program_data) / "chocolatey" / "bin")
    else:
        candidates.append(Path("C:") / "ProgramData" / "chocolatey" / "bin")
    return candidates


def _is_executable(p: Path) -> bool:
    if not p.is_file():
        return False
    if sys.platform.startswith("win"):
        return p.suffix.lower() in {".exe", ".bat", ".cmd", ""}
    return os.access(p, os.X_OK)


def resolve_tool(name: str, override: str = "", override_path: Path | None = None) -> Path | None:
    """Locate executable tool in override path, system PATH, or platform extra search dirs."""
    if override_path:
        override = str(override_path)
    if override:
        p = Path(override)
        if p.is_file() and _is_executable(p):
            return p.resolve()
        if p.is_dir():
            names = [f"{name}.exe", name] if sys.platform.startswith("win") else [name]
            for n in names:
                cand = p / n
                if cand.is_file() and _is_executable(cand):
                    return cand.resolve()

    if os.environ.get("VVC_NO_SYSTEM_TOOLS") != "1":
        found = shutil.which(name)
        if found:
            p = Path(found)
            if p.is_file() and _is_executable(p):
                return p.resolve()

    names = [f"{name}.exe", name] if sys.platform.startswith("win") else [name]
    try:
        app_bin = get_app_dirs().bin
        for n in names:
            cand = app_bin / n
            if cand.is_file() and _is_executable(cand):
                return cand.resolve()
    except Exception:
        pass

    for search_dir in extra_search_dirs():
        for n in names:
            cand = search_dir / n
            if cand.is_file() and _is_executable(cand):
                return cand.resolve()

    return None


def require_tools(ffmpeg_override: str = "", ffprobe_override: str = "") -> tuple[Path, Path]:
    """Resolve ffmpeg and ffprobe paths or raise ToolMissingError with per-OS install instructions."""
    ff_ovr = ffmpeg_override.strip() or os.environ.get("VVC_FFMPEG", "").strip()
    fp_ovr = ffprobe_override.strip() or os.environ.get("VVC_FFPROBE", "").strip()
    ffmpeg = resolve_tool("ffmpeg", ff_ovr)
    ffprobe = resolve_tool("ffprobe", fp_ovr)
    missing: list[str] = []
    if not ffmpeg:
        missing.append("ffmpeg")
    if not ffprobe:
        missing.append("ffprobe")

    if missing:
        current_os = os_name()
        if current_os == "macos":
            hint = "Install with Homebrew: 'brew install ffmpeg'"
        elif current_os == "linux":
            hint = "Install with apt: 'sudo apt update && sudo apt install ffmpeg'"
        else:
            hint = "Install with winget: 'winget install Gyan.FFmpeg' or chocolatey: 'choco install ffmpeg'"
        searched_path = os.environ.get("PATH", "")
        raise ToolMissingError(
            f"Required tool(s) {', '.join(missing)} not found on your system.\n{hint}\nSearched PATH: {searched_path}"
        )

    assert ffmpeg is not None and ffprobe is not None
    return ffmpeg, ffprobe


def open_path(path: Path) -> None:
    """Open a file or folder using system default application; logs errors and never raises."""
    try:
        current_os = os_name()
        if current_os == "windows":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif current_os == "macos":
            subprocess.run(["open", str(path)], **popen_kwargs(), check=False)
        else:
            subprocess.run(["xdg-open", str(path)], **popen_kwargs(), check=False)
    except Exception as exc:
        log.warning(f"Failed to open path '{path}': {exc}")


def reveal_in_folder(path: Path) -> None:
    """Reveal a file or folder in the OS file manager; logs errors and never raises."""
    try:
        resolved = path.resolve()
        current_os = os_name()
        if current_os == "windows":
            subprocess.run(["explorer", f"/select,{resolved}"], **popen_kwargs(), check=False)
        elif current_os == "macos":
            subprocess.run(["open", "-R", str(resolved)], **popen_kwargs(), check=False)
        else:
            target = resolved.parent if resolved.is_file() else resolved
            subprocess.run(["xdg-open", str(target)], **popen_kwargs(), check=False)
    except Exception as exc:
        log.warning(f"Failed to reveal path '{path}': {exc}")


def free_disk_bytes(path: Path) -> int:
    """Return free disk space in bytes for the nearest existing ancestor of path."""
    p = path.resolve()
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def safe_filename(name: str, max_len: int = 80) -> str:
    """Sanitize filename by stripping illegal characters, reserved Windows names, and trailing dots/spaces."""
    cleaned = _ILLEGAL_FILENAME_CHARS.sub("_", name)
    cleaned = cleaned.strip(". ")
    if not cleaned:
        cleaned = "unnamed"

    stem = Path(cleaned).stem
    suffix = Path(cleaned).suffix
    if stem.upper() in _RESERVED_NAMES:
        cleaned = f"_{cleaned}"

    if len(cleaned) > max_len:
        stem = Path(cleaned).stem
        suffix = Path(cleaned).suffix
        allowed_stem = max(1, max_len - len(suffix))
        cleaned = f"{stem[:allowed_stem]}{suffix}"

    return cleaned or "unnamed"


def unique_path(path: Path) -> Path:
    """Ensure path is unique by appending numerical suffixes (_2, _3, ...) if it exists."""
    if not path.exists():
        return path
    parent = path.parent
    stem = path.stem
    suffix = path.suffix
    counter = 2
    while True:
        candidate = parent / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def force_ext(path: Path, ext: str) -> Path:
    """Return path with selected extension, replacing known video extension if present."""
    suffix = path.suffix.lower()
    if suffix == ext:
        return path
    if suffix in KNOWN_EXTS:
        return path.with_suffix(ext)
    return path.with_name(path.name + ext)


def fmt_time(t: float) -> str:
    """Seconds -> HH:MM:SS.mmm (ported from clip/video_clipper.py)."""
    ms = round(max(t, 0.0) * 1000)
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def fmt_hms(t: float) -> str:
    """Seconds -> HH:MM:SS (ported from clip/video_clipper.py)."""
    s = int(round(max(t, 0.0)))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def fmt_duration(t: float) -> str:
    """Format duration in seconds as M:SS or H:MM:SS."""
    return fmt_hms(t)


def fmt_size(num_bytes: int | float) -> str:
    """Format byte size into human readable string (KB, MB, GB)."""
    val = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(val) < 1024.0:
            return f"{val:3.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} PB"


def fmt_eta(seconds: float) -> str:
    """Format remaining seconds as H:MM:SS or M:SS (ported from clip/video_clipper.py)."""
    s = max(int(seconds), 0)
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_time(text: str) -> float:
    """Parse SS, SS.mmm, MM:SS, MM:SS.mmm, HH:MM:SS, HH:MM:SS.mmm into float seconds."""
    s = text.strip().replace(",", ".")
    parts = s.split(":")
    if not s or len(parts) > 3 or not all(_NUM.match(p) for p in parts):
        raise ValueError(text)
    values = [float(p) for p in parts]
    if len(values) > 1 and any(v >= 60 for v in values[1:]):
        raise ValueError(text)
    total = 0.0
    for v in values:
        total = total * 60 + v
    return total
