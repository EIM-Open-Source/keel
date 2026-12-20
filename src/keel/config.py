"""Runtime settings, read from environment variables with sensible defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import paths


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser().resolve() if value else default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _default_runs_dir() -> Path:
    return paths.home() / "exports" if paths.app_mode() else Path.cwd() / "runs"


@dataclass
class Settings:
    """Configuration shared by every agent.

    Environment variables (all optional):
      KEEL_MODEL       Claude model id (default: claude-opus-5-5)
      KEEL_EFFORT      low | medium | high | xhigh | max (default: high)
      KEEL_FALLBACKS   "default" to enable server-side refusal fallbacks, "off" to disable
      KEEL_HOME        base folder for everything below (default: the repo checkout, or
                                  the per-user app folder in the Mac app / extension; see paths.py)
      KEEL_SKILLS_DIR  where SKILL.md folders live (default: <home>/skills)
      KEEL_DATABASE_URL where state is kept (default: SQLite file <home>/data/keel.db;
                                   Postgres: postgresql+psycopg://user:pass@localhost:5432/keel)
      KEEL_RUNS_DIR    where `keel export` writes markdown copies
                                  (default: ./runs, or <home>/exports in app mode)
      KEEL_CONTEXT_DIR business context, e.g. business-profile.md (default: <home>/context)
      KEEL_PACKS_DIR   installed agent packs (default: <home>/packs; see packs.py)
      KEEL_TOOLS_DIR   your own tools (default: <home>/tools; see tools.py)
      KEEL_FILES_DIR   files that tools may read, e.g. CSV exports (default: <home>/files)
      KEEL_LOGS_DIR    log files, monthly archives and backups (default: <home>/logs; see logs.py)
      KEEL_LOG_LEVEL   lowest level recorded: debug | info | warning | error (default: info)
      KEEL_LOG_RETENTION_DAYS  days of logs kept in the database before archiving (default 90; 0 = forever)
      KEEL_LOG_FOLDER_RETENTION per-folder retention, e.g. "tools=30,errors=365,agents/blog-agent=180"
      KEEL_LOG_ARCHIVE_DAYS    days archives are kept (default 365; 0 = forever)
      KEEL_LOG_BACKUPS         how many log backups to keep (default 10)
      KEEL_LOG_BACKUP_DIR      where log backups go (default: <logs>/backups), e.g. a synced folder
    """

    model: str = field(default_factory=lambda: os.environ.get("KEEL_MODEL", "claude-opus-5-5"))
    effort: str = field(default_factory=lambda: os.environ.get("KEEL_EFFORT", "high"))
    fallbacks: str = field(default_factory=lambda: os.environ.get("KEEL_FALLBACKS", "default"))
    max_tokens: int = 64000
    skills_dir: Path = field(default_factory=lambda: _env_path("KEEL_SKILLS_DIR", paths.home() / "skills"))
    runs_dir: Path = field(default_factory=lambda: _env_path("KEEL_RUNS_DIR", _default_runs_dir()))
    context_dir: Path = field(default_factory=lambda: _env_path("KEEL_CONTEXT_DIR", paths.home() / "context"))
    packs_dir: Path = field(default_factory=lambda: _env_path("KEEL_PACKS_DIR", paths.home() / "packs"))
    tools_dir: Path = field(default_factory=lambda: _env_path("KEEL_TOOLS_DIR", paths.home() / "tools"))
    files_dir: Path = field(default_factory=lambda: _env_path("KEEL_FILES_DIR", paths.home() / "files"))
    logs_dir: Path = field(default_factory=lambda: _env_path("KEEL_LOGS_DIR", paths.home() / "logs"))
    log_level: str = field(default_factory=lambda: os.environ.get("KEEL_LOG_LEVEL", "info").lower())
    log_retention_days: int = field(default_factory=lambda: _env_int("KEEL_LOG_RETENTION_DAYS", 90))
    log_folder_retention: str = field(default_factory=lambda: os.environ.get("KEEL_LOG_FOLDER_RETENTION", ""))
    log_archive_days: int = field(default_factory=lambda: _env_int("KEEL_LOG_ARCHIVE_DAYS", 365))
    log_backups_keep: int = field(default_factory=lambda: _env_int("KEEL_LOG_BACKUPS", 10))
    log_backup_dir: Path | None = field(
        default_factory=lambda: _env_path("KEEL_LOG_BACKUP_DIR", None) if os.environ.get("KEEL_LOG_BACKUP_DIR") else None)
    database_url: str = field(
        default_factory=lambda: os.environ.get("KEEL_DATABASE_URL")
        or f"sqlite:///{paths.database_file()}"
    )
    _store: object = field(default=None, repr=False, compare=False)
    _log: object = field(default=None, repr=False, compare=False)

    @property
    def log(self):
        """This process's system log (logs.EventLog)."""
        from .logs import get_log

        return get_log(self)

    def store(self):
        """The shared Store for this process (created on first use)."""
        if self._store is None:
            from .store import Store

            if self.database_url.startswith("sqlite:///"):
                Path(self.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
            self._store = Store(self.database_url)
        return self._store

    def skill_sources(self) -> list[tuple[str, Path]]:
        """Where agents come from: local skills first, then every installed agent pack, then extensions."""
        from .packs import list_packs

        from . import extensions

        packs = [(p.name, p.skills_dir) for p in list_packs(self.packs_dir)[0]]
        return [("local", self.skills_dir)] + packs + extensions.skill_dirs(self)

    def tool_sources(self) -> list[tuple[str, Path]]:
        """Where tools come from: your own (and the built-in) tools first, then every pack's tools/, then extensions."""
        from .packs import list_packs

        from . import extensions

        packs = [(p.name, p.tools_dir) for p in list_packs(self.packs_dir)[0]]
        return [("local", self.tools_dir)] + packs + extensions.tool_dirs(self)

    def business_profile(self) -> str:
        """Return the business profile text, or "" if none has been written yet."""
        path = self.context_dir / "business-profile.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""
