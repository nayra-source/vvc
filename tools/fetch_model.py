#!/usr/bin/env python3
"""Pre-download Whisper and Light-ASD models into build/models for offline-first builds."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="base")
    parser.add_argument("--asd", action="store_true", help="Also pre-download Light-ASD weights")
    args = parser.parse_args()

    models_root = ROOT / "build" / "models"
    out_dir = models_root / args.model
    out_dir.mkdir(parents=True, exist_ok=True)
    from faster_whisper.utils import download_model

    print(f"[fetch_model] Downloading Whisper '{args.model}' into {out_dir} ...")
    path = download_model(args.model, local_files_only=False, cache_dir=str(out_dir))
    total = sum(p.stat().st_size for p in out_dir.rglob("*") if p.is_file())
    print(f"[fetch_model] Ready at {path} ({total / (1024 * 1024):.1f} MB)")

    if args.asd:
        from vvc.media.light_asd import ensure_light_asd_weights

        asd_path = ensure_light_asd_weights(models_dir=models_root)
        if asd_path is None:
            raise SystemExit("[fetch_model] Failed to download Light-ASD weights")
        print(f"[fetch_model] Light-ASD ready at {asd_path} ({asd_path.stat().st_size / (1024 * 1024):.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
