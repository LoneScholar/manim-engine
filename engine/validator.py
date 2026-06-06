"""Static validation of LLM-generated MANIM code.

Catches obvious failure modes (syntax errors, missing Scene class, banned imports,
external file references) before we hand the code to the renderer subprocess.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass


class ValidationError(Exception):
    pass


BANNED_IMPORTS = {
    "manim_physics",
    "manim_chemistry",
    "manim_circuit",
    "manim.opengl",
    "manimgl",
}

BANNED_PATTERNS = [
    (re.compile(r"\bImageMobject\s*\("), "ImageMobject requires external files"),
    (re.compile(r"\bSVGMobject\s*\("), "SVGMobject requires external files"),
    (re.compile(r"\bopen\s*\("), "file I/O is not allowed"),
    (re.compile(r"\b(requests|urllib|httpx)\b"), "network calls are not allowed"),
    (re.compile(r"\bsubprocess\b"), "subprocess is not allowed"),
    (re.compile(r"\bos\.system\b"), "os.system is not allowed"),
]

SCENE_CLASS_NAME = "GeneratedScene"


@dataclass
class ValidationReport:
    ok: bool
    scene_class: str
    issues: list[str]


def validate_manim_code(code: str) -> ValidationReport:
    """Validate generated MANIM code. Raises ValidationError on hard failures."""
    issues: list[str] = []

    if "from manim import" not in code and "import manim" not in code:
        raise ValidationError("code does not import manim")

    for pat, reason in BANNED_PATTERNS:
        if pat.search(code):
            raise ValidationError(f"banned pattern: {reason}")

    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise ValidationError(f"syntax error: {e.msg} at line {e.lineno}") from e

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in BANNED_IMPORTS:
                    raise ValidationError(f"banned import: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module in BANNED_IMPORTS:
                raise ValidationError(f"banned import: {node.module}")

    scene_classes = [
        n for n in tree.body
        if isinstance(n, ast.ClassDef)
        and any(_base_name(b) in {"Scene", "MovingCameraScene", "ThreeDScene"} for b in n.bases)
    ]
    if not scene_classes:
        raise ValidationError("no Scene subclass found")

    scene_class = scene_classes[0].name
    if scene_class != SCENE_CLASS_NAME:
        issues.append(f"scene class is '{scene_class}', expected '{SCENE_CLASS_NAME}' — will rename at render time")

    has_construct = any(
        isinstance(item, ast.FunctionDef) and item.name == "construct"
        for cls in scene_classes for item in cls.body
    )
    if not has_construct:
        raise ValidationError("Scene subclass has no construct() method")

    return ValidationReport(ok=True, scene_class=scene_class, issues=issues)


def _base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""
