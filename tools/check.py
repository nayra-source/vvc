#!/usr/bin/env python3
"""Contract and sanity verification tool.

Runs compileall, ruff, pyright, and smoke tests, reporting a summary table.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path


def run_step(name: str, cmd: list[str], cwd: Path) -> tuple[bool, float, str]:
    t0 = time.time()
    try:
        res = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
        )
        elapsed = time.time() - t0
        output = (res.stdout + "\n" + res.stderr).strip()
        return (res.returncode == 0, elapsed, output)
    except Exception as exc:
        elapsed = time.time() - t0
        return (False, elapsed, str(exc))


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    py = sys.executable

    steps = [
        ("compileall", [py, "-m", "compileall", "-q", "vvc", "main.py", "tests"]),
        ("ruff", [py, "-m", "ruff", "check", "."]),
        ("pyright", [py, "-m", "pyright"]),
        ("smoke_test --quick", [py, str(root / "tests" / "smoke_test.py"), "--quick"]),
        ("download_unit", [py, str(root / "tests" / "download" / "test_download_unit.py")]),
        ("download_e2e", [py, str(root / "tests" / "download" / "test_download_e2e.py")]),
    ]

    print("=" * 70)
    print(" Viral Video Clipper — Static & Dynamic Verification")
    print("=" * 70)

    results: list[tuple[str, bool, float, str]] = []
    any_failed = False

    for name, cmd in steps:
        ok, elapsed, out = run_step(name, cmd, root)
        status_str = "PASS" if ok else "FAIL"
        print(f"[{status_str:4s}] {name:<25} ({elapsed:6.2f}s)")
        if not ok:
            any_failed = True
        results.append((name, ok, elapsed, out))

    print("-" * 70)
    print(f"Summary: {sum(1 for _, ok, _, _ in results if ok)}/{len(results)} passed.")
    print("=" * 70)

    if any_failed:
        print("\nFailure Details:")
        for name, ok, _, out in results:
            if not ok:
                print(f"\n--- {name} output ---")
                print(out)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
