from __future__ import annotations

import functools
import hashlib
import http.server
import io
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vvc.hardware import detect_hardware  # noqa: E402
from vvc.platform_utils import popen_kwargs  # noqa: E402


def _make_fake_wheel(version: str, *, zip_slip: bool = False, corrupt: bool = False) -> bytes:
    if corrupt:
        return b"not-a-valid-zip-file"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if zip_slip:
            zf.writestr("../evil.txt", "pwned")
        zf.writestr("yt_dlp/__init__.py", "from . import version\nclass YoutubeDL:\n    def __init__(self, *a, **kw): pass\n")
        zf.writestr("yt_dlp/version.py", f'__version__ = "{version}"\n')
        zf.writestr(
            "yt_dlp/utils.py",
            "class YoutubeDLError(Exception): pass\n"
            "class DownloadError(YoutubeDLError): pass\n"
            "class ExtractorError(YoutubeDLError): pass\n"
            "class GeoRestrictedError(ExtractorError): pass\n"
            "class UnsupportedError(ExtractorError): pass\n"
            "class UnavailableVideoError(YoutubeDLError): pass\n"
            "class ContentTooShortError(YoutubeDLError): pass\n"
            "class PostProcessingError(YoutubeDLError): pass\n",
        )
        zf.writestr("yt_dlp/networking/__init__.py", "")
        zf.writestr("yt_dlp/networking/exceptions.py", "class RequestError(Exception): pass\n")
        zf.writestr(
            f"yt_dlp-{version}.dist-info/METADATA",
            f"Metadata-Version: 2.1\nName: yt-dlp\nVersion: {version}\n",
        )
    return buf.getvalue()


class _BridgeTestServer(http.server.SimpleHTTPRequestHandler):
    pypi_state: dict[str, Any] = {}

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/thumb.png":
            img = Image.new("RGB", (64, 48), color=(0, 171, 228))
            out = io.BytesIO()
            img.save(out, format="PNG")
            data = out.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path == "/thumb_text":
            data = b"not an image"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path == "/thumb_huge.png":
            data = b"\x89PNG" + b"0" * (2 * 1024 * 1024 + 512)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path == "/slow.mp4":
            p = Path(self.directory) / "sample.mp4"
            data = p.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            for i in range(0, len(data), 1024):
                self.wfile.write(data[i : i + 1024])
                self.wfile.flush()
                time.sleep(0.05)
            return
        if self.path == "/pypi/yt-dlp/json":
            st = self.pypi_state
            payload = json.dumps({
                "info": {"version": st["version"]},
                "urls": [{
                    "packagetype": "bdist_wheel",
                    "filename": f"yt_dlp-{st['version']}-py3-none-any.whl",
                    "url": f"{st['base']}/wheels/yt_dlp.whl",
                    "digests": {"sha256": st["sha256"]},
                }],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if self.path == "/wheels/yt_dlp.whl":
            data = self.pypi_state["wheel_bytes"]
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()


class _ThreadedServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


class _RpcClient:
    def __init__(self, config_dir: Path) -> None:
        self.config_dir = config_dir
        self._id = 0
        self.events: list[dict[str, Any]] = []
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT)
        env["PYTHONUNBUFFERED"] = "1"
        bridge_cmd = os.environ.get("VVC_BRIDGE_CMD", "").strip()
        cmd = (
            [bridge_cmd, "--config-dir", str(config_dir)]
            if bridge_cmd
            else [sys.executable, "-u", str(ROOT / "bridge" / "server.py"), "--config-dir", str(config_dir)]
        )
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
            **popen_kwargs(),
        )

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._id += 1
        req_id = self._id
        msg = json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}})
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(msg + "\n")
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                stderr = self.proc.stderr.read() if self.proc.stderr else ""
                raise RuntimeError(f"Bridge EOF waiting for {method}. stderr={stderr}")
            obj = json.loads(line)
            if obj.get("method") == "event":
                self.events.append(obj["params"])
                continue
            if obj.get("id") == req_id:
                if "error" in obj:
                    raise RuntimeError(f"RPC_ERR {obj['error']['code']}: {obj['error']['message']}")
                return obj["result"]

    def wait_task_done(self, task_id: str, timeout: float = 20.0) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        deadline = time.monotonic() + timeout
        assert self.proc.stdout is not None
        while time.monotonic() < deadline:
            for ev in list(self.events):
                if ev.get("task_id") == task_id:
                    collected.append(ev)
                    self.events.remove(ev)
                    if ev.get("type") in ("done", "error"):
                        return collected
            line = self.proc.stdout.readline()
            if not line:
                break
            obj = json.loads(line)
            if obj.get("method") == "event":
                ev = obj["params"]
                if ev.get("task_id") == task_id:
                    collected.append(ev)
                    if ev.get("type") in ("done", "error"):
                        return collected
                else:
                    self.events.append(ev)
        raise TimeoutError(f"Timed out waiting for task {task_id}")

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def run_all() -> None:
    hw = detect_hardware()
    with tempfile.TemporaryDirectory(prefix="vvc_bridge_dl_") as td:
        root = Path(td)
        cfg_dir = root / "config"
        media_dir = root / "media"
        out_dir = root / "out"
        cfg_dir.mkdir()
        media_dir.mkdir()
        out_dir.mkdir()

        subprocess.run([
            str(hw.ffmpeg_path), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=1.2:size=320x240:rate=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", str(media_dir / "sample.mp4"),
        ], check=True, **popen_kwargs())

        handler = functools.partial(_BridgeTestServer, directory=str(media_dir))
        server = _ThreadedServer(("127.0.0.1", 0), handler)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        threading.Thread(target=server.serve_forever, daemon=True).start()

        client = _RpcClient(cfg_dir)
        try:
            init_res = client.call("app.init", {"client_version": "1.0.0", "protocol_version": 1})
            assert init_res["tools_ok"] is True

            # 1. selftest.run includes downloader items
            st = client.call("selftest.run")
            names = {i["name"] for i in st["items"]}
            assert "Downloader (yt-dlp)" in names
            assert "JS Runtime (Deno)" in names
            assert "Downloader Network" in names

            # 2. fetch -> reselect -> preflight -> start -> history
            f_task = client.call("download.fetch", {"url": f"{base}/sample.mp4"})
            f_evs = client.wait_task_done(f_task["task_id"])
            assert f_evs[-1]["type"] == "done" and not f_evs[-1]["cancelled"]

            res_sel = client.call("download.reselect", {"url": f"{base}/sample.mp4", "cap": 720, "mode": "auto"})
            assert res_sel["info"]["title"] and res_sel["plan"]["ext"] == ".mov"

            pf_empty = client.call("download.preflight", {"url": f"{base}/sample.mp4", "folder": ""})
            assert pf_empty["ok"] is False and pf_empty["code"] == "folder_required"

            pf_ok = client.call("download.preflight", {"url": f"{base}/sample.mp4", "folder": str(out_dir), "stem": "clip1"})
            assert pf_ok["ok"] is True and pf_ok["enough_space"] is True

            d_task = client.call("download.start", {
                "url": f"{base}/sample.mp4", "folder": str(out_dir), "file_stem": "clip1",
                "mode": "auto", "add_height_to_name": True,
            })
            d_evs = client.wait_task_done(d_task["task_id"])
            assert d_evs[-1]["type"] == "done" and d_evs[-1]["payload"]["ok"] is True
            saved = Path(d_evs[-1]["payload"]["path"])
            assert saved.is_file()

            # History list -> verify after delete -> remove
            hist = client.call("download.history.list")["entries"]
            assert len(hist) == 1 and hist[0]["missing"] is False
            saved.unlink()
            ver = client.call("download.history.verify")["entries"]
            assert ver[0]["missing"] is True
            client.call("download.history.remove", {"id": ver[0]["id"]})
            assert client.call("download.history.list")["entries"] == []

            # 3. BusyError + cancel mid-download + replace restores original on cancel
            existing = out_dir / "keepme [240p].mov"
            existing.write_bytes(b"ORIGINAL_DATA")
            c_task = client.call("download.start", {
                "url": f"{base}/slow.mp4", "folder": str(out_dir), "file_stem": "keepme",
                "mode": "auto", "conflict_policy": "replace",
            })
            try:
                client.call("download.start", {"url": f"{base}/sample.mp4", "folder": str(out_dir)})
                raise AssertionError("Expected BusyError")
            except RuntimeError as exc:
                assert "RPC_ERR -32003" in str(exc)

            time.sleep(0.15)
            client.call("download.cancel")
            c_evs = client.wait_task_done(c_task["task_id"])
            assert c_evs[-1]["type"] == "done" and c_evs[-1]["cancelled"] is True
            assert existing.read_bytes() == b"ORIGINAL_DATA"
            assert not list(Path(init_res["dirs"]["temp"]).glob("dl_*"))

            # 4. Thumbnails: valid, non-image, oversize
            t_ok = client.call("download.thumb", {"url": f"{base}/thumb.png"})
            assert t_ok["path"] and Path(t_ok["path"]).is_file()
            assert client.call("download.thumb", {"url": f"{base}/thumb_text"})["path"] is None
            assert client.call("download.thumb", {"url": f"{base}/thumb_huge.png"})["path"] is None

            # 5. Engine status & local fake PyPI update/verify/zip-slip/revert
            est = client.call("download.engine.status")
            assert est["source"] == "bundled"

            bad_whl = _make_fake_wheel("9999.0.0", corrupt=True)
            _BridgeTestServer.pypi_state = {
                "base": base, "version": "9999.0.0", "wheel_bytes": bad_whl,
                "sha256": hashlib.sha256(bad_whl).hexdigest(),
            }
            try:
                client.call("download.engine.update", {"pypi_base_url": base})
                raise AssertionError("Expected corrupt zip error")
            except RuntimeError:
                pass

            slip_whl = _make_fake_wheel("9999.0.0", zip_slip=True)
            _BridgeTestServer.pypi_state = {
                "base": base, "version": "9999.0.0", "wheel_bytes": slip_whl,
                "sha256": hashlib.sha256(slip_whl).hexdigest(),
            }
            try:
                client.call("download.engine.update", {"pypi_base_url": base})
                raise AssertionError("Expected zip-slip error")
            except RuntimeError:
                pass

            good_whl = _make_fake_wheel("9999.1.1")
            _BridgeTestServer.pypi_state = {
                "base": base, "version": "9999.1.1", "wheel_bytes": good_whl,
                "sha256": "0" * 64,
            }
            try:
                client.call("download.engine.update", {"pypi_base_url": base})
                raise AssertionError("Expected sha256 error")
            except RuntimeError:
                pass
            assert not (cfg_dir / "engines" / "active.json").exists()

            _BridgeTestServer.pypi_state["sha256"] = hashlib.sha256(good_whl).hexdigest()
            upd = client.call("download.engine.update", {"pypi_base_url": base})
            assert upd["ok"] is True and upd["version"] == "9999.1.1"
            client.close()

            # Respawn sidecar to verify active.json activation
            client = _RpcClient(cfg_dir)
            client.call("app.init", {"client_version": "1.0.0", "protocol_version": 1})
            est2 = client.call("download.engine.status")
            assert est2["yt_dlp_version"] == "9999.1.1" and est2["source"] == "user-updated"

            client.call("download.engine.revert")
            client.close()
            client = _RpcClient(cfg_dir)
            client.call("app.init", {"client_version": "1.0.0", "protocol_version": 1})
            est3 = client.call("download.engine.status")
            assert est3["source"] == "bundled"
        finally:
            client.close()
            server.shutdown()
            server.server_close()


def test_download_bridge_suite() -> None:
    run_all()


if __name__ == "__main__":
    run_all()
    print("PASS test_download_bridge_suite")
