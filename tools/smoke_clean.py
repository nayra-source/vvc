#!/usr/bin/env python3
"""Clean-environment end-to-end smoke test for zero-download auto-provisioning.

Verifies:
1. Empty app-data dir + PATH stripped of ffmpeg/homebrew/python -> app.init, assets.ensure,
   video.probe, analysis.start, export.start all succeed via auto-provisioning.
2. Output clip exists, has video+audio, 9:16 aspect, and no *_debug* file in export dir.
3. Second run with network blocked (invalid proxy) works 100% from cached app-data.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


def _clean_env(app_root: Path, *, block_network: bool = False) -> dict[str, str]:
    env: dict[str, str] = {}
    if sys.platform.startswith("win"):
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", r"C:\Windows")
        env["PATH"] = os.path.join(env["SYSTEMROOT"], "System32")
        env["APPDATA"] = str(app_root / "AppData" / "Roaming")
        env["LOCALAPPDATA"] = str(app_root / "AppData" / "Local")
        env["USERPROFILE"] = str(app_root)
        env["TEMP"] = str(app_root / "Temp")
        env["TMP"] = env["TEMP"]
    else:
        env["PATH"] = "/usr/bin:/bin"
        env["HOME"] = str(app_root)
        env["TMPDIR"] = str(app_root / "tmp")
        env["XDG_CONFIG_HOME"] = str(app_root / ".config")
        env["XDG_CACHE_HOME"] = str(app_root / ".cache")
        env["XDG_DATA_HOME"] = str(app_root / ".local" / "share")
        if sys.platform == "darwin":
            (app_root / "Library" / "Application Support").mkdir(parents=True, exist_ok=True)
            (app_root / "Library" / "Caches").mkdir(parents=True, exist_ok=True)
            (app_root / "Library" / "Logs").mkdir(parents=True, exist_ok=True)

    for d in (app_root / "tmp", app_root / "Temp"):
        d.mkdir(parents=True, exist_ok=True)

    env["VVC_NO_SYSTEM_TOOLS"] = "1"
    if block_network:
        env["HTTP_PROXY"] = "http://127.0.0.1:9"
        env["HTTPS_PROXY"] = "http://127.0.0.1:9"
        env["HF_HUB_OFFLINE"] = "1"
    return env


class _RpcClient:
    def __init__(self, cmd: list[str], env: dict[str, str], cwd: Path) -> None:
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,
            text=True,
            cwd=str(cwd),
            env=env,
        )
        self._next_id = 1
        self.events: list[dict[str, Any]] = []

    def call(self, method: str, params: dict[str, Any] | None = None, timeout_s: float = 30.0) -> dict[str, Any]:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        req_id = self._next_id
        self._next_id += 1
        line = json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}) + "\n"
        self.proc.stdin.write(line)
        self.proc.stdin.flush()

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            raw = self.proc.stdout.readline()
            if not raw:
                stderr = self.proc.stderr.read() if self.proc.stderr else ""
                raise RuntimeError(f"Bridge exited prematurely during {method}: {stderr}")
            msg = json.loads(raw)
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError(f"RPC {method} error: {msg['error']}")
                return msg.get("result", {})
            if msg.get("method") == "event":
                self.events.append(msg.get("params", {}))
        raise TimeoutError(f"Timed out waiting for RPC {method}")

    def wait_done(self, kind: str, timeout_s: float = 300.0) -> dict[str, Any]:
        assert self.proc.stdout is not None
        # Check already buffered events first
        for ev in list(self.events):
            if ev.get("type") == "done" and ev.get("kind") == kind:
                return ev
            if ev.get("type") == "error" and ev.get("kind") == kind:
                raise RuntimeError(f"Task {kind} failed: {ev}")

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            raw = self.proc.stdout.readline()
            if not raw:
                stderr = self.proc.stderr.read() if self.proc.stderr else ""
                raise RuntimeError(f"Bridge exited during {kind}: {stderr}")
            msg = json.loads(raw)
            if msg.get("method") == "event":
                ev = msg.get("params", {})
                self.events.append(ev)
                if ev.get("type") == "progress":
                    print(f"  [{ev.get('stage')}] {ev.get('fraction', 0)*100:5.1f}% {ev.get('message', '')}")
                elif ev.get("type") == "done" and ev.get("kind") == kind:
                    return ev
                elif ev.get("type") == "error" and ev.get("kind") == kind:
                    raise RuntimeError(f"Task {kind} failed: {ev}")
        raise TimeoutError(f"Timed out waiting for task {kind}")

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()


def _make_sample_video(ffmpeg_bin: str, dst: Path) -> None:
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f", "lavfi",
            "-i", "testsrc=size=1280x720:rate=30",
            "-f", "lavfi",
            "-i", "sine=frequency=440:sample_rate=16000",
            "-t", "12.0",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "96k",
            str(dst),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _verify_output(ffprobe_bin: Path, export_dir: Path) -> None:
    files = sorted(p.name for p in export_dir.iterdir())
    print(f"[smoke_clean] Exported files: {files}")
    if any("_debug" in f for f in files):
        raise AssertionError(f"Debug file leaked into export dir: {files}")
    clips = [p for p in export_dir.iterdir() if p.suffix.lower() in (".mp4", ".mov") and p.is_file()]
    if not clips:
        raise AssertionError(f"No exported clip found in {export_dir}")
    clip = clips[0]
    out = subprocess.check_output(
        [
            str(ffprobe_bin),
            "-v", "error",
            "-show_entries", "stream=codec_type,width,height",
            "-of", "json",
            str(clip),
        ],
        text=True,
    )
    info = json.loads(out)
    streams = info.get("streams", [])
    types = {s.get("codec_type") for s in streams}
    if "video" not in types or "audio" not in types:
        raise AssertionError(f"Missing video/audio stream in {clip}: {streams}")
    v_stream = next(s for s in streams if s.get("codec_type") == "video")
    w, h = int(v_stream["width"]), int(v_stream["height"])
    ratio = w / h
    if abs(ratio - 9.0 / 16.0) > 0.03:
        raise AssertionError(f"Expected 9:16 aspect, got {w}x{h} ({ratio:.3f})")
    print(f"[smoke_clean] Verified clip {clip.name}: {w}x{h} (9:16), streams={sorted(types)}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bridge-bin", default="", help="Path to frozen vvc-bridge binary")
    parser.add_argument("--python", default=sys.executable, help="Python executable if not using --bridge-bin")
    parser.add_argument("--ffmpeg", default="", help="Host ffmpeg path for generating test input only")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    cmd = [str(Path(args.bridge_bin).resolve())] if args.bridge_bin else [args.python, "-u", "-m", "bridge.server"]

    host_ffmpeg = args.ffmpeg or shutil.which("ffmpeg") or ""
    if not host_ffmpeg:
        raise SystemExit("Host ffmpeg required to generate synthetic 4s input video for smoke test")

    with tempfile.TemporaryDirectory(prefix="vvc_smoke_clean_") as td:
        td_path = Path(td)
        app_root = td_path / "appdata"
        app_root.mkdir()
        src_video = td_path / "sample.mp4"
        _make_sample_video(host_ffmpeg, src_video)
        out_dir_1 = td_path / "exports_run1"
        out_dir_2 = td_path / "exports_run2_offline"

        print("=== RUN 1: Clean app-data, stripped PATH, auto-provisioning ===")
        env1 = _clean_env(app_root, block_network=False)
        env1["VVC_FAKE_TRANSCRIBER"] = "1"
        rpc1 = _RpcClient(cmd, env1, root)
        try:
            init1 = rpc1.call("app.init")
            print(f"[run1] app.init tools_ok={init1.get('tools_ok')}")
            s1 = init1["settings"]
            s1["analysis"]["min_duration"] = 5.0
            rpc1.call("settings.set", {"settings": s1})
            rpc1.call("assets.ensure", {"include_deno": False})
            assets_res = rpc1.wait_done("assets", timeout_s=300)
            print(f"[run1] assets.ensure done: {assets_res.get('payload')}")
            assert assets_res.get("payload", {}).get("ok") is True

            probe1 = rpc1.call("video.probe", {"path": str(src_video)})
            print(f"[run1] video.probe duration={probe1.get('duration')}")

            rpc1.call("analysis.start", {"path": str(src_video)})
            ana1 = rpc1.wait_done("analyze", timeout_s=120)
            clips = ana1.get("payload", {}).get("clips", [])
            print(f"[run1] analysis.start found {len(clips)} clip(s)")
            assert len(clips) >= 1

            rpc1.call("export.start", {"settings": {"output_dir": str(out_dir_1), "ext": ".mp4", "aspect": "9:16 Vertical", "fit": "crop", "captions": False, "speaker_focus": True}})
            exp1 = rpc1.wait_done("export", timeout_s=120)
            exp1_items = exp1.get("payload") or []
            enc1 = exp1_items[0].get("encoder") if exp1_items else "unknown"
            print(f"[run1] export.start done: encoder={enc1} payload={exp1_items}")
            assert exp1_items and exp1_items[0].get("ok") is True and enc1
        finally:
            rpc1.close()

        ffprobe_prov = Path(assets_res["payload"]["ffprobe"])
        _verify_output(ffprobe_prov, out_dir_1)

        print("\n=== RUN 2: Offline-after-first-run (network blocked, cached app-data) ===")
        env2 = _clean_env(app_root, block_network=True)
        env2["VVC_FAKE_TRANSCRIBER"] = "1"
        rpc2 = _RpcClient(cmd, env2, root)
        try:
            init2 = rpc2.call("app.init")
            print(f"[run2] app.init tools_ok={init2.get('tools_ok')}")
            assert init2.get("tools_ok") is True, f"Expected tools_ok=True from cache, got {init2}"

            rpc2.call("video.probe", {"path": str(src_video)})
            rpc2.call("analysis.start", {"path": str(src_video), "force": True})
            ana2 = rpc2.wait_done("analyze", timeout_s=120)
            assert len(ana2.get("payload", {}).get("clips", [])) >= 1

            rpc2.call("export.start", {"settings": {"output_dir": str(out_dir_2), "ext": ".mp4", "aspect": "9:16 Vertical", "fit": "crop", "captions": False, "speaker_focus": True}})
            rpc2.wait_done("export", timeout_s=120)
        finally:
            rpc2.close()

        _verify_output(ffprobe_prov, out_dir_2)
        print("\n[smoke_clean] ALL CHECKS PASSED (clean provisioning + offline cached run)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
