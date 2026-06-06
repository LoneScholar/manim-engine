"""End-to-end pipeline: prompt → generate → validate → render → (retry on failure)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .code_generator import CodeGenerator, GenerationResult
from .renderer import Renderer, RenderResult
from .validator import ValidationError, validate_manim_code

log = logging.getLogger("manim_engine.pipeline")


@dataclass
class PipelineResult:
    ok: bool
    job_id: str
    video_path: Optional[Path]
    code: str
    prompt: str
    attempts: int
    error: Optional[str] = None
    generations: list[GenerationResult] = field(default_factory=list)
    renders: list[RenderResult] = field(default_factory=list)


ProgressFn = Callable[[str, dict], None]


class Pipeline:
    def __init__(
        self,
        generator: CodeGenerator,
        renderer: Renderer,
        max_retries: int = 2,
    ):
        self.generator = generator
        self.renderer = renderer
        self.max_retries = max_retries

    def run(
        self,
        prompt: str,
        job_id: str,
        on_progress: Optional[ProgressFn] = None,
    ) -> PipelineResult:
        progress = on_progress or (lambda stage, data: None)
        result = PipelineResult(ok=False, job_id=job_id, video_path=None, code="", prompt=prompt, attempts=0)

        progress("generating", {"attempt": 1})
        gen = self.generator.generate(prompt)
        result.generations.append(gen)
        code = gen.code

        for attempt in range(1, self.max_retries + 2):
            result.attempts = attempt

            try:
                validate_manim_code(code)
            except ValidationError as e:
                log.warning("validation failed (attempt %d): %s", attempt, e)
                if attempt > self.max_retries:
                    result.code = code
                    result.error = f"validation failed after {attempt} attempts: {e}"
                    return result
                progress("repairing", {"attempt": attempt + 1, "reason": str(e)})
                gen = self.generator.repair(prompt, code, str(e))
                result.generations.append(gen)
                code = gen.code
                continue

            progress("rendering", {"attempt": attempt})
            render = self.renderer.render(code, job_id=job_id)
            result.renders.append(render)

            if render.ok:
                result.ok = True
                result.video_path = render.video_path
                result.code = code
                progress("done", {"video_path": str(render.video_path)})
                return result

            log.warning("render failed (attempt %d): %s", attempt, render.error)
            if attempt > self.max_retries:
                result.code = code
                result.error = f"render failed after {attempt} attempts: {render.error}"
                return result

            progress("repairing", {"attempt": attempt + 1, "reason": render.error})
            gen = self.generator.repair(prompt, code, render.error or "render failed")
            result.generations.append(gen)
            code = gen.code

        result.code = code
        result.error = "exhausted retries"
        return result
