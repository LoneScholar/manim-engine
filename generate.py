#!/usr/bin/env python3
"""CLI entry point for the MANIM prompt-to-video engine.

Usage:
    python generate.py "explain the Fourier transform of a Gaussian"
    python generate.py --quality high "convolution of two rectangular pulses"
    python generate.py --code-only "Taylor series of sin(x)"   # skip rendering
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from engine import CodeGenerator, Renderer
from engine.pipeline import Pipeline

ROOT = Path(__file__).parent
OUTPUT_DIR = ROOT / "outputs"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate engineering education videos from prompts via MANIM.")
    parser.add_argument("prompt", help="Natural-language description of the animation to generate")
    parser.add_argument("--quality", "-q", default="medium_quality",
                        choices=["low_quality", "medium_quality", "high_quality", "production_quality"],
                        help="MANIM render quality (default: medium_quality)")
    parser.add_argument("--model", default="claude-sonnet-4-6", help="Anthropic model id")
    parser.add_argument("--retries", type=int, default=2, help="Number of repair retries on failure")
    parser.add_argument("--code-only", action="store_true", help="Generate code but skip rendering")
    parser.add_argument("--output-dir", default=str(OUTPUT_DIR), help="Where to write video + code")
    parser.add_argument("--timeout", type=int, default=240, help="Render timeout in seconds")
    args = parser.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("error: ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2

    job_id = uuid.uuid4().hex[:12]
    print(f"[{job_id}] prompt: {args.prompt}")
    print(f"[{job_id}] generating MANIM code...")

    generator = CodeGenerator(model=args.model)

    if args.code_only:
        result = generator.generate(args.prompt)
        out_path = Path(args.output_dir) / f"{job_id}.py"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(result.code)
        print(f"[{job_id}] wrote {out_path}")
        print(f"[{job_id}] tokens — in: {result.input_tokens}  out: {result.output_tokens}  "
              f"cache_read: {result.cache_read_tokens}  cache_created: {result.cache_creation_tokens}")
        return 0

    renderer = Renderer(output_dir=Path(args.output_dir), quality=args.quality, timeout_seconds=args.timeout)
    pipeline = Pipeline(generator=generator, renderer=renderer, max_retries=args.retries)

    def progress(stage: str, data: dict):
        print(f"[{job_id}] {stage}: {data}")

    result = pipeline.run(args.prompt, job_id=job_id, on_progress=progress)

    if not result.ok:
        print(f"[{job_id}] FAILED after {result.attempts} attempt(s): {result.error}", file=sys.stderr)
        code_path = Path(args.output_dir) / f"{job_id}.py"
        code_path.parent.mkdir(parents=True, exist_ok=True)
        code_path.write_text(result.code)
        print(f"[{job_id}] last generated code saved to {code_path}", file=sys.stderr)
        return 1

    print(f"[{job_id}] DONE — video: {result.video_path}")
    print(f"[{job_id}] attempts: {result.attempts}")
    total_in = sum(g.input_tokens for g in result.generations)
    total_out = sum(g.output_tokens for g in result.generations)
    total_cache_read = sum(g.cache_read_tokens for g in result.generations)
    print(f"[{job_id}] tokens — in: {total_in}  out: {total_out}  cache_read: {total_cache_read}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
