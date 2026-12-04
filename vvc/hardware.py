from __future__ import annotations

import platform
import subprocess
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vvc.logging_setup import get_logger, get_package_version
from vvc.models import VVCError
from vvc.platform_utils import (
    get_app_dirs,
    os_name,
    popen_kwargs,
    require_tools,
)

if TYPE_CHECKING:
    from vvc.config import AppSettings

log = get_logger("hardware")


# --------------------------------------------------------------------------- #
# Data Classes
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class EncoderChoice:
    name: str  # "libx264" | "h264_nvenc" | "h264_videotoolbox" | "h264_qsv" | "h264_amf" | "h264_vaapi"
    input_args: tuple[str, ...] = ()  # placed BEFORE -i (e.g. ("-vaapi_device","/dev/dri/renderD128"))
    filter_suffix: str = ""  # appended to the -vf chain (e.g. "format=nv12,hwupload" for vaapi)
    hardware: bool = False


@dataclass(frozen=True)
class HardwareInfo:
    os_name: str
    arch: str
    ffmpeg_path: Path
    ffprobe_path: Path
    ffmpeg_version: str
    encoders: frozenset[str]
    has_libx264: bool
    has_subtitles_filter: bool
    cuda_available: bool
    cuda_device_name: str
    whisper_device: str
    whisper_compute: str  # ("cuda","float16") or ("cpu","int8")
    h264_encoder: EncoderChoice  # best VERIFIED h264 encoder, else libx264
    notes: tuple[str, ...]

    def summary(self) -> str:
        """Multi-line human summary for UI/CLI."""
        lines = [
            "Hardware & Runtime Summary:",
            f"  OS / Arch       : {self.os_name} ({self.arch})",
            f"  FFmpeg          : {self.ffmpeg_version} at {self.ffmpeg_path}",
            f"  FFprobe         : at {self.ffprobe_path}",
            f"  H.264 Encoder   : {self.h264_encoder.name} (hardware={self.h264_encoder.hardware})",
            f"  Subtitles Filter: {'available' if self.has_subtitles_filter else 'missing (captions disabled)'}",
            f"  CUDA Available  : {self.cuda_available} ({self.cuda_device_name or 'none'})",
            f"  Whisper Device  : {self.whisper_device} ({self.whisper_compute})",
        ]
        if self.notes:
            lines.append("  Notes:")
            for n in self.notes:
                lines.append(f"    - {n}")
        return "\n".join(lines)


@dataclass(frozen=True)
class SelfTestItem:
    name: str
    ok: bool
    detail: str
    fatal: bool


# --------------------------------------------------------------------------- #
# CUDA & Hardware Detection Helpers
# --------------------------------------------------------------------------- #
def _prepare_cuda_libs() -> None:
    """Pre-load or configure DLL search paths for pip nvidia-* wheels (Windows/Linux)."""
    if sys.platform == "darwin":
        return

    search_dirs: list[Path] = []
    try:
        import site

        for sp in site.getsitepackages():
            p = Path(sp)
            if p not in search_dirs:
                search_dirs.append(p)
    except Exception:
        pass

    for p_str in sys.path:
        p = Path(p_str)
        if p not in search_dirs:
            search_dirs.append(p)

    if sys.platform.startswith("win"):
        import os

        for sp in search_dirs:
            nvidia_dir = sp / "nvidia"
            if nvidia_dir.is_dir():
                for sub in nvidia_dir.iterdir():
                    bin_dir = sub / "bin"
                    if bin_dir.is_dir():
                        try:
                            os.add_dll_directory(str(bin_dir))
                        except Exception:
                            pass
                        cur_path = os.environ.get("PATH", "")
                        if str(bin_dir) not in cur_path:
                            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{cur_path}"

    elif sys.platform.startswith("linux"):
        import ctypes

        for sp in search_dirs:
            nvidia_dir = sp / "nvidia"
            if nvidia_dir.is_dir():
                for sub in nvidia_dir.iterdir():
                    lib_dir = sub / "lib"
                    if lib_dir.is_dir():
                        for so_file in lib_dir.glob("*.so*"):
                            try:
                                ctypes.CDLL(str(so_file), mode=ctypes.RTLD_GLOBAL)
                            except Exception:
                                pass


def _query_gpu_name() -> str:
    """Best-effort GPU name query via nvidia-smi with 5s timeout."""
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5.0,
            **popen_kwargs(),
        )
        if proc.returncode == 0:
            first_line = proc.stdout.strip().splitlines()
            if first_line:
                return first_line[0].strip()
    except Exception:
        pass
    return ""


def _query_ffmpeg_version(ffmpeg: Path) -> str:
    """Extract FFmpeg version string from ffmpeg -version."""
    try:
        proc = subprocess.run(
            [str(ffmpeg), "-version"],
            capture_output=True,
            text=True,
            timeout=10.0,
            **popen_kwargs(),
        )
        if proc.returncode == 0:
            lines = proc.stdout.splitlines()
            if lines:
                return lines[0].strip()
    except Exception as exc:
        log.warning(f"Failed to query ffmpeg version: {exc}")
    return "unknown"


def _query_ffmpeg_encoders(ffmpeg: Path) -> frozenset[str]:
    """Parse available encoders from ffmpeg -hide_banner -encoders."""
    encoders: set[str] = set()
    try:
        proc = subprocess.run(
            [str(ffmpeg), "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=10.0,
            **popen_kwargs(),
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                line = line.strip()
                # Encoder lines start with flags like ' V..... libx264 ...'
                parts = line.split()
                if len(parts) >= 2 and len(parts[0]) == 6:
                    encoders.add(parts[1].lower())
    except Exception as exc:
        log.warning(f"Failed to query ffmpeg encoders: {exc}")
    return frozenset(encoders)


def _query_ffmpeg_filters(ffmpeg: Path) -> frozenset[str]:
    """Parse available filters from ffmpeg -hide_banner -filters."""
    filters: set[str] = set()
    try:
        proc = subprocess.run(
            [str(ffmpeg), "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=10.0,
            **popen_kwargs(),
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                parts = line.strip().split()
                # Filter lines look like: ' .. subtitles  V->V  Render text...'
                # The filter name is the token right before the I/O descriptor (containing '->')
                for i, p in enumerate(parts):
                    if "->" in p and i > 0:
                        filters.add(parts[i - 1].lower())
                        break
    except Exception as exc:
        log.warning(f"Failed to query ffmpeg filters: {exc}")
    return frozenset(filters)


# --------------------------------------------------------------------------- #
# Hardware Detection and Verification
# --------------------------------------------------------------------------- #
def test_encoder(ffmpeg: Path, choice: EncoderChoice | str, timeout: float = 20.0) -> tuple[bool, str]:
    """Perform a real 1-frame test encode to verify encoder works on the current machine."""
    if isinstance(choice, str):
        choice = EncoderChoice(name=choice)
    cmd = [str(ffmpeg), "-hide_banner", "-loglevel", "error"]
    cmd.extend(choice.input_args)
    cmd.extend(["-f", "lavfi", "-i", "color=c=black:s=640x360:d=0.2"])
    if choice.filter_suffix:
        cmd.extend(["-vf", choice.filter_suffix])
    cmd.extend(["-frames:v", "1", "-c:v", choice.name, "-f", "null", "-"])

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            **popen_kwargs(),
        )
        if proc.returncode == 0:
            return (True, "OK")
        err = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
        return (False, err)
    except Exception as exc:
        return (False, str(exc))


def detect_hardware(
    settings: AppSettings | None = None,
    force_cpu: bool = False,
) -> HardwareInfo:
    """Probe system hardware, FFmpeg capabilities, and available H.264 encoders.

    Raises:
        ToolMissingError: If FFmpeg or FFprobe cannot be found.
        VVCError: If no usable H.264 encoder is available.
    """
    effective_force_cpu = force_cpu or (settings.force_cpu if settings else False)
    ffmpeg_override = settings.ffmpeg_override if settings else ""
    ffprobe_override = settings.ffprobe_override if settings else ""

    ffmpeg_path, ffprobe_path = require_tools(ffmpeg_override, ffprobe_override)
    current_os = os_name()
    arch = platform.machine()
    ffmpeg_version = _query_ffmpeg_version(ffmpeg_path)
    encoders = _query_ffmpeg_encoders(ffmpeg_path)
    filters = _query_ffmpeg_filters(ffmpeg_path)
    has_libx264 = "libx264" in encoders
    has_subtitles_filter = "subtitles" in filters

    notes: list[str] = []

    # 1. CUDA & Whisper Device Selection
    _prepare_cuda_libs()
    gpu_name = _query_gpu_name()

    cuda_available = False
    if current_os == "macos":
        whisper_device = "cpu"
        whisper_compute = "int8"
        notes.append("faster-whisper has no Metal/MPS backend; using CPU int8")
    else:
        if not effective_force_cpu:
            try:
                import ctranslate2

                cuda_available = bool(ctranslate2.get_cuda_device_count() > 0)
            except Exception:
                cuda_available = False

        if cuda_available and not effective_force_cpu:
            whisper_device = "cuda"
            whisper_compute = "float16"
        else:
            whisper_device = "cpu"
            whisper_compute = "int8"

    # 2. H.264 Encoder Candidates by OS
    candidates: list[EncoderChoice] = []
    if current_os == "windows":
        candidates = [
            EncoderChoice("h264_nvenc", hardware=True),
            EncoderChoice("h264_qsv", hardware=True),
            EncoderChoice("h264_amf", hardware=True),
        ]
    elif current_os == "linux":
        candidates = [
            EncoderChoice("h264_nvenc", hardware=True),
            EncoderChoice("h264_qsv", hardware=True),
        ]
        dri_dir = Path("/") / "dev" / "dri"
        if dri_dir.is_dir():
            for vaapi_dev in sorted(dri_dir.glob("renderD*")):
                if vaapi_dev.exists():
                    candidates.append(
                        EncoderChoice(
                            "h264_vaapi",
                            input_args=("-vaapi_device", str(vaapi_dev)),
                            filter_suffix="format=nv12,hwupload",
                            hardware=True,
                        )
                    )
    elif current_os == "macos":
        candidates = [
            EncoderChoice("h264_videotoolbox", hardware=True),
        ]

    # Test listed candidate encoders in preference order
    chosen_encoder: EncoderChoice | None = None
    for cand in candidates:
        if cand.name.lower() in encoders:
            ok, msg = test_encoder(ffmpeg_path, cand)
            if ok:
                chosen_encoder = cand
                notes.append(f"Hardware encoder verified: {cand.name}")
                break
            else:
                notes.append(f"Hardware encoder {cand.name} listed but test encode failed: {msg}")

    if chosen_encoder is None:
        if has_libx264:
            chosen_encoder = EncoderChoice("libx264", hardware=False)
            notes.append("Using software encoder libx264")
        else:
            raise VVCError("No usable H.264 encoder found (neither hardware encoders nor libx264 work).")

    return HardwareInfo(
        os_name=current_os,
        arch=arch,
        ffmpeg_path=ffmpeg_path,
        ffprobe_path=ffprobe_path,
        ffmpeg_version=ffmpeg_version,
        encoders=encoders,
        has_libx264=has_libx264,
        has_subtitles_filter=has_subtitles_filter,
        cuda_available=cuda_available,
        cuda_device_name=gpu_name,
        whisper_device=whisper_device,
        whisper_compute=whisper_compute,
        h264_encoder=chosen_encoder,
        notes=tuple(notes),
    )


# --------------------------------------------------------------------------- #
# Self-Test Implementation
# --------------------------------------------------------------------------- #
def run_self_test(hw: HardwareInfo | None = None, dirs: Any = None) -> list[SelfTestItem]:
    """Execute complete runtime environment self-test.

    Each check is individually guarded so one failure never blocks the remaining checks.
    """
    items: list[SelfTestItem] = []

    # 1. Python >= 3.10
    try:
        py_ok = sys.version_info >= (3, 10)
        items.append(
            SelfTestItem(
                name="Python >= 3.10",
                ok=py_ok,
                detail=f"{platform.python_version()} ({sys.executable})",
                fatal=True,
            )
        )
    except Exception:
        items.append(SelfTestItem("Python >= 3.10", False, traceback.format_exc(), True))

    # 2. Tkinter (non-fatal; only needed for legacy Tk GUI)
    try:
        import tkinter

        tk_ver = getattr(tkinter, "TkVersion", "unknown")
        items.append(SelfTestItem("tkinter", True, f"TkVersion: {tk_ver}", False))
    except Exception:
        items.append(SelfTestItem("tkinter", False, traceback.format_exc(), False))

    # 3. NumPy array op
    try:
        import numpy as np

        arr = np.array([1, 2, 3], dtype=np.int32)
        assert int(arr.sum()) == 6
        items.append(SelfTestItem("numpy", True, f"v{np.__version__}", True))
    except Exception:
        items.append(SelfTestItem("numpy", False, traceback.format_exc(), True))

    # 4. SciPy STFT
    try:
        import numpy as np
        import scipy
        import scipy.signal

        zeros = np.zeros(16000, dtype=np.float32)
        f, t, zxx = scipy.signal.stft(zeros, fs=16000)
        assert zxx.size > 0
        items.append(SelfTestItem("scipy.signal.stft", True, f"v{scipy.__version__}", True))
    except Exception:
        items.append(SelfTestItem("scipy.signal.stft", False, traceback.format_exc(), True))

    # 5. OpenCV & FaceDetectorYN (non-fatal)
    try:
        from vvc.media.cv2_utils import suppress_opencv_warnings

        suppress_opencv_warnings()
        import cv2

        has_yn = hasattr(cv2, "FaceDetectorYN")
        cv_ver = getattr(cv2, "__version__", "unknown")
        detail = f"v{cv_ver}, FaceDetectorYN: {has_yn}"
        items.append(SelfTestItem("opencv (FaceDetectorYN)", has_yn, detail, False))
    except Exception:
        items.append(SelfTestItem("opencv (FaceDetectorYN)", False, traceback.format_exc(), False))

    # 6. faster-whisper & ctranslate2
    try:
        import ctranslate2
        import faster_whisper

        fw_ver = getattr(faster_whisper, "__version__", get_package_version("faster_whisper"))
        ct_ver = getattr(ctranslate2, "__version__", get_package_version("ctranslate2"))
        items.append(SelfTestItem("faster-whisper & ctranslate2", True, f"fw: {fw_ver}, ct2: {ct_ver}", True))
    except Exception:
        items.append(SelfTestItem("faster-whisper & ctranslate2", False, traceback.format_exc(), True))

    # 7. vaderSentiment
    try:
        from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

        analyzer = SentimentIntensityAnalyzer()
        score = analyzer.polarity_scores("this is great")["compound"]
        assert score > 0
        items.append(SelfTestItem("vaderSentiment", True, f"polarity score: {score:.3f}", True))
    except Exception:
        items.append(SelfTestItem("vaderSentiment", False, traceback.format_exc(), True))

    # 8. customtkinter (non-fatal; only needed for legacy Tk GUI)
    try:
        import customtkinter

        items.append(SelfTestItem("customtkinter", True, f"v{customtkinter.__version__}", False))
    except Exception:
        items.append(SelfTestItem("customtkinter", False, traceback.format_exc(), False))

    # 9. Pillow
    try:
        from PIL import Image

        img = Image.new("RGB", (10, 10))
        assert img.size == (10, 10)
        items.append(SelfTestItem("Pillow", True, f"v{getattr(Image, '__version__', 'ok')}", True))
    except Exception:
        items.append(SelfTestItem("Pillow", False, traceback.format_exc(), True))

    # 10. requests
    try:
        import requests

        req_ver = getattr(requests, "__version__", get_package_version("requests"))
        items.append(SelfTestItem("requests", True, f"v{req_ver}", True))
    except Exception:
        items.append(SelfTestItem("requests", False, traceback.format_exc(), True))

    # 11. platformdirs
    try:
        import platformdirs

        cache_test = platformdirs.user_cache_path("ViralVideoClipper")
        items.append(SelfTestItem("platformdirs", True, f"v{platformdirs.__version__} ({cache_test})", True))
    except Exception:
        items.append(SelfTestItem("platformdirs", False, traceback.format_exc(), True))

    # 12. FFmpeg & FFprobe runnable
    try:
        if hw is not None:
            ffmpeg_p, ffprobe_p = hw.ffmpeg_path, hw.ffprobe_path
        else:
            ffmpeg_p, ffprobe_p = require_tools()
        items.append(SelfTestItem("ffmpeg & ffprobe runnable", True, f"{ffmpeg_p.name}, {ffprobe_p.name}", True))
    except Exception:
        items.append(SelfTestItem("ffmpeg & ffprobe runnable", False, traceback.format_exc(), True))

    # 13. H.264 encoder available
    try:
        if hw is None:
            hw_probed = detect_hardware()
            enc_name = hw_probed.h264_encoder.name
        else:
            enc_name = hw.h264_encoder.name
        items.append(SelfTestItem("H.264 encoder available", True, f"encoder: {enc_name}", True))
    except Exception:
        items.append(SelfTestItem("H.264 encoder available", False, traceback.format_exc(), True))

    # 14. Hardware encoder verified (info, non-fatal)
    try:
        if hw is None:
            hw_probed = detect_hardware()
            hw_enc = hw_probed.h264_encoder
        else:
            hw_enc = hw.h264_encoder
        if hw_enc.hardware:
            items.append(SelfTestItem("hardware acceleration", True, f"accelerated via {hw_enc.name}", False))
        else:
            items.append(SelfTestItem("hardware acceleration", True, "software libx264 (no hw accelerator)", False))
    except Exception:
        items.append(SelfTestItem("hardware acceleration", False, traceback.format_exc(), False))

    # 15. Subtitles filter (non-fatal)
    try:
        has_sub = hw.has_subtitles_filter if hw is not None else False
        if has_sub:
            items.append(SelfTestItem("subtitles filter (libass)", True, "available", False))
        else:
            items.append(SelfTestItem("subtitles filter (libass)", False, "missing; captions disabled", False))
    except Exception:
        items.append(SelfTestItem("subtitles filter (libass)", False, traceback.format_exc(), False))

    # 16. App directories writable (fatal)
    try:
        app_dirs = get_app_dirs()
        for _name, d in [
            ("config", app_dirs.config),
            ("cache", app_dirs.cache),
            ("logs", app_dirs.logs),
            ("models", app_dirs.models),
            ("temp", app_dirs.temp),
        ]:
            test_file = d / ".write_test"
            test_file.write_text("test", encoding="utf-8")
            test_file.unlink(missing_ok=True)
        items.append(SelfTestItem("app directories writable", True, "all dirs writable", True))
    except Exception:
        items.append(SelfTestItem("app directories writable", False, traceback.format_exc(), True))

    return items


def self_test_ok(items: list[SelfTestItem]) -> bool:
    """Return True if all fatal self-test items passed."""
    return not any(item.fatal and not item.ok for item in items)


def format_self_test(items: list[SelfTestItem]) -> str:
    """Format self-test results and package versions into a readable report."""
    lines = ["=== VVC Self-Test Report ==="]
    for item in items:
        if item.ok:
            tag = "[PASS]"
        elif not item.fatal:
            tag = "[WARN]"
        else:
            tag = "[FAIL]"
        lines.append(f"  {tag:6s} {item.name:<32s} : {item.detail}")

    all_passed = self_test_ok(items)
    status_str = "SUCCESS (All required components passed)" if all_passed else "FAILURE (Required components missing)"
    lines.append(f"\nSelf-Test Overall Status: {status_str}")

    lines.append("\n=== Installed Package Versions ===")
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
    for pkg in packages:
        ver = get_package_version(pkg)
        lines.append(f"  {pkg:<20s} : {ver}")

    return "\n".join(lines)
