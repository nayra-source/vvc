# -*- mode: python ; coding: utf-8 -*-
from __future__ import annotations

import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent.parent

datas = []
binaries = []
hiddenimports = [
    "bridge.frozen",
    "yt_dlp",
    "yt_dlp.utils",
    "yt_dlp.version",
    "yt_dlp_ejs",
    "certifi",
    "brotli",
    "websockets",
    "mutagen",
    "Cryptodome",
    "requests",
    "urllib3",
    "PIL",
    "platformdirs",
    "vaderSentiment",
    "faster_whisper",
    "ctranslate2",
    "tokenizers",
    "onnxruntime",
    "av",
    "cv2",
    "numpy",
    "scipy",
    "torch",
    "huggingface_hub",
]


def _is_test_asset(dst: str) -> bool:
    norm = dst.replace("\\", "/")
    return (
        "/tests/" in f"/{norm}/"
        or "/test/" in f"/{norm}/"
        or "/include/" in f"/{norm}/"
        or norm.startswith(("tests/", "test/", "torch/include/", "torch/test/"))
    )


_pkgs = [
    "numpy",
    "scipy",
    "cv2",
    "PIL",
    "torch",
    "faster_whisper",
    "ctranslate2",
    "tokenizers",
    "onnxruntime",
    "av",
    "huggingface_hub",
    "requests",
    "urllib3",
    "certifi",
    "platformdirs",
    "vaderSentiment",
    "yt_dlp",
    "yt_dlp_ejs",
]
if sys.platform == "darwin":
    _pkgs.append("mlx_whisper")

for pkg in _pkgs:
    d, b, h = collect_all(pkg)
    datas += [(src, dst) for src, dst in d if not _is_test_asset(dst)]
    binaries += b
    hiddenimports += [m for m in h if ".tests" not in m and not m.endswith(".tests")]

for pkg in ("vvc", "bridge"):
    hiddenimports += [
        m
        for m in collect_submodules(pkg)
        if ".tests" not in m and not m.endswith(".tests") and not m.startswith("vvc.gui")
    ]

hiddenimports += collect_submodules("yt_dlp.extractor")

yunet_onnx = ROOT / "assets" / "face_detection_yunet_2023mar.onnx"
if yunet_onnx.is_file():
    datas.append((str(yunet_onnx), "assets"))

light_asd_model = ROOT / "assets" / "light_asd_ava.model"
if light_asd_model.is_file():
    datas.append((str(light_asd_model), "assets"))

vvc_assets = ROOT / "vvc" / "assets"
if vvc_assets.is_dir():
    datas.append((str(vvc_assets), "vvc/assets"))

fonts_assets = ROOT / "assets" / "fonts"
if fonts_assets.is_dir():
    datas.append((str(fonts_assets), "assets/fonts"))

a = Analysis(
    [str(ROOT / "bridge" / "server.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "_tkinter",
        "customtkinter",
        "darkdetect",
        "matplotlib",
        "pytest",
        "IPython",
        "jupyter",
        "notebook",
        "ipykernel",
        "nvidia",
        "triton",
        "pyright",
        "ruff",
        "vvc.gui",
    ],
    noarchive=False,
)

# Strip any stray test modules, test data files, or __pycache__ pulled transitively
a.pure = [x for x in a.pure if ".tests." not in x[0] and not x[0].endswith(".tests")]
a.datas = [
    x
    for x in a.datas
    if not _is_test_asset(x[0])
    and "__pycache__" not in x[0].replace("\\", "/")
    and "_tkinter_finder" not in x[0].replace("\\", "/")
]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="vvc-bridge",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="vvc-bridge",
)
