"""Runs MANIM as a subprocess against a generated script and returns the video path."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .validator import SCENE_CLASS_NAME, ValidationError, validate_manim_code


@dataclass
class RenderResult:
    ok: bool
    video_path: Optional[Path]
    scene_class: str
    code: str
    stdout: str
    stderr: str
    error: Optional[str] = None


class Renderer:
    """Renders MANIM code to an .mp4 video file."""

    def __init__(
        self,
        output_dir: Path,
        quality: str = "medium_quality",
        timeout_seconds: int = 240,
    ):
        self.output_dir = Path(output_dir).resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.quality = quality
        self.timeout_seconds = timeout_seconds

    def render(self, code: str, job_id: Optional[str] = None) -> RenderResult:
        """Validate + render the MANIM code. Returns RenderResult with video path on success."""
        job_id = job_id or uuid.uuid4().hex[:12]

        try:
            report = validate_manim_code(code)
        except ValidationError as e:
            return RenderResult(
                ok=False, video_path=None, scene_class="",
                code=code, stdout="", stderr="", error=f"validation: {e}",
            )

        scene_class = report.scene_class
        if scene_class != SCENE_CLASS_NAME:
            code = _rename_class(code, scene_class, SCENE_CLASS_NAME)
            scene_class = SCENE_CLASS_NAME

        with tempfile.TemporaryDirectory(prefix=f"manim_{job_id}_") as tmpdir:
            tmp_path = Path(tmpdir)
            script_path = tmp_path / "scene.py"
            script_path.write_text(code)

            cmd = [
                "manim", "render",
                "--quality", _quality_flag(self.quality),
                "--media_dir", str(tmp_path / "media"),
                "--output_file", f"{job_id}.mp4",
                str(script_path), scene_class,
            ]

            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                )
            except subprocess.TimeoutExpired as e:
                return RenderResult(
                    ok=False, video_path=None, scene_class=scene_class, code=code,
                    stdout=e.stdout or "", stderr=e.stderr or "",
                    error=f"manim timed out after {self.timeout_seconds}s",
                )
            except FileNotFoundError:
                return RenderResult(
                    ok=False, video_path=None, scene_class=scene_class, code=code,
                    stdout="", stderr="",
                    error="manim binary not found — install with `pip install manim`",
                )

            if proc.returncode != 0:
                return RenderResult(
                    ok=False, video_path=None, scene_class=scene_class, code=code,
                    stdout=proc.stdout, stderr=proc.stderr,
                    error=_extract_manim_error(proc.stderr or proc.stdout),
                )

            candidates = list((tmp_path / "media").rglob(f"{job_id}.mp4"))
            if not candidates:
                candidates = list((tmp_path / "media").rglob("*.mp4"))
            if not candidates:
                return RenderResult(
                    ok=False, video_path=None, scene_class=scene_class, code=code,
                    stdout=proc.stdout, stderr=proc.stderr,
                    error="manim succeeded but no .mp4 was produced",
                )

            final = self.output_dir / f"{job_id}.mp4"
            shutil.copy(candidates[0], final)
            code_final = self.output_dir / f"{job_id}.py"
            code_final.write_text(code)

            return RenderResult(
                ok=True, video_path=final, scene_class=scene_class, code=code,
                stdout=proc.stdout, stderr=proc.stderr,
            )


def _rename_class(code: str, old_name: str, new_name: str) -> str:
    return re.sub(rf"\bclass\s+{re.escape(old_name)}\b", f"class {new_name}", code)


def _quality_flag(quality: str) -> str:
    mapping = {
        "low_quality": "low_quality",
        "medium_quality": "medium_quality",
        "high_quality": "high_quality",
        "production_quality": "production_quality",
        "l": "low_quality", "m": "medium_quality",
        "h": "high_quality", "p": "production_quality",
    }
    return mapping.get(quality, "medium_quality")


_TRACEBACK_RE = re.compile(r"(Traceback.*?)(?=\n\n|\Z)", re.DOTALL)


def _extract_manim_error(text: str) -> str:
    """Pull a compact error summary out of manim's verbose stderr."""
    if not text:
        return "unknown manim error"
    match = _TRACEBACK_RE.search(text)
    if match:
        tb = match.group(1).strip().splitlines()
        return "\n".join(tb[-6:])
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines[-5:]) if lines else "unknown manim error"
