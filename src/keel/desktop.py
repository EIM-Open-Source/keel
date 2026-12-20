"""Connect the MCP server to Claude Desktop by adding it to claude_desktop_config.json."""

from __future__ import annotations

import json
import os
import platform
import shutil
import sys
from datetime import datetime
from pathlib import Path

from . import paths
from .config import Settings

SERVER_NAME = "keel"
LEGACY_SERVER_NAMES = ("business-agents",)  # what this project was called before Keel


def config_path() -> Path:
    """Where Claude Desktop keeps its config on this operating system."""
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if system == "Windows":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Claude" / "claude_desktop_config.json"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "Claude" / "claude_desktop_config.json"


def server_entry(settings: Settings | None = None) -> dict:
    """The mcpServers entry.

    From the Mac app: the app's own executable with ``mcp`` (it finds its data folder itself).
    From a checkout: this venv's Python runs the server, with absolute paths everywhere.
    """
    if paths.is_frozen():
        return {"command": sys.executable, "args": ["mcp"]}
    settings = settings or Settings()
    return {
        "command": sys.executable,
        "args": ["-m", "keel.mcp_server"],
        "env": {
            "KEEL_DATABASE_URL": settings.database_url,
            "KEEL_SKILLS_DIR": str(settings.skills_dir),
            "KEEL_CONTEXT_DIR": str(settings.context_dir),
            "KEEL_RUNS_DIR": str(settings.runs_dir),
            "KEEL_PACKS_DIR": str(settings.packs_dir),
        },
    }


def snippet(settings: Settings | None = None) -> str:
    return json.dumps({"mcpServers": {SERVER_NAME: server_entry(settings)}}, indent=2)


def codex_snippet(settings: Settings | None = None) -> str:
    """The same server for OpenAI's Codex (~/.codex/config.toml)."""
    entry = server_entry(settings)
    q = lambda v: json.dumps(v)  # TOML basic strings use the same escaping as JSON
    lines = [f"[mcp_servers.{SERVER_NAME}]", f"command = {q(entry['command'])}",
             f"args = [{', '.join(q(a) for a in entry['args'])}]"]
    if entry.get("env"):
        lines += ["", f"[mcp_servers.{SERVER_NAME}.env]"] + [f"{k} = {q(v)}" for k, v in entry["env"].items()]
    return "\n".join(lines)


def extension_installed() -> bool:
    """True if the Keel Claude Desktop extension (.mcpb) looks installed."""
    folder = config_path().parent / "Claude Extensions"
    try:
        return any(n in p.name for p in folder.iterdir() if p.is_dir() for n in (SERVER_NAME, *LEGACY_SERVER_NAMES))
    except OSError:
        return False


def is_installed(path: Path | None = None) -> bool:
    path = path or config_path()
    try:
        return SERVER_NAME in json.loads(path.read_text(encoding="utf-8")).get("mcpServers", {})
    except (OSError, ValueError):
        return False


def install(settings: Settings | None = None, path: Path | None = None) -> tuple[Path, Path | None]:
    """Add or update our server in the config. Other servers are kept; the old file is backed up.

    Returns (config path, backup path or None).
    """
    path = path or config_path()
    config: dict = {}
    backup = None
    if path.exists():
        text = path.read_text(encoding="utf-8")
        try:
            config = json.loads(text) if text.strip() else {}
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path} is not valid JSON ({exc}); fix or remove it, then try again") from exc
        backup = path.with_name(f"{path.name}.{datetime.now():%Y%m%d-%H%M%S}.bak")
        shutil.copy2(path, backup)
    servers = config.setdefault("mcpServers", {})
    for old in LEGACY_SERVER_NAMES:  # the pre-rename entry points at code that no longer exists
        servers.pop(old, None)
    servers[SERVER_NAME] = server_entry(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return path, backup
