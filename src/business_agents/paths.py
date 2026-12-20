"""Where things live, in the two ways this project runs.

* **Repo mode** (developers, `make ...`): everything is in the git checkout — skills/,
  context/, data/.
* **App mode** (the Mac app and the Claude Desktop extension): each user gets a folder of
  their own, seeded on first run from the bundled defaults:
    macOS    ~/Library/Application Support/Business Agents
    Windows  %APPDATA%\\Business Agents
    Linux    ~/.local/share/business-agents
  The Mac app and the extension use the same folder, so they share agents and runs.

App mode is on when running as a frozen app (PyInstaller) or BUSINESS_AGENTS_APP_MODE=1.
BUSINESS_AGENTS_HOME overrides the folder in either mode.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import sys
from pathlib import Path

APP_NAME = "Business Agents"
REPO_ROOT = Path(__file__).resolve().parents[2]


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_mode() -> bool:
    return is_frozen() or os.environ.get("BUSINESS_AGENTS_APP_MODE") == "1"


def user_data_dir() -> Path:
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    if system == "Windows":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "business-agents"


def resources_dir() -> Path:
    """Where the bundled default skills/templates/context ship."""
    if os.environ.get("BUSINESS_AGENTS_RESOURCES"):
        return Path(os.environ["BUSINESS_AGENTS_RESOURCES"]).expanduser()
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return REPO_ROOT


def home() -> Path:
    if os.environ.get("BUSINESS_AGENTS_HOME"):
        return Path(os.environ["BUSINESS_AGENTS_HOME"]).expanduser().resolve()
    return user_data_dir() if app_mode() else REPO_ROOT


def seed_home(target: Path | None = None, resources: Path | None = None) -> list[str]:
    """Copy bundled defaults into the user's folder. Never overwrites what is already there,
    so edits to skills and the business profile survive app updates. Returns what was added."""
    target = target or home()
    resources = resources or resources_dir()
    added: list[str] = []
    for sub in ("skills", "templates"):
        src = resources / sub
        if not src.is_dir():
            continue
        for item in sorted(src.iterdir()):
            dest = target / sub / item.name
            if item.is_dir() and not dest.exists():
                shutil.copytree(item, dest)
                added.append(f"{sub}/{item.name}")
    example = resources / "context" / "business-profile.example.md"
    profile = target / "context" / "business-profile.md"
    if example.exists() and not profile.exists():
        profile.parent.mkdir(parents=True, exist_ok=True)
        text = example.read_text(encoding="utf-8")
        # The example's intro talks about copying files in the repo; app users just fill it in.
        text = re.sub(r"\nCopy this file.*?\n\n", "\nFill this in (short answers are fine). Every agent reads it.\n\n", text, count=1, flags=re.S)
        profile.write_text(text, encoding="utf-8")
        added.append("context/business-profile.md")
    (target / "data").mkdir(parents=True, exist_ok=True)
    return added


def public_url() -> str:
    """Set on a cloud server (deploy/): the HTTPS address people reach the dashboard and MCP at."""
    return os.environ.get("BUSINESS_AGENTS_PUBLIC_URL", "").rstrip("/")


def server_mode() -> bool:
    return bool(public_url())


def open_url(url: str) -> bool:
    """Open a URL in the default browser without touching our stdout (the MCP channel)."""
    import subprocess

    if server_mode():
        return False  # nobody is sitting at a server's screen

    system = platform.system()
    try:
        if system == "Windows":
            os.startfile(url)  # type: ignore[attr-defined]
            return True
        cmd = ["open", url] if system == "Darwin" else ["xdg-open", url]
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False
