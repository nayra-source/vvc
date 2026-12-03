#!/usr/bin/env python3
"""Deduplicate macOS libavdevice dylibs between cv2 and av to prevent Objective-C class collision warnings."""
from __future__ import annotations

import sys
from pathlib import Path


def dedupe_macos_libavdevice(root_dir: Path) -> int:
    """Replace duplicate cv2/.dylibs/libavdevice*.dylib with symlinks to av/.dylibs/ when identical."""
    if sys.platform != "darwin":
        return 0
    cv2_dylibs = root_dir / "cv2" / ".dylibs"
    av_dylibs = root_dir / "av" / ".dylibs"
    if not cv2_dylibs.is_dir() or not av_dylibs.is_dir():
        return 0

    deduped = 0
    for av_lib in sorted(av_dylibs.glob("libavdevice*.dylib")):
        cv2_lib = cv2_dylibs / av_lib.name
        if cv2_lib.exists() or cv2_lib.is_symlink():
            if cv2_lib.is_symlink() and cv2_lib.resolve() == av_lib.resolve():
                continue
            cv2_lib.unlink()
            cv2_lib.symlink_to(Path("..") / ".." / "av" / ".dylibs" / av_lib.name)
            deduped += 1
    return deduped


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: dedupe_macos_dylibs.py <site-packages-or-_internal-dir>")
        return 2
    target = Path(sys.argv[1]).resolve()
    count = dedupe_macos_libavdevice(target)
    print(f"[dedupe_macos_dylibs] Deduplicated {count} libavdevice dylib(s) in {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
