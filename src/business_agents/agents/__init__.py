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


__all__ = ["AgentHooks", "BlogHooks", "EventHooks", "hooks_for"]
