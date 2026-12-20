"""Keel: the agent structure under your AI tools."""

import os as _os

# This project used to be called Business Agents. Keep old settings (in .env files, Claude
# Desktop configs and servers) working: BUSINESS_AGENTS_X counts as KEEL_X unless that's set.
for _name, _value in list(_os.environ.items()):
    if _name.startswith("BUSINESS_AGENTS_"):
        _os.environ.setdefault("KEEL_" + _name.removeprefix("BUSINESS_AGENTS_"), _value)

from .config import Settings
from .skills import AgentSkill, Stage, discover_agents, load_skill

__all__ = ["Settings", "AgentSkill", "Stage", "discover_agents", "load_skill"]
__version__ = "0.1.0"
