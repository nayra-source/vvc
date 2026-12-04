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
from vvc.download.formats import MODE_AUTO  # noqa: E402
from vvc.download.info import fetch_stream_info, redact_url  # noqa: E402
from vvc.download.models import DownloadError, DownloadRequest  # noqa: E402
from vvc.hardware import detect_hardware  # noqa: E402
from vvc.models import Cancelled  # noqa: E402
from vvc.platform_utils import popen_kwargs  # noqa: E402


class _RobustHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/drop":
            self.connection.close()
            return
        if self.path == "/redirect_file":
            self.send_response(302)
            self.send_header("Location", "file:///etc/passwd")
            self.end_headers()
            return
        if self.path == "/slow_fetch":
            time.sleep(0.3)
            self.send_error(404)
            return
        super().do_GET()


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def _rss_mb() -> float:
    if resource is None:
        return 0.0
    u = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return u / (1024 * 1024) if sys.platform == "darwin" else u / 1024.0


def run_robustness() -> None:
    hw = detect_hardware()
    events: list[Event] = []
    emit = Emitter("download", events.append)

    # 1. Credential & token redaction
    red = redact_url("https://alice:secret@example.com/watch?v=123&token=abc&auth=xyz")
    assert "alice" not in red and "secret" not in red and "abc" not in red and "xyz" not in red

    with tempfile.TemporaryDirectory(prefix="vvc_robust_") as td:
        root = Path(td)
        media = root / "media"
        work_tmp = root / "tmp"
        spaced_dir = root / "folder with spaces"
        ro_dir = root / "readonly"
        media.mkdir()
        work_tmp.mkdir()
        spaced_dir.mkdir()
        ro_dir.mkdir()

        sample = media / "sample.mp4"
        subprocess.run([
            str(hw.ffmpeg_path), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=1.2:size=320x240:rate=24",
            "-c:v", "libx264", "-preset", "ultrafast", str(sample),
        ], check=True, **popen_kwargs())

        srv = _Server(("127.0.0.1", 0), functools.partial(_RobustHandler, directory=str(media)))
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        try:
            # 2. Long unicode title, illegal chars, reserved Windows name, path with spaces
            res = download_video(
                DownloadRequest(
                    url=f"{base}/sample.mp4",
                    out_dir=spaced_dir,
                    file_stem='CON "Long 🚀 Title" <bad> / chars? ' + ("x" * 160),
                    mode=MODE_AUTO,
                ),
                hw, emit, CancelToken(), work_tmp,
            )
            assert res.path.is_file() and res.path.parent == spaced_dir
            assert len(res.path.stem) <= 130

            # 3. Read-only folder rejected cleanly
            ro_dir.chmod(0o555)
            try:
                try:
                    download_video(
                        DownloadRequest(url=f"{base}/sample.mp4", out_dir=ro_dir, mode=MODE_AUTO),
                        hw, emit, CancelToken(), work_tmp,
                    )
                    raise AssertionError("Expected folder_not_writable")
                except DownloadError as exc:
                    assert exc.code == "folder_not_writable"
            finally:
                ro_dir.chmod(0o755)

            # 4. Cancel during fetch & verify stages
            tok_f = CancelToken()
            threading.Timer(0.05, tok_f.cancel).start()
            try:
                fetch_stream_info(f"{base}/slow_fetch", None, emit, tok_f)
            except (Cancelled, DownloadError):
                pass

            tok_v = CancelToken()

            def _cancel_in_verify(*_a: object, **_kw: object) -> None:
                tok_v.cancel()
                tok_v.raise_if_cancelled()

            with patch("vvc.download.engine.verify_output", side_effect=_cancel_in_verify):
                try:
                    download_video(
                        DownloadRequest(url=f"{base}/sample.mp4", out_dir=spaced_dir, file_stem="cancel_v", mode=MODE_AUTO),
                        hw, emit, tok_v, work_tmp,
                    )
                    raise AssertionError("Expected Cancelled")
                except Cancelled:
                    pass
            assert not list(work_tmp.glob("dl_*"))

            # 5. Dropped connection & redirect to file://
            for bad_ep in ("/drop", "/redirect_file"):
                try:
                    download_video(
                        DownloadRequest(url=f"{base}{bad_ep}", out_dir=spaced_dir, file_stem="bad", mode=MODE_AUTO),
                        hw, emit, CancelToken(), work_tmp,
                    )
                    raise AssertionError(f"Expected DownloadError for {bad_ep}")
                except DownloadError:
                    pass

            print(f"PASS test_download_robustness (peak_rss={_rss_mb():.1f} MB)")
        finally:
            srv.shutdown()
            srv.server_close()


def test_download_robustness_suite() -> None:
    run_robustness()


if __name__ == "__main__":
    run_robustness()
