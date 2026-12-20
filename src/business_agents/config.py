"""Runtime settings, read from environment variables with sensible defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import paths


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser().resolve() if value else default


def _default_runs_dir() -> Path:
    return paths.home() / "exports" if paths.app_mode() else Path.cwd() / "runs"


@dataclass
class Settings:
    """Configuration shared by every agent.

    Environment variables (all optional):
      BUSINESS_AGENTS_MODEL       Claude model id (default: claude-opus-5-5)
      BUSINESS_AGENTS_EFFORT      low | medium | high | xhigh | max (default: high)
      BUSINESS_AGENTS_FALLBACKS   "default" to enable server-side refusal fallbacks, "off" to disable
      BUSINESS_AGENTS_HOME        base folder for everything below (default: the repo checkout, or
                                  the per-user app folder in the Mac app / extension; see paths.py)
      BUSINESS_AGENTS_SKILLS_DIR  where SKILL.md folders live (default: <home>/skills)
      BUSINESS_AGENTS_DATABASE_URL where state is kept (default: SQLite file <home>/data/business-agents.db;
                                   Postgres: postgresql+psycopg://user:pass@localhost:5432/business_agents)
      BUSINESS_AGENTS_RUNS_DIR    where `business-agents export` writes markdown copies
                                  (default: ./runs, or <home>/exports in app mode)
      BUSINESS_AGENTS_CONTEXT_DIR business context, e.g. business-profile.md (default: <home>/context)
      BUSINESS_AGENTS_PACKS_DIR   installed agent packs (default: <home>/packs; see packs.py)
    """

    model: str = field(default_factory=lambda: os.environ.get("BUSINESS_AGENTS_MODEL", "claude-opus-5-5"))
    effort: str = field(default_factory=lambda: os.environ.get("BUSINESS_AGENTS_EFFORT", "high"))
    fallbacks: str = field(default_factory=lambda: os.environ.get("BUSINESS_AGENTS_FALLBACKS", "default"))
    max_tokens: int = 64000
    skills_dir: Path = field(default_factory=lambda: _env_path("BUSINESS_AGENTS_SKILLS_DIR", paths.home() / "skills"))
    runs_dir: Path = field(default_factory=lambda: _env_path("BUSINESS_AGENTS_RUNS_DIR", _default_runs_dir()))
    context_dir: Path = field(default_factory=lambda: _env_path("BUSINESS_AGENTS_CONTEXT_DIR", paths.home() / "context"))
    packs_dir: Path = field(default_factory=lambda: _env_path("BUSINESS_AGENTS_PACKS_DIR", paths.home() / "packs"))
    database_url: str = field(
        default_factory=lambda: os.environ.get("BUSINESS_AGENTS_DATABASE_URL")
        or f"sqlite:///{paths.home() / 'data' / 'business-agents.db'}"
    )
    _store: object = field(default=None, repr=False, compare=False)

    def store(self):
        """The shared Store for this process (created on first use)."""
        if self._store is None:
            from .store import Store

            if self.database_url.startswith("sqlite:///"):
                Path(self.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
            self._store = Store(self.database_url)
        return self._store

    def skill_sources(self) -> list[tuple[str, Path]]:
        """Where agents come from: local skills first, then every installed agent pack."""
        from .packs import list_packs

        return [("local", self.skills_dir)] + [(p.name, p.skills_dir) for p in list_packs(self.packs_dir)[0]]

    def business_profile(self) -> str:
        """Return the business profile text, or "" if none has been written yet."""
        path = self.context_dir / "business-profile.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""
