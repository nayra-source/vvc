from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont
import tkinter.ttk as ttk
from typing import Literal

import customtkinter as ctk


# --------------------------------------------------------------------------- #
# Design Tokens
# --------------------------------------------------------------------------- #
class T:
    """Design tokens for Viral Video Clipper dark studio theme."""

    # Neutral surfaces
    BG: str = "#0E1014"
    SURFACE: str = "#14181F"
    RAISED: str = "#1B2029"
    OVERLAY: str = "#232A36"
    BORDER: str = "#2A3140"
    BORDER_STRONG: str = "#3A4357"

    # Typography colors
    TEXT: str = "#E8ECF3"
    TEXT_DIM: str = "#9AA4B5"
    TEXT_FAINT: str = "#6B7586"

    # Accent
    ACCENT: str = "#4C8DFF"
    ACCENT_HOVER: str = "#6AA0FF"
    ACCENT_PRESS: str = "#3A74DB"
    ACCENT_SOFT: str = "#1C2D4D"

    # Status
    OK: str = "#2FC68A"
    WARN: str = "#F5B544"
    DANGER: str = "#F2575D"
    INFO: str = "#58B7F5"

    # Viral score tiers
    SCORE_HI: str = "#2FC68A"
    SCORE_MID: str = "#F5B544"
    SCORE_LO: str = "#6B7586"

    # Radii
    R_SM: int = 6
    R_MD: int = 10
    R_LG: int = 14

    # Spacing scale
    SP: tuple[int, ...] = (0, 4, 8, 12, 16, 24, 32)


# Backwards-compatibility aliases for legacy panels
WHITE = T.TEXT
BG = T.BG
PANEL = T.SURFACE
BORDER = T.BORDER
BORDER_DARK = T.BORDER_STRONG
TEXT = T.TEXT
MUTED = T.TEXT_DIM
FAINT = T.TEXT_FAINT
NAVY = T.TEXT
BLUE = T.ACCENT
BLUE_HOVER = T.ACCENT_HOVER
BLUE_SOFT = T.ACCENT_SOFT
LAV_1 = T.RAISED
LAV_2 = T.OVERLAY
LAV_3 = T.ACCENT_SOFT
LAV_4 = T.ACCENT
LAV_5 = T.ACCENT_HOVER
OK = T.OK
WARN = T.WARN
ERR = T.DANGER
PAD_XS = T.SP[1]
PAD_SM = T.SP[2]
PAD_MD = T.SP[3]
PAD_LG = T.SP[4]
RADIUS = T.R_MD


# --------------------------------------------------------------------------- #
# Typography
# --------------------------------------------------------------------------- #
_CACHED_UI_FONT: str | None = None
_CACHED_MONO_FONT: str | None = None


def _resolve_fonts() -> tuple[str, str]:
    global _CACHED_UI_FONT, _CACHED_MONO_FONT
    if _CACHED_UI_FONT and _CACHED_MONO_FONT:
        return _CACHED_UI_FONT, _CACHED_MONO_FONT

    available: set[str] = set()
    try:
        available = set(tkfont.families())
    except Exception:
        pass

    if sys.platform == "darwin":
        ui_candidates = [".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue", "Arial"]
        mono_candidates = ["Menlo", "SF Mono", "Courier New"]
    elif sys.platform.startswith("win"):
        ui_candidates = ["Segoe UI", "Arial", "Calibri"]
        mono_candidates = ["Consolas", "Courier New"]
    else:
        ui_candidates = ["Inter", "Cantarell", "DejaVu Sans", "Liberation Sans", "Ubuntu"]
        mono_candidates = ["DejaVu Sans Mono", "Liberation Mono", "Ubuntu Mono", "monospace"]

    chosen_ui = next((f for f in ui_candidates if f in available), ui_candidates[-1])
    chosen_mono = next((f for f in mono_candidates if f in available), mono_candidates[-1])

    _CACHED_UI_FONT = chosen_ui
    _CACHED_MONO_FONT = chosen_mono
    return chosen_ui, chosen_mono


UI_FONT, MONO_FONT = _resolve_fonts()


def font(
    size: int = 13,
    weight: Literal["normal", "bold"] | str = "normal",
    mono: bool = False,
) -> ctk.CTkFont:
    """Create a standardized font instance using the platform-adapted font family."""
    ui_family, mono_family = _resolve_fonts()
    family = mono_family if mono else ui_family
    return ctk.CTkFont(family=family, size=size, weight=weight)  # pyright: ignore[reportArgumentType]


def F(size: int = 13, weight: Literal["normal", "bold"] | str = "normal") -> ctk.CTkFont:
    """Legacy font helper alias."""
    return font(size=size, weight=weight, mono=False)


def score_color(score: float) -> str:
    """Return semantic tier hex color for a given 0..100 viral score."""
    if score >= 70.0:
        return T.SCORE_HI
    if score >= 40.0:
        return T.SCORE_MID
    return T.SCORE_LO


# --------------------------------------------------------------------------- #
# Appearance & ttk Styling
# --------------------------------------------------------------------------- #
def apply_appearance(mode: str = "Dark") -> None:
    """Force dark studio theme across CustomTkinter."""
    ctk.set_appearance_mode("Dark")
    ctk.set_default_color_theme("blue")


def style_ttk(root: tk.Misc | None = None) -> None:
    """Style ttk widgets (Treeview, Scrollbar, Combobox) using 'clam' theme and design tokens."""
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    # Treeview
    ui_f, _ = _resolve_fonts()
    style.configure(
        "Treeview",
        background=T.SURFACE,
        fieldbackground=T.SURFACE,
        foreground=T.TEXT,
        rowheight=32,
        borderwidth=0,
        font=(ui_f, 12),
    )
    style.configure(
        "Treeview.Heading",
        background=T.RAISED,
        foreground=T.TEXT_DIM,
        relief="flat",
        font=(ui_f, 11, "bold"),
        padding=(8, 8),
    )
    style.map(
        "Treeview",
        background=[("selected", T.OVERLAY)],
        foreground=[("selected", T.TEXT)],
    )
    style.map(
        "Treeview.Heading",
        background=[("active", T.OVERLAY)],
        foreground=[("active", T.TEXT)],
    )

    # Scrollbars
    style.configure(
        "Vertical.TScrollbar",
        background=T.RAISED,
        troughcolor=T.BG,
        bordercolor=T.BG,
        arrowcolor=T.TEXT_DIM,
        relief="flat",
        width=10,
    )
    style.map(
        "Vertical.TScrollbar",
        background=[("active", T.OVERLAY), ("pressed", T.BORDER_STRONG)],
    )

    # Combobox
    style.configure(
        "TCombobox",
        background=T.RAISED,
        fieldbackground=T.RAISED,
        foreground=T.TEXT,
        bordercolor=T.BORDER,
        arrowcolor=T.TEXT,
        padding=4,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", T.RAISED)],
        foreground=[("readonly", T.TEXT)],
        background=[("active", T.OVERLAY)],
    )


def style_treeview(style: ttk.Style) -> None:
    """Legacy alias calling style_ttk."""
    style_ttk()
