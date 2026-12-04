from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from packaging.version import InvalidVersion, Version

from vvc.download.models import DownloadError
from vvc.platform_utils import popen_kwargs

logger = logging.getLogger("vvc.download.engine_mgmt")

DEFAULT_PYPI_BASE = "https://pypi.org"
ALLOWED_PYPI_HOSTS = {"pypi.org", "files.pythonhosted.org"}
MAX_WHEEL_BYTES = 30 * 1024 * 1024
MAX_JSON_BYTES = 2 * 1024 * 1024
KEEP_OLD_VERSIONS = 2


def _engines_root(config_dir: Path) -> Path:
    return config_dir / "engines"


def _active_file(config_dir: Path) -> Path:
    return _engines_root(config_dir) / "active.json"


def _versions_dir(config_dir: Path) -> Path:
    return _engines_root(config_dir) / "yt-dlp"


def resolve_js_runtime(js_runtime_override: str = "") -> dict[str, Any]:
    """Resolve Deno JS runtime in order: VVC_DENO env -> user override -> system PATH."""
    candidates: list[tuple[str, str]] = []
    env_deno = os.environ.get("VVC_DENO", "").strip()
    if env_deno:
        candidates.append((env_deno, "bundled"))
    if js_runtime_override.strip():
        candidates.append((js_runtime_override.strip(), "user"))
    which_deno = shutil.which("deno")
    if which_deno:
        candidates.append((which_deno, "system"))
    from vvc.platform_utils import extra_search_dirs, get_app_dirs

    deno_bin = "deno.exe" if sys.platform.startswith("win") else "deno"
    extra_candidates: list[Path] = [
        get_app_dirs().bin / deno_bin,
        Path.home() / ".deno" / "bin" / deno_bin,
        *(d / deno_bin for d in extra_search_dirs()),
    ]
    for extra in extra_candidates:
        if extra.is_file():
            candidates.append((str(extra), "bundled" if extra.parent == get_app_dirs().bin else "system"))

    for cand, source in candidates:
        p = Path(cand)
        if not p.is_file():
            continue
        try:
            proc = subprocess.run(
                [str(p), "--version"],
                capture_output=True,
                text=True,
                timeout=5.0,
                **popen_kwargs(),
            )
            if proc.returncode == 0:
                m = re.search(r"deno\s+(\S+)", proc.stdout or "")
                ver = m.group(1) if m else "unknown"
                return {
                    "found": True,
                    "name": "deno",
                    "version": ver,
                    "path": str(p.resolve()),
                    "source": source,
                }
        except (OSError, subprocess.SubprocessError):
            continue

    return {
        "found": False,
        "name": None,
        "version": None,
        "path": None,
        "source": None,
    }


def apply_js_runtime(opts: dict[str, Any], js_runtime_override: str = "") -> dict[str, Any]:
    """Wire yt-dlp's js_runtimes option using resolved Deno path."""
    rt = resolve_js_runtime(js_runtime_override)
    if rt["found"] and rt["path"]:
        opts["js_runtimes"] = {"deno": {"path": rt["path"]}}
    return opts


def activate_engine_at_startup(config_dir: Path) -> dict[str, Any]:
    """Prepend user-updated yt-dlp dir to sys.path before importing yt_dlp; verify match."""
    active_path = _active_file(config_dir)
    if not active_path.is_file():
        return {"active": False, "source": "bundled"}
    try:
        data = json.loads(active_path.read_text(encoding="utf-8"))
        expected_ver = str(data.get("version") or "")
        engine_dir = Path(str(data.get("path") or "")).resolve()
        if not expected_ver or not engine_dir.is_dir():
            return {"active": False, "source": "bundled"}

        sys.path.insert(0, str(engine_dir))
        import yt_dlp  # noqa: PLC0415
        from yt_dlp.version import __version__ as ytdlp_ver  # noqa: PLC0415

        mod_file = Path(yt_dlp.__file__ or "").resolve()
        actual_ver = str(ytdlp_ver)
        if not mod_file.is_relative_to(engine_dir) or actual_ver != expected_ver:
            if str(engine_dir) in sys.path:
                sys.path.remove(str(engine_dir))
            logger.warning(
                "Active engine mismatch (%s vs %s at %s); falling back to bundled.",
                actual_ver,
                expected_ver,
                mod_file,
            )
            return {"active": False, "source": "bundled"}
        return {"active": True, "source": "user-updated", "version": actual_ver, "path": str(engine_dir)}
    except Exception as exc:
        logger.warning("Failed to activate user-updated engine; using bundled: %s", exc)
        return {"active": False, "source": "bundled"}


def engine_status(config_dir: Path, js_runtime_override: str = "") -> dict[str, Any]:
    """Return current yt-dlp version, source, ejs version, and JS runtime status."""
    import yt_dlp  # noqa: PLC0415
    from yt_dlp.version import __version__ as ytdlp_ver  # noqa: PLC0415

    yt_ver = str(ytdlp_ver)
    mod_file = Path(yt_dlp.__file__ or "").resolve()
    ejs_ver = ""
    try:
        import yt_dlp_ejs  # noqa: PLC0415

        ejs_ver = str(getattr(yt_dlp_ejs, "__version__", ""))
    except Exception:
        pass
    if not ejs_ver:
        try:
            from importlib.metadata import version as pkg_version  # noqa: PLC0415

            ejs_ver = pkg_version("yt-dlp-ejs")
        except Exception:
            ejs_ver = "unknown"

    source = "bundled"
    active_path = _active_file(config_dir)
    if active_path.is_file():
        try:
            data = json.loads(active_path.read_text(encoding="utf-8"))
            eng_dir = Path(str(data.get("path") or "")).resolve()
            if eng_dir.is_dir() and mod_file.is_relative_to(eng_dir):
                source = "user-updated"
        except Exception:
            pass

    return {
        "yt_dlp_version": yt_ver,
        "source": source,
        "ejs_version": ejs_ver,
        "js_runtime": resolve_js_runtime(js_runtime_override),
        "engine_dir": str(mod_file.parent),
    }


def _validate_url_host(url: str, allowed_hosts: set[str] | None = None) -> None:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    hosts = allowed_hosts if allowed_hosts is not None else ALLOWED_PYPI_HOSTS
    if host in ("127.0.0.1", "localhost", "::1") and allowed_hosts is not None:
        return
    if parts.scheme.lower() != "https" or host not in hosts:
        raise DownloadError(
            f"Refusing untrusted update URL host: {host}",
            code="download_error",
        )


def _fetch_json(url: str, allowed_hosts: set[str] | None = None) -> dict[str, Any]:
    _validate_url_host(url, allowed_hosts)
    req = urllib.request.Request(url, headers={"User-Agent": "ViralVideoClipper/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310
        raw = resp.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise DownloadError("Package metadata response exceeded size limit.")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise DownloadError("Invalid PyPI JSON response.")
    return data


def _download_verified_wheel(
    url: str,
    expected_sha256: str,
    dest: Path,
    allowed_hosts: set[str] | None = None,
) -> None:
    _validate_url_host(url, allowed_hosts)
    req = urllib.request.Request(url, headers={"User-Agent": "ViralVideoClipper/1.0"})
    hasher = hashlib.sha256()
    total = 0
    with urllib.request.urlopen(req, timeout=30) as resp, dest.open("wb") as fh:  # noqa: S310
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_WHEEL_BYTES:
                raise DownloadError("Downloaded wheel exceeded size limit.")
            hasher.update(chunk)
            fh.write(chunk)
    actual = hasher.hexdigest().lower()
    if actual != expected_sha256.lower():
        raise DownloadError(
            f"Wheel SHA-256 verification failed (expected {expected_sha256[:12]}..., got {actual[:12]}...).",
            code="verification_failed",
        )


def _safe_extract_wheel(wheel_path: Path, target_dir: Path) -> None:
    target_resolved = target_dir.resolve()
    try:
        with zipfile.ZipFile(wheel_path, "r") as zf:
            for member in zf.infolist():
                member_path = Path(member.filename)
                if member_path.is_absolute() or ".." in member_path.parts:
                    raise DownloadError("Unsafe path in wheel archive (zip-slip blocked).")
                dest = (target_resolved / member_path).resolve()
                if not dest.is_relative_to(target_resolved):
                    raise DownloadError("Unsafe path traversal in wheel archive.")
                if member.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member, "r") as src, dest.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
    except zipfile.BadZipFile as exc:
        raise DownloadError("Downloaded wheel is corrupted (invalid zip).") from exc


def _pick_wheel_entry(meta: dict[str, Any]) -> tuple[str, str, str]:
    info = meta.get("info") or {}
    version = str(info.get("version") or "")
    urls = meta.get("urls") or []
    for item in urls:
        if item.get("packagetype") == "bdist_wheel" and str(item.get("filename", "")).endswith("-none-any.whl"):
            sha = str((item.get("digests") or {}).get("sha256") or "")
            if item.get("url") and sha:
                return version, str(item["url"]), sha
    raise DownloadError("No pure-Python wheel found in package metadata.")


def _find_ejs_requirement(target_dir: Path) -> str | None:
    for meta_file in target_dir.glob("yt_dlp-*.dist-info/METADATA"):
        for line in meta_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.lower().startswith("requires-dist:") and "yt-dlp-ejs" in line.lower():
                m = re.search(r"yt-dlp-ejs\s*([<>=!~]+\s*[^\s;,]+)?", line, re.I)
                if m:
                    return (m.group(1) or "").strip()
    return None


def check_update(
    pypi_base_url: str = DEFAULT_PYPI_BASE,
    allowed_hosts: set[str] | None = None,
) -> dict[str, Any]:
    """Query PyPI JSON API for latest yt-dlp version (user-initiated only)."""
    from yt_dlp.version import __version__ as ytdlp_ver  # noqa: PLC0415

    current = str(ytdlp_ver)
    try:
        meta = _fetch_json(f"{pypi_base_url.rstrip('/')}/pypi/yt-dlp/json", allowed_hosts)
        latest = str((meta.get("info") or {}).get("version") or "")
        update_available = False
        if latest:
            try:
                update_available = Version(latest) > Version(current)
            except InvalidVersion:
                update_available = latest != current
        return {
            "current_version": current,
            "latest_version": latest or None,
            "update_available": update_available,
        }
    except Exception as exc:
        return {
            "current_version": current,
            "latest_version": None,
            "update_available": False,
            "error": str(exc),
        }


def update_engine(
    config_dir: Path,
    pypi_base_url: str = DEFAULT_PYPI_BASE,
    allowed_hosts: set[str] | None = None,
) -> dict[str, Any]:
    """Download, SHA-256 verify, safely extract, subprocess-test, and activate yt-dlp + ejs."""
    base = pypi_base_url.rstrip("/")
    meta = _fetch_json(f"{base}/pypi/yt-dlp/json", allowed_hosts)
    latest, whl_url, whl_sha = _pick_wheel_entry(meta)

    versions_dir = _versions_dir(config_dir)
    versions_dir.mkdir(parents=True, exist_ok=True)
    staging = versions_dir / f".staging_{latest}"
    final_dir = versions_dir / latest
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)

    try:
        whl_file = staging / "yt_dlp.whl"
        _download_verified_wheel(whl_url, whl_sha, whl_file, allowed_hosts)
        _safe_extract_wheel(whl_file, staging)
        whl_file.unlink(missing_ok=True)

        if _find_ejs_requirement(staging) is not None:
            ejs_meta = _fetch_json(f"{base}/pypi/yt-dlp-ejs/json", allowed_hosts)
            _ejs_ver, ejs_url, ejs_sha = _pick_wheel_entry(ejs_meta)
            ejs_file = staging / "yt_dlp_ejs.whl"
            _download_verified_wheel(ejs_url, ejs_sha, ejs_file, allowed_hosts)
            _safe_extract_wheel(ejs_file, staging)
            ejs_file.unlink(missing_ok=True)

        # Validate extracted engine: use clean subprocess in source mode, or AST+version check when frozen.
        if getattr(sys, "frozen", False):
            import ast  # noqa: PLC0415

            ver_file = staging / "yt_dlp" / "version.py"
            if not ver_file.is_file():
                raise DownloadError("Extracted wheel is missing yt_dlp/version.py.")
            for py_f in staging.rglob("*.py"):
                ast.parse(py_f.read_text(encoding="utf-8", errors="replace"))
            ns: dict[str, Any] = {}
            exec(compile(ver_file.read_text(encoding="utf-8"), str(ver_file), "exec"), ns)  # noqa: S102
            if str(ns.get("__version__", "")) != latest:
                raise DownloadError("Extracted wheel version mismatch.")
        else:
            code = (
                "import sys; sys.path.insert(0, sys.argv[1]); "
                "import yt_dlp; print(yt_dlp.version.__version__)"
            )
            proc = subprocess.run(
                [sys.executable, "-c", code, str(staging)],
                capture_output=True,
                text=True,
                timeout=15.0,
                **popen_kwargs(),
            )
            if proc.returncode != 0 or proc.stdout.strip() != latest:
                raise DownloadError(
                    f"Engine validation failed in subprocess: {(proc.stderr or proc.stdout).strip()}"
                )

        if final_dir.exists():
            shutil.rmtree(final_dir, ignore_errors=True)
        os.replace(staging, final_dir)

        active_tmp = _engines_root(config_dir) / "active.json.tmp"
        active_tmp.parent.mkdir(parents=True, exist_ok=True)
        active_tmp.write_text(
            json.dumps({"version": latest, "path": str(final_dir)}, indent=2),
            encoding="utf-8",
        )
        os.replace(active_tmp, _active_file(config_dir))

        # Prune old versions, keeping at most KEEP_OLD_VERSIONS
        others = sorted(
            [p for p in versions_dir.iterdir() if p.is_dir() and not p.name.startswith(".staging_") and p != final_dir],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in others[KEEP_OLD_VERSIONS:]:
            shutil.rmtree(old, ignore_errors=True)

        return {"ok": True, "version": latest, "message": f"Updated yt-dlp to {latest}. Restart engine to apply."}
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def revert_engine(config_dir: Path) -> dict[str, Any]:
    """Remove active engine override so bundled yt-dlp is used on next start."""
    _active_file(config_dir).unlink(missing_ok=True)
    from yt_dlp.version import __version__ as ytdlp_ver  # noqa: PLC0415

    return {"ok": True, "version": str(ytdlp_ver)}
