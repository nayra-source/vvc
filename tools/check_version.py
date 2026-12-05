#!/usr/bin/env python3
"""Verify version consistency across package.json, package-lock.json, pyproject.toml, and vvc/__init__.py."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read_versions() -> dict[str, str]:
    pkg = json.loads((ROOT / "app" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "app" / "package-lock.json").read_text(encoding="utf-8"))
    pyproject_text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    init_text = (ROOT / "vvc" / "__init__.py").read_text(encoding="utf-8")
    assets_text = (ROOT / "vvc" / "core" / "assets.py").read_text(encoding="utf-8")

    m_py = re.search(r'^version\s*=\s*"([^"]+)"', pyproject_text, re.MULTILINE)
    m_init = re.search(r'^__version__\s*=\s*"([^"]+)"', init_text, re.MULTILINE)
    if not m_py or not m_init:
        raise SystemExit("Could not parse version from pyproject.toml or vvc/__init__.py")

    versions = {
        "app/package.json": str(pkg["version"]),
        "app/package-lock.json": str(lock["version"]),
        "app/package-lock.json[packages.'']": str(lock["packages"][""]["version"]),
        "pyproject.toml": m_py.group(1),
        "vvc/__init__.py": m_init.group(1),
    }

    m_ua_lit = re.search(r'"User-Agent":\s*"ViralVideoClipper/([0-9][^"]*)"', assets_text)
    if m_ua_lit:
        versions["vvc/core/assets.py[User-Agent]"] = m_ua_lit.group(1)
    elif 'f"ViralVideoClipper/{VVC_VERSION}"' not in assets_text:
        raise SystemExit("vvc/core/assets.py User-Agent must use VVC_VERSION or match repo version")

    return versions


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", default="", help="Optional git tag (e.g. v1.3.1) to check against versions")
    args = parser.parse_args()

    versions = read_versions()
    unique = set(versions.values())
    if len(unique) != 1:
        print("Version mismatch across files:")
        for k, v in versions.items():
            print(f"  {k}: {v}")
        return 1

    ver = next(iter(unique))
    if args.tag:
        tag_ver = args.tag.lstrip("v")
        if tag_ver != ver:
            print(f"Tag '{args.tag}' ({tag_ver}) does not match repo version '{ver}'")
            return 1

    print(f"Version check PASSED: {ver}" + (f" (matches tag {args.tag})" if args.tag else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
