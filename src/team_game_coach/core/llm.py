"""Small LLM interface, so agents can be tested without a network or an API key."""

from __future__ import annotations

import os
from typing import Protocol

DEFAULT_MODEL = "claude-opus-5-6"


class LLM(Protocol):
    def complete(self, system: str, prompt: str) -> str: ...


class ClaudeLLM:
    def __init__(self, model: str | None = None):
        try:
            import anthropic
        except ImportError as error:
            raise RuntimeError("Install the LLM extra: pip install -e '.[llm]'") from error
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("Set ANTHROPIC_API_KEY to use --llm.")
        self._client = anthropic.Anthropic()
        self._model = model or os.environ.get("TGC_MODEL") or DEFAULT_MODEL

    def complete(self, system: str, prompt: str) -> str:
        message = self._client.messages.create(
            model=self._model,
            max_tokens=4000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(block.text for block in message.content if block.type == "text").strip()
        if not text:
            raise RuntimeError(f"The model returned no text (stop reason: {message.stop_reason}).")
        return text
