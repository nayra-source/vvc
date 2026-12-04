#!/usr/bin/env python3
"""Pre-download Whisper and Light-ASD models into build/models for offline-first builds."""
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _materialize_flat_whisper(snapshot_dir: Path, out_dir: Path) -> None:
    """Copy resolved regular files from a HF snapshot dir into a flat, symlink-free directory."""
    if not snapshot_dir.is_dir():
        raise FileNotFoundError(f"Whisper snapshot directory not found: {snapshot_dir}")

    # Remove any leftover HF cache structure (models--*, .cache, symlinks) from previous runs
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    for entry in sorted(snapshot_dir.iterdir()):
        if entry.name.startswith("."):
            continue
        resolved = entry.resolve(strict=True)
        if resolved.is_file():
            shutil.copy2(resolved, out_dir / entry.name)

    if not (out_dir / "model.bin").is_file():
        raise RuntimeError(f"Materialized Whisper dir missing model.bin: {out_dir}")
    symlinks = [p for p in out_dir.rglob("*") if p.is_symlink()]
    if symlinks:
        raise RuntimeError(f"Symlinks remain in {out_dir}: {symlinks}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="base")
    parser.add_argument("--asd", action="store_true", help="Also pre-download Light-ASD weights")
    args = parser.parse_args()

    models_root = ROOT / "build" / "models"
    out_dir = models_root / args.model
    models_root.mkdir(parents=True, exist_ok=True)
    from faster_whisper.utils import download_model

    print(f"[fetch_model] Downloading Whisper '{args.model}' into flat dir {out_dir} ...")
    with tempfile.TemporaryDirectory(prefix=f"hf-{args.model}-", dir=str(models_root)) as tmp_cache:
        snapshot_path = Path(download_model(args.model, local_files_only=False, cache_dir=tmp_cache))
        _materialize_flat_whisper(snapshot_path, out_dir)

    total = sum(p.stat().st_size for p in out_dir.rglob("*") if p.is_file())
    print(f"[fetch_model] Ready at {out_dir} ({total / (1024 * 1024):.1f} MB, flat regular files)")

    if args.asd:
        from vvc.media.light_asd import ensure_light_asd_weights

        asd_path = ensure_light_asd_weights(models_dir=models_root)
        if asd_path is None:
            raise SystemExit("[fetch_model] Failed to download Light-ASD weights")
        print(f"[fetch_model] Light-ASD ready at {asd_path} ({asd_path.stat().st_size / (1024 * 1024):.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
