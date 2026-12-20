"""Optional Python hooks per agent.

An agent works with no Python at all: its behaviour comes from its skill folder. Add a
hooks class here when an agent needs code, e.g. validating structured output or calling an
external platform after a stage is approved.
"""

from __future__ import annotations

from .base import AgentHooks
from .blog import BlogHooks
from .event import EventHooks

_REGISTRY: dict[str, type[AgentHooks]] = {
    "blog-agent": BlogHooks,
    "event-agent": EventHooks,
}


def hooks_for(agent_name: str) -> AgentHooks:
    return _REGISTRY.get(agent_name, AgentHooks)()


def on_stage_approved(agent_name: str, stage, output: str, ws, settings) -> list[str]:
    """Everything that happens when the owner approves a stage, for every agent:

    1. the agent's own Python hooks (if any);
    2. a ```business-profile block replaces the business profile (the old one is kept in the run);
    3. a ```handoffs block puts work for other agents on the board.
    """
    from ..handoffs import extract_profile, record_handoffs
    from ..skills import discover_agents

    notes = list(hooks_for(agent_name).after_stage(stage, output, ws))
    profile = extract_profile(output)
    if profile:
        path = settings.context_dir / "business-profile.md"
        if path.exists():
            ws.save("business-profile.previous.md", path.read_text(encoding="utf-8"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(profile + "\n", encoding="utf-8")
        notes.append("✅ Business profile updated (the previous one is saved in this run as business-profile.previous.md)")
    known = set(discover_agents(settings.skill_sources()))
    notes += record_handoffs(ws.store, ws.run_id, output, known)
    return notes


__all__ = ["AgentHooks", "BlogHooks", "EventHooks", "hooks_for", "on_stage_approved"]
