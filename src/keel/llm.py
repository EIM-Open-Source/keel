"""Thin wrapper around the Anthropic SDK so agents depend on a small interface.

Anything with a ``complete(system, prompt) -> str`` method can stand in for Claude,
which keeps the pipeline testable without network calls (see tests/).
"""

from __future__ import annotations

from typing import Protocol

import anthropic

from .config import Settings

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLM(Protocol):
    def complete(self, system: str, prompt: str) -> str: ...


class ClaudeRefusedError(RuntimeError):
    pass


class ClaudeLLM:
    """Single-turn text generation with Claude (streaming, adaptive thinking, refusal fallbacks)."""

    def __init__(self, settings: Settings, client: anthropic.Anthropic | None = None):
        self.settings = settings
        # Zero-arg client reads ANTHROPIC_API_KEY or an `ant auth login` profile.
        self.client = client or anthropic.Anthropic()

    def request_options(self) -> dict:
        """Options shared by every request (also used by the orchestrator)."""
        opts: dict = {
            "model": self.settings.model,
            "output_config": {"effort": self.settings.effort},
        }
        if self.settings.fallbacks and self.settings.fallbacks != "off":
            # On a safety-classifier decline the API re-runs the request on a fallback model.
            opts["betas"] = [FALLBACK_BETA]
            opts["fallbacks"] = self.settings.fallbacks
        return opts

    def complete(self, system: str, prompt: str) -> str:
        with self.client.beta.messages.stream(
            max_tokens=self.settings.max_tokens,
            system=system,
            cache_control={"type": "ephemeral"},
            messages=[{"role": "user", "content": prompt}],
            **self.request_options(),
        ) as stream:
            message = stream.get_final_message()

        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            raise ClaudeRefusedError(f"Claude declined this request: {getattr(details, 'explanation', '') or 'no details'}")
        text = "".join(block.text for block in message.content if block.type == "text").strip()
        if message.stop_reason == "max_tokens":
            text += "\n\n> ⚠️ Output was cut off at the token limit. Ask for a revision or raise max_tokens."
        return text
