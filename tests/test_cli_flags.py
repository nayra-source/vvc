"""Tests for main.py CLI flags and non-fatal tkinter/customtkinter self-test items."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_cli_flags_and_self_test() -> None:
    from vvc.hardware import detect_hardware, run_self_test
    from vvc.platform_utils import get_app_dirs

    # 1. tkinter and customtkinter must be non-fatal in run_self_test
    dirs = get_app_dirs()
    hw = detect_hardware()
    report = run_self_test(hw, dirs)
    by_name = {item.name: item for item in report}
    assert by_name["tkinter"].fatal is False
    assert by_name["customtkinter"].fatal is False

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        vid = tmp_path / "cli_probe.mp4"
        subprocess.run(
            [
                hw.ffmpeg_path,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x240:rate=30:duration=2",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                str(vid),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        # 2. --probe <video> prints valid VideoInfo JSON and exits 0
        res_ok = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--probe", str(vid)],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )
        assert res_ok.returncode == 0, res_ok.stderr
        parsed = json.loads(res_ok.stdout)
        assert parsed["width"] == 320
        assert parsed["height"] == 240

        # 3. --probe nonexistent exits 1
        res_bad = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--probe", str(tmp_path / "missing.mp4")],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )
        assert res_bad.returncode == 1

        # 4. --cpu --config-dir --self-test exits 0 and writes settings in config-dir
        cfg_dir = tmp_path / "cfg"
        res_cfg = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--cpu", "--config-dir", str(cfg_dir), "--self-test"],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )
        assert res_cfg.returncode == 0, res_cfg.stdout + res_cfg.stderr
        assert (cfg_dir / "settings.json").is_file()


if __name__ == "__main__":
    test_cli_flags_and_self_test()
    print("PASS: tests/test_cli_flags.py")
