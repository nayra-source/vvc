"""AST contract validation test verifying strict attribute access and call signatures.

Asserts:
1. No attribute access on data classes (ExportResult, ScoredClip, VideoInfo, AnalysisResult,
   HardwareInfo, AppSettings, etc.) in vvc/gui/** references undeclared fields/properties.
2. Every keyword argument passed to functions in vvc.media.preview, vvc.media.export,
   and vvc.media.reframe matches the real function signature via inspect.signature.
"""
from __future__ import annotations

import ast
import inspect
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any

import vvc.media.export
import vvc.media.preview
import vvc.media.reframe
from vvc.config import AppSettings, ExportSettings, AnalysisSettings
from vvc.hardware import HardwareInfo
from vvc.models import (
    AnalysisResult,
    AudioFeatures,
    Candidate,
    CaptionStyle,
    ExportResult,
    ScoredClip,
    Segment,
    Transcript,
    VideoInfo,
    VisualFeatures,
    Word,
)


def get_declared_attrs(cls: type[Any]) -> set[str]:
    """Return all declared fields and properties/methods for a class."""
    attrs: set[str] = set()
    if is_dataclass(cls):
        attrs.update(f.name for f in fields(cls))
    for name, _member in inspect.getmembers(cls):
        if not name.startswith("_") or name in ("__init__", "__str__", "__repr__"):
            attrs.add(name)
    return attrs


CLASS_ATTR_REGISTRY: dict[str, set[str]] = {
    "ExportResult": get_declared_attrs(ExportResult),
    "ScoredClip": get_declared_attrs(ScoredClip),
    "VideoInfo": get_declared_attrs(VideoInfo),
    "AnalysisResult": get_declared_attrs(AnalysisResult),
    "AudioFeatures": get_declared_attrs(AudioFeatures),
    "VisualFeatures": get_declared_attrs(VisualFeatures),
    "Transcript": get_declared_attrs(Transcript),
    "Segment": get_declared_attrs(Segment),
    "Word": get_declared_attrs(Word),
    "Candidate": get_declared_attrs(Candidate),
    "CaptionStyle": get_declared_attrs(CaptionStyle),
    "HardwareInfo": get_declared_attrs(HardwareInfo),
    "AppSettings": get_declared_attrs(AppSettings),
    "ExportSettings": get_declared_attrs(ExportSettings),
    "AnalysisSettings": get_declared_attrs(AnalysisSettings),
}

MEDIA_MODULES = [
    vvc.media.preview,
    vvc.media.export,
    vvc.media.reframe,
]

MEDIA_FUNCS: dict[str, inspect.Signature] = {}
for mod in MEDIA_MODULES:
    for name, obj in inspect.getmembers(mod, inspect.isfunction):
        if not name.startswith("_"):
            try:
                MEDIA_FUNCS[name] = inspect.signature(obj)
            except (ValueError, TypeError):
                pass


def scan_file_ast(file_path: Path) -> list[str]:
    """Scan a Python file for contract violations, returning error strings with line numbers."""
    errors: list[str] = []
    source = file_path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(file_path))
    except SyntaxError as e:
        return [f"{file_path}:{e.lineno}: Syntax error: {e}"]

    # Variable type inference map within scopes (simplified name-based heuristic)
    class ContractVisitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self.type_hints: dict[str, str] = {
                "result": "ExportResult",
                "clip": "ScoredClip",
                "video": "VideoInfo",
                "info": "VideoInfo",
                "analysis": "AnalysisResult",
                "hw": "HardwareInfo",
                "transcript": "Transcript",
                "audio": "AudioFeatures",
                "visual": "VisualFeatures",
            }

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            # Check parameter annotations
            old_hints = dict(self.type_hints)
            for arg in node.args.args:
                if arg.annotation:
                    if isinstance(arg.annotation, ast.Name) and arg.annotation.id in CLASS_ATTR_REGISTRY:
                        self.type_hints[arg.arg] = arg.annotation.id
            self.generic_visit(node)
            self.type_hints = old_hints

        def visit_Attribute(self, node: ast.Attribute) -> None:
            # Check target.attr
            attr_name = node.attr
            if isinstance(node.value, ast.Name):
                var_name = node.value.id
                cls_name = self.type_hints.get(var_name)
                # Also check common loop patterns: e.g. for r in results: r.output_path
                if not cls_name:
                    if var_name == "r" and "ExportResult" in CLASS_ATTR_REGISTRY:
                        cls_name = "ExportResult"
                    elif var_name in ("c", "clip") and "ScoredClip" in CLASS_ATTR_REGISTRY:
                        cls_name = "ScoredClip"
                    elif var_name in ("v", "vid", "video") and "VideoInfo" in CLASS_ATTR_REGISTRY:
                        cls_name = "VideoInfo"

                if cls_name and cls_name in CLASS_ATTR_REGISTRY:
                    allowed = CLASS_ATTR_REGISTRY[cls_name]
                    # Also permit common dict-like/internal methods if any, else strict check
                    if attr_name not in allowed:
                        errors.append(
                            f"{file_path}:{node.lineno}: Undeclared attribute access '{var_name}.{attr_name}' "
                            f"on assumed type '{cls_name}'. Allowed: {sorted(list(allowed))[:8]}..."
                        )

            self.generic_visit(node)

        def visit_Call(self, node: ast.Call) -> None:
            func_name = ""
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                func_name = node.func.attr

            if func_name in MEDIA_FUNCS:
                sig = MEDIA_FUNCS[func_name]
                param_names = set(sig.parameters.keys())
                has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())

                if not has_varkw:
                    for kw in node.keywords:
                        if kw.arg and kw.arg not in param_names:
                            errors.append(
                                f"{file_path}:{node.lineno}: Invalid keyword argument '{kw.arg}' passed to "
                                f"'{func_name}()'. Real signature: {sig}"
                            )

            self.generic_visit(node)

    visitor = ContractVisitor()
    visitor.visit(tree)
    return errors


def test_gui_contracts() -> None:
    """Scan all files in vvc/gui/** and verify contracts."""
    gui_dir = Path(__file__).resolve().parent.parent / "vvc" / "gui"
    all_errors: list[str] = []
    py_files = sorted(gui_dir.rglob("*.py"))
    assert len(py_files) > 0, "No GUI python files found"

    for py_file in py_files:
        errs = scan_file_ast(py_file)
        all_errors.extend(errs)

    if all_errors:
        msg = "\n".join(all_errors)
        raise AssertionError(f"Contract violations detected in vvc/gui:\n{msg}")


test_contracts = test_gui_contracts


if __name__ == "__main__":
    test_gui_contracts()
    print("PASS test_gui_contracts (all AST contracts validated)")
