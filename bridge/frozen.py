"""Frozen-bundle detection, resource resolution, and runtime environment setup."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

_BUNDLED_FFMPEG_INFO: dict[str, str | bool | None] | None = None


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller (or Nuitka) frozen executable."""
    return bool(getattr(sys, "frozen", False)) or "__compiled__" in globals()


def resource_dir() -> Path:
    """Return the root directory containing bundled resources."""
    env_res = os.environ.get("VVC_RESOURCES", "").strip()
    if env_res:
        p = Path(env_res)
        if p.is_dir():
            return p
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def configure_frozen_env() -> None:
    """Configure offline/TLS environment variables for the frozen sidecar."""
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    if is_frozen():
        try:
            import certifi

            ca_bundle = certifi.where()
            if ca_bundle and Path(ca_bundle).is_file():
                os.environ.setdefault("SSL_CERT_FILE", ca_bundle)
                os.environ.setdefault("REQUESTS_CA_BUNDLE", ca_bundle)
        except Exception:
            pass


def configure_bundled_ffmpeg() -> None:
    """Prepend bundled VVC_FFMPEG / VVC_FFPROBE directories to PATH without mutating user settings."""
    dirs_to_prepend: list[str] = []
    for var in ("VVC_FFMPEG", "VVC_FFPROBE"):
        val = os.environ.get(var, "").strip()
        if not val:
            continue
        p = Path(val)
        if p.is_file():
            parent = str(p.resolve().parent)
            if parent not in dirs_to_prepend:
                dirs_to_prepend.append(parent)
    if dirs_to_prepend:
        cur_parts = [x for x in os.environ.get("PATH", "").split(os.pathsep) if x]
        merged = dirs_to_prepend + [x for x in cur_parts if x not in dirs_to_prepend]
        os.environ["PATH"] = os.pathsep.join(merged)


def bundled_ffmpeg_info() -> dict[str, str | bool | None]:
    """Return metadata about bundled FFmpeg/ffprobe binaries if configured via VVC_FFMPEG/VVC_FFPROBE."""
    global _BUNDLED_FFMPEG_INFO
    if _BUNDLED_FFMPEG_INFO is not None:
        return dict(_BUNDLED_FFMPEG_INFO)

    ff_env = os.environ.get("VVC_FFMPEG", "").strip()
    fp_env = os.environ.get("VVC_FFPROBE", "").strip()
    ff_path = Path(ff_env) if ff_env else None
    fp_path = Path(fp_env) if fp_env else None
    bundled = bool(ff_path and ff_path.is_file() and fp_path and fp_path.is_file())
    version: str | None = None
    if bundled and ff_path is not None:
        try:
            res = subprocess.run(
                [str(ff_path), "-version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            first = (res.stdout or "").splitlines()[0] if res.stdout else ""
            m = re.search(r"ffmpeg version\s+([^\s-]+)", first)
            version = m.group(1) if m else (first or None)
        except Exception:
            version = None

    _BUNDLED_FFMPEG_INFO = {
        "bundled": bundled,
        "ffmpeg_path": str(ff_path) if bundled else None,
        "ffprobe_path": str(fp_path) if bundled else None,
        "version": version,
    }
    return dict(_BUNDLED_FFMPEG_INFO)
