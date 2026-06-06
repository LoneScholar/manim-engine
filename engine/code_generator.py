"""Claude API client that turns a natural-language prompt into MANIM Python code.

Uses prompt caching on the large system prompt so repeated requests within
5 minutes hit the cache and pay ~10x less for input tokens.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from anthropic import Anthropic

DEFAULT_MODEL = "claude-sonnet-4-6"
SYSTEM_PROMPT_PATH = Path(__file__).parent / "prompts" / "system.md"


@dataclass
class GenerationResult:
    code: str
    raw_response: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_creation_tokens: int
    cache_read_tokens: int


class CodeGenerator:
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = DEFAULT_MODEL,
        system_prompt_path: Path = SYSTEM_PROMPT_PATH,
    ):
        self.client = Anthropic(api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"))
        self.model = model
        self.system_prompt = system_prompt_path.read_text()

    def generate(self, user_prompt: str, max_tokens: int = 4096) -> GenerationResult:
        """Generate MANIM code from a user prompt."""
        response = self.client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=[
                {
                    "type": "text",
                    "text": self.system_prompt,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": user_prompt}],
        )

        raw = "".join(block.text for block in response.content if block.type == "text")
        code = _extract_python(raw)

        usage = response.usage
        return GenerationResult(
            code=code,
            raw_response=raw,
            model=response.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_creation_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
            cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        )

    def repair(self, user_prompt: str, broken_code: str, error: str, max_tokens: int = 4096) -> GenerationResult:
        """Ask Claude to fix code that failed validation or rendering."""
        repair_msg = (
            f"The following MANIM code was generated for the prompt: \"{user_prompt}\"\n\n"
            f"```python\n{broken_code}\n```\n\n"
            f"It failed with this error:\n```\n{error}\n```\n\n"
            "Return a corrected version. Output only the Python code, no commentary."
        )

        response = self.client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=[
                {
                    "type": "text",
                    "text": self.system_prompt,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": repair_msg}],
        )

        raw = "".join(block.text for block in response.content if block.type == "text")
        code = _extract_python(raw)

        usage = response.usage
        return GenerationResult(
            code=code,
            raw_response=raw,
            model=response.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_creation_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
            cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        )


_FENCE_RE = re.compile(r"```(?:python)?\s*\n(.*?)```", re.DOTALL)


def _extract_python(text: str) -> str:
    """If the model wrapped code in fences despite instructions, strip them."""
    match = _FENCE_RE.search(text)
    if match:
        return match.group(1).strip()
    return text.strip()
