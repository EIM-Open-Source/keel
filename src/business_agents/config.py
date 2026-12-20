"""Runtime settings, read from environment variables with sensible defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Repository root = two levels above this file's package dir (src/business_agents -> repo).
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser().resolve() if value else default


@dataclass
class Settings:
    """Configuration shared by every agent.

    Environment variables (all optional):
      BUSINESS_AGENTS_MODEL       Claude model id (default: claude-opus-5-5)
      BUSINESS_AGENTS_EFFORT      low | medium | high | xhigh | max (default: high)
      BUSINESS_AGENTS_FALLBACKS   "default" to enable server-side refusal fallbacks, "off" to disable
      BUSINESS_AGENTS_SKILLS_DIR  where SKILL.md folders live (default: <repo>/skills)
      BUSINESS_AGENTS_RUNS_DIR    where outputs are written (default: ./runs)
      BUSINESS_AGENTS_CONTEXT_DIR business context, e.g. business-profile.md (default: <repo>/context)
    """

    model: str = field(default_factory=lambda: os.environ.get("BUSINESS_AGENTS_MODEL", "claude-opus-5-5"))
    effort: str = field(default_factory=lambda: os.environ.get("BUSINESS_AGENTS_EFFORT", "high"))
    fallbacks: str = field(default_factory=lambda: os.environ.get("BUSINESS_AGENTS_FALLBACKS", "default"))
    max_tokens: int = 64000
    skills_dir: Path = field(default_factory=lambda: _env_path("BUSINESS_AGENTS_SKILLS_DIR", _REPO_ROOT / "skills"))
    runs_dir: Path = field(default_factory=lambda: _env_path("BUSINESS_AGENTS_RUNS_DIR", Path.cwd() / "runs"))
    context_dir: Path = field(default_factory=lambda: _env_path("BUSINESS_AGENTS_CONTEXT_DIR", _REPO_ROOT / "context"))

    def business_profile(self) -> str:
        """Return the business profile text, or "" if none has been written yet."""
        path = self.context_dir / "business-profile.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""
