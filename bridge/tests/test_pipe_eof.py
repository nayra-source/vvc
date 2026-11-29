"""Verify bridge/server.py exits cleanly on stdin EOF and broken stdout pipe."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _bridge_cmd() -> tuple[list[str], dict[str, str]]:
    override = os.environ.get("VVC_BRIDGE_CMD", "").strip()
    if override:
        return [override], os.environ.copy()
    return [sys.executable, "-u", str(ROOT / "bridge" / "server.py")], {**os.environ, "PYTHONPATH": str(ROOT)}


def test_stdin_eof_exits_cleanly() -> None:
    cmd, env = _bridge_cmd()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(ROOT),
        env=env,
    )
    assert proc.stdin is not None
    proc.stdin.close()
    rc = proc.wait(timeout=10)
    assert rc == 0, f"Expected exit 0 on stdin EOF, got {rc}"


def test_broken_stdout_pipe_no_traceback() -> None:
    cmd, env = _bridge_cmd()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(ROOT),
        env=env,
    )
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdout.close()
    try:
        proc.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"cache.info","params":{}}\n')
        proc.stdin.flush()
    except OSError:
        pass
    try:
        proc.stdin.close()
    except OSError:
        pass
    rc = proc.wait(timeout=10)
    stderr_txt = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    assert "Traceback" not in stderr_txt, f"Unexpected traceback on broken pipe:\n{stderr_txt}"
    assert rc in (0, 2), f"Expected clean exit (0 or 2) on broken stdout pipe, got {rc}"


if __name__ == "__main__":
    test_stdin_eof_exits_cleanly()
    test_broken_stdout_pipe_no_traceback()
    print("PASS: bridge/tests/test_pipe_eof.py")
