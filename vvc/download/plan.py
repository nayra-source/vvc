from __future__ import annotations

from vvc.download.formats import (
    AAC_BITRATE,
    H264_SOFTWARE,
    MODE_COPY,
    MODE_ORIGINAL_MKV,
    MODE_PRORES,
    MOV_COPY_AUDIO,
    PRORES_MBPS_2160P30,
    PRORES_NAMES,
    SPEED_BALANCED,
    SPEED_FAST,
    normalize_mode,
    normalize_speed,
)
from vvc.download.models import DownloadRequest, Plan, PlanSummary, StreamInfo
from vvc.hardware import HardwareInfo


def make_plan(
    mode: str,
    vfamily: str,
    afamily: str,
    has_audio: bool,
    hdr: bool,
    profile: int = 3,
    speed: str = SPEED_FAST,
) -> Plan:
    """Decide video/audio actions for the chosen format mode."""
    norm_mode = normalize_mode(mode)
    norm_speed = normalize_speed(speed)
    if norm_mode == MODE_ORIGINAL_MKV:
        return Plan(
            video="original_mkv",
            audio="original" if has_audio else "none",
            profile=profile,
            speed=norm_speed,
            ext=".mkv",
        )
    if norm_mode == MODE_PRORES:
        return Plan(
            video="prores",
            audio="pcm" if has_audio else "none",
            profile=profile,
            speed=norm_speed,
            ext=".mov",
        )
    audio = ("copy" if afamily in MOV_COPY_AUDIO else "aac") if has_audio else "none"
    if norm_mode == MODE_COPY or vfamily in ("h264", "hevc"):
        return Plan(
            video="copy",
            audio=audio,
            profile=profile,
            speed=norm_speed,
            ext=".mov",
        )
    if hdr:
        return Plan(
            video="prores",
            audio="pcm" if has_audio else "none",
            profile=profile,
            hdr_forced=True,
            speed=norm_speed,
            ext=".mov",
        )
    return Plan(
        video="x264",
        audio=audio,
        profile=profile,
        speed=norm_speed,
        ext=".mov",
    )


def plan_download(info: StreamInfo, request: DownloadRequest, hw: HardwareInfo) -> Plan:
    """Build a Plan from StreamInfo and DownloadRequest."""
    _ = hw
    return make_plan(
        mode=request.mode,
        vfamily=info.vfamily,
        afamily=info.afamily,
        has_audio=info.has_audio,
        hdr=info.hdr,
        profile=request.profile,
        speed=request.speed,
    )


def h264_choice(
    speed: str,
    hw: HardwareInfo,
    width: int,
    height: int,
    fps: float,
    software_only: bool = False,
) -> tuple[str, list[str], bool]:
    """Pick H.264 encoder args using verified HardwareInfo.h264_encoder when Fast."""
    norm_speed = normalize_speed(speed)
    preset, crf, _mbps = H264_SOFTWARE.get(norm_speed, H264_SOFTWARE[SPEED_BALANCED])
    if norm_speed == SPEED_FAST and not software_only and hw.h264_encoder.hardware:
        enc = hw.h264_encoder.name
        bitrate = int(
            min(max(max(width, 1) * max(height, 1) * (fps or 30.0) * 0.16, 8e6), 120e6)
        )
        if enc == "h264_videotoolbox":
            return (
                "H.264 hardware encode (VideoToolbox)",
                [
                    "-c:v", "h264_videotoolbox",
                    "-b:v", str(bitrate),
                    "-profile:v", "high",
                    "-pix_fmt", "yuv420p",
                ],
                True,
            )
        if enc == "h264_nvenc":
            return (
                "H.264 hardware encode (NVENC)",
                [
                    "-c:v", "h264_nvenc",
                    "-preset", "p5",
                    "-rc", "vbr",
                    "-cq", "19",
                    "-b:v", "0",
                    "-profile:v", "high",
                    "-pix_fmt", "yuv420p",
                ],
                True,
            )
        if enc in ("h264_qsv", "h264_amf"):
            return (
                f"H.264 hardware encode ({enc})",
                ["-c:v", enc, "-b:v", str(bitrate), "-pix_fmt", "yuv420p"],
                True,
            )
    return (
        f"H.264 transcode (libx264, CRF {crf}, {preset}, yuv420p)",
        ["-c:v", "libx264", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p"],
        False,
    )


def estimate_output_bytes(plan: Plan, info: StreamInfo) -> float:
    """Estimate final output file size in bytes."""
    if plan.video in ("copy", "original_mkv"):
        return info.size
    dur = info.duration
    if dur <= 0:
        return info.size * 4.0
    w = max(info.width, 1)
    h = max(info.height, 1)
    scale = (w * h / (3840.0 * 2160.0)) * ((info.fps or 30.0) / 29.97)
    if plan.video == "prores":
        mbps = PRORES_MBPS_2160P30.get(plan.profile, 707)
        return dur * mbps * 1e6 / 8.0 * scale
    mbps = H264_SOFTWARE.get(plan.speed, H264_SOFTWARE[SPEED_BALANCED])[2]
    return max(info.size, dur * mbps * 1e6 / 8.0 * scale)


def describe_plan(plan: Plan, info: StreamInfo, hw: HardwareInfo) -> PlanSummary:
    """Return a structured PlanSummary for UI and DownloadResult."""
    video_map = {
        "original_mkv": "Original MKV (no conversion)",
        "copy": "Video copied untouched (-c:v copy)",
        "x264": h264_choice(
            plan.speed,
            hw,
            info.width or 1920,
            info.height or 1080,
            info.fps or 30.0,
        )[0],
        "prores": f"{PRORES_NAMES.get(plan.profile, 'ProRes 422')} (10-bit)",
    }
    audio_map = {
        "original": "Audio untouched",
        "copy": "Audio copied",
        "aac": f"Audio to AAC {AAC_BITRATE}",
        "pcm": "Audio to PCM 24-bit",
        "none": "No audio track",
    }
    warnings: list[str] = []
    if plan.hdr_forced:
        warnings.append("HDR source detected: ProRes 422 is used to preserve 10-bit color.")
    est_bytes = estimate_output_bytes(plan, info)
    dur = max(info.duration, 0.0)
    if plan.video in ("copy", "original_mkv"):
        est_seconds = max(1.0, dur * 0.03) if dur else 2.0
    elif plan.video == "x264" and hw.h264_encoder.hardware and plan.speed == SPEED_FAST:
        est_seconds = max(2.0, dur * 0.25) if dur else 5.0
    else:
        est_seconds = max(3.0, dur * 1.1) if dur else 10.0

    return PlanSummary(
        video_action=video_map[plan.video],
        audio_action=audio_map[plan.audio],
        est_bytes=est_bytes,
        est_seconds=est_seconds,
        warnings=tuple(warnings),
        mode=plan.video,
        ext=plan.ext,
    )
