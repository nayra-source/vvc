from __future__ import annotations

import functools
import http.server
try:
    import resource
except ImportError:
    resource = None  # type: ignore[assignment]
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vvc.core.events import CancelToken, Emitter, Event  # noqa: E402
from vvc.download.engine import download_video  # noqa: E402
from vvc.download.formats import (  # noqa: E402
    MODE_AUTO,
    MODE_COPY,
    MODE_ORIGINAL_MKV,
    MODE_PRORES,
)
from vvc.download.models import DownloadError, DownloadRequest  # noqa: E402
from vvc.hardware import HardwareInfo, detect_hardware  # noqa: E402
from vvc.models import Cancelled  # noqa: E402
from vvc.platform_utils import popen_kwargs  # noqa: E402


class _RangeHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/404"):
            self.send_error(404, "Not Found")
            return
        if self.path.startswith("/redirect_loop"):
            self.send_response(302)
            self.send_header("Location", "/redirect_loop")
            self.end_headers()
            return
        if self.path.startswith("/slow"):
            time.sleep(0.4)
            file_path = Path(self.directory) / "h264_aac.mp4"
            self._serve_file(file_path)
            return
        super().do_GET()

    def _serve_file(self, file_path: Path) -> None:
        data = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Type", "video/mp4")
        self.end_headers()
        for i in range(0, len(data), 1024):
            self.wfile.write(data[i : i + 1024])
            self.wfile.flush()
            time.sleep(0.05)


class _ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def _gen_fixtures(media_dir: Path, ffmpeg: Path) -> None:
    specs = [
        ("h264_aac.mp4", [
            "-f", "lavfi", "-i", "testsrc=duration=1.5:size=320x240:rate=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k",
        ]),
        ("vp9_opus.webm", [
            "-f", "lavfi", "-i", "testsrc=duration=1.5:size=320x240:rate=24",
            "-f", "lavfi", "-i", "sine=frequency=520:duration=1.5",
            "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8",
            "-c:a", "libopus", "-b:a", "64k",
        ]),
        ("no_audio.mp4", [
            "-f", "lavfi", "-i", "testsrc=duration=1.2:size=320x240:rate=24",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an",
        ]),
        ("odd_dim.webm", [
            "-f", "lavfi", "-i", "testsrc=duration=1.2:size=321x241:rate=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2",
            "-c:v", "libvpx", "-c:a", "libvorbis",
        ]),
    ]
    for name, args in specs:
        out = media_dir / name
        cmd = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", *args, str(out)]
        subprocess.run(cmd, check=True, **popen_kwargs())


def _make_emitter() -> tuple[Emitter, list[Event]]:
    events: list[Event] = []
    return Emitter("download", events.append), events


def _rss_mb() -> float:
    if resource is None:
        return 0.0
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return usage / (1024 * 1024)
    return usage / 1024.0


def run_all_e2e() -> dict[str, tuple[float, float]]:
    hw: HardwareInfo = detect_hardware()
    metrics: dict[str, tuple[float, float]] = {}

    with tempfile.TemporaryDirectory(prefix="vvc_dl_e2e_") as td:
        root_tmp = Path(td)
        media_dir = root_tmp / "media"
        out_dir = root_tmp / "out"
        work_tmp = root_tmp / "tmp"
        media_dir.mkdir()
        out_dir.mkdir()
        work_tmp.mkdir()

        _gen_fixtures(media_dir, hw.ffmpeg_path)
        handler = functools.partial(_RangeHandler, directory=str(media_dir))
        server = _ThreadedHTTPServer(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"

        try:
            # 1. Auto on H.264 -> remux (.mov, h264 copy)
            emit, events = _make_emitter()
            t0 = time.monotonic()
            res_h264 = download_video(
                DownloadRequest(url=f"{base}/h264_aac.mp4", out_dir=out_dir, file_stem="h264_test", mode=MODE_AUTO),
                hw, emit, CancelToken(), work_tmp,
            )
            dt_h264 = time.monotonic() - t0
            metrics["h264_remux"] = (dt_h264, _rss_mb())
            assert res_h264.path.exists() and res_h264.path.suffix == ".mov"
            assert res_h264.video_info is not None and res_h264.video_info.video_codec == "h264"
            assert res_h264.plan_summary.mode == "copy"
            assert not list(work_tmp.glob("dl_*"))

            # 2. Auto on VP9 -> transcode to H.264 in .mov
            emit, _ = _make_emitter()
            t0 = time.monotonic()
            res_vp9 = download_video(
                DownloadRequest(url=f"{base}/vp9_opus.webm", out_dir=out_dir, file_stem="vp9_test", mode=MODE_AUTO),
                hw, emit, CancelToken(), work_tmp,
            )
            dt_vp9 = time.monotonic() - t0
            metrics["vp9_convert"] = (dt_vp9, _rss_mb())
            assert res_vp9.path.exists() and res_vp9.path.suffix == ".mov"
            assert res_vp9.video_info is not None and res_vp9.video_info.video_codec == "h264"
            assert res_vp9.plan_summary.mode == "x264"

            # 3. ProRes (if available)
            if "prores_ks" in hw.encoders:
                emit, _ = _make_emitter()
                res_pr = download_video(
                    DownloadRequest(url=f"{base}/h264_aac.mp4", out_dir=out_dir, file_stem="prores_test", mode=MODE_PRORES, profile=2),
                    hw, emit, CancelToken(), work_tmp,
                )
                assert res_pr.path.exists() and res_pr.video_info is not None
                assert res_pr.video_info.video_codec == "prores"
            else:
                print("SKIP prores: prores_ks not in hw.encoders")

            # 4. Stream Copy & Original MKV
            emit, _ = _make_emitter()
            res_cp = download_video(
                DownloadRequest(url=f"{base}/h264_aac.mp4", out_dir=out_dir, file_stem="copy_test", mode=MODE_COPY),
                hw, emit, CancelToken(), work_tmp,
            )
            assert res_cp.video_info is not None and res_cp.video_info.video_codec == "h264"

            emit, _ = _make_emitter()
            res_mkv = download_video(
                DownloadRequest(url=f"{base}/vp9_opus.webm", out_dir=out_dir, file_stem="orig_test", mode=MODE_ORIGINAL_MKV),
                hw, emit, CancelToken(), work_tmp,
            )
            assert res_mkv.path.suffix == ".mkv" and res_mkv.path.exists()

            # 5. Audio-less & Odd-dimension
            emit, _ = _make_emitter()
            res_noaud = download_video(
                DownloadRequest(url=f"{base}/no_audio.mp4", out_dir=out_dir, file_stem="noaud_test", mode=MODE_AUTO),
                hw, emit, CancelToken(), work_tmp,
            )
            assert res_noaud.video_info is not None and res_noaud.video_info.has_audio is False

            emit, _ = _make_emitter()
            res_odd = download_video(
                DownloadRequest(url=f"{base}/odd_dim.webm", out_dir=out_dir, file_stem="odd_test", mode=MODE_AUTO),
                hw, emit, CancelToken(), work_tmp,
            )
            assert res_odd.video_info is not None and res_odd.video_info.width % 2 == 0 and res_odd.video_info.height % 2 == 0

            # 6. Conflict policies: keep_both, skip, replace
            emit, _ = _make_emitter()
            r_kb = download_video(
                DownloadRequest(url=f"{base}/h264_aac.mp4", out_dir=out_dir, file_stem="h264_test", mode=MODE_AUTO, conflict_policy="keep_both"),
                hw, emit, CancelToken(), work_tmp,
            )
            assert r_kb.path != res_h264.path and r_kb.path.exists()

            emit, _ = _make_emitter()
            r_skip = download_video(
                DownloadRequest(url=f"{base}/h264_aac.mp4", out_dir=out_dir, file_stem="h264_test", mode=MODE_AUTO, conflict_policy="skip"),
                hw, emit, CancelToken(), work_tmp,
            )
            assert r_skip.skipped is True

            emit, _ = _make_emitter()
            r_rep = download_video(
                DownloadRequest(url=f"{base}/h264_aac.mp4", out_dir=out_dir, file_stem="h264_test", mode=MODE_AUTO, conflict_policy="replace"),
                hw, emit, CancelToken(), work_tmp,
            )
            assert r_rep.replaced is True and r_rep.path == res_h264.path

            # 7. Disk-space refusal
            with patch("vvc.download.engine.free_disk_bytes", return_value=1024):
                try:
                    download_video(
                        DownloadRequest(url=f"{base}/h264_aac.mp4", out_dir=out_dir, file_stem="disk_test", mode=MODE_AUTO),
                        hw, emit, CancelToken(), work_tmp,
                    )
                    raise AssertionError("Expected disk_full error")
                except DownloadError as exc:
                    assert exc.code == "disk_full"

            # 8. Cancel mid-download
            tok_dl = CancelToken()
            threading.Timer(0.15, tok_dl.cancel).start()
            try:
                download_video(
                    DownloadRequest(url=f"{base}/slow/h264_aac.mp4", out_dir=out_dir, file_stem="cancel_dl", mode=MODE_AUTO),
                    hw, emit, tok_dl, work_tmp,
                )
                raise AssertionError("Expected Cancelled")
            except Cancelled:
                pass
            assert not list(work_tmp.glob("dl_*"))
            assert not list(out_dir.glob("*.part*"))

            # 9. Cancel mid-convert
            tok_conv = CancelToken()
            from vvc.download import engine as eng_mod
            orig_run = eng_mod.run_ffmpeg

            def _cancel_in_ffmpeg(cmd, total_duration, cancel_tok, on_frac):
                cancel_tok.cancel()
                return orig_run(cmd, total_duration, cancel_tok, on_frac)

            with patch("vvc.download.engine.run_ffmpeg", side_effect=_cancel_in_ffmpeg):
                try:
                    download_video(
                        DownloadRequest(url=f"{base}/vp9_opus.webm", out_dir=out_dir, file_stem="cancel_conv", mode=MODE_AUTO),
                        hw, emit, tok_conv, work_tmp,
                    )
                    raise AssertionError("Expected Cancelled")
                except Cancelled:
                    pass
            assert not list(work_tmp.glob("dl_*"))

            # 10. Hardware encoder failure -> software retry note
            if hw.h264_encoder.hardware:
                calls = [0]

                def _fail_hw_once(cmd, total_duration, cancel_tok, on_frac):
                    calls[0] += 1
                    if calls[0] == 1:
                        raise DownloadError("simulated hw failure", code="conversion_failed")
                    return orig_run(cmd, total_duration, cancel_tok, on_frac)

                with patch("vvc.download.engine.run_ffmpeg", side_effect=_fail_hw_once):
                    r_retry = download_video(
                        DownloadRequest(url=f"{base}/vp9_opus.webm", out_dir=out_dir, file_stem="hw_retry", mode=MODE_AUTO),
                        hw, emit, CancelToken(), work_tmp,
                    )
                assert any("software libx264" in n for n in r_retry.notes)

            # 11. 404 & redirect loop -> UserError codes
            for path_suffix, expected_codes in (
                ("/404", {"private_or_removed", "extractor_broken", "download_error"}),
                ("/redirect_loop", {"extractor_broken", "timeout", "download_error"}),
            ):
                try:
                    download_video(
                        DownloadRequest(url=f"{base}{path_suffix}", out_dir=out_dir, file_stem="err_test", mode=MODE_AUTO),
                        hw, emit, CancelToken(), work_tmp,
                    )
                    raise AssertionError(f"Expected DownloadError for {path_suffix}")
                except DownloadError as exc:
                    assert exc.code in expected_codes, f"Unexpected code {exc.code}"
        finally:
            server.shutdown()
            server.server_close()

    return metrics


def test_download_e2e_suite() -> None:
    metrics = run_all_e2e()
    assert "h264_remux" in metrics and "vp9_convert" in metrics


def main() -> int:
    metrics = run_all_e2e()
    for k, (dt, rss) in metrics.items():
        print(f"BENCH {k}: {dt:.3f}s, peak_rss={rss:.1f} MB")
    print("PASS test_download_e2e_suite")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
