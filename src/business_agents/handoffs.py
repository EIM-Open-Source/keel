"""Hand-offs: how one agent passes work to another.

An agent's approved output can contain a fenced block with the info string ``handoffs``
holding a JSON array of ``{"agent", "title", "brief", "why"}``. When the stage is approved,
each item becomes a *proposed* hand-off on the board. The orchestrator (or the owner) starts
it later, which creates a run for the target agent linked back to where the idea came from.
"""

from __future__ import annotations

import json
import re

_FENCE = re.compile(r"```handoffs[ \t]*\n(.*?)\n```", re.S)
_PROFILE = re.compile(r"```business-profile[ \t]*\n(.*?)\n```", re.S)


def extract_handoffs(text: str) -> tuple[list[dict], list[str]]:
    """Return (valid hand-offs, problems) from every ``handoffs`` block in ``text``."""
    items: list[dict] = []
    problems: list[str] = []
    for block in _FENCE.findall(text or ""):
        try:
            data = json.loads(block)
        except json.JSONDecodeError as exc:
            problems.append(f"A handoffs block is not valid JSON ({exc.msg}); nothing from it was added.")
            continue
        if isinstance(data, dict):
            data = [data]
        for item in data if isinstance(data, list) else []:
            if not isinstance(item, dict) or not all(str(item.get(k, "")).strip() for k in ("agent", "title", "brief")):
                problems.append("Skipped a hand-off without agent, title and brief.")
                continue
            items.append({k: str(item.get(k, "")).strip() for k in ("agent", "title", "brief", "why")})
    return items, problems


def extract_profile(text: str) -> str | None:
    match = _PROFILE.search(text or "")
    return match.group(1).strip() if match else None


def record_handoffs(store, run_id: int, text: str, known_agents: set[str]) -> list[str]:
    """Create proposed hand-offs from ``text``; return messages for the person."""
    items, notes = extract_handoffs(text)
    for item in items:
        if item["agent"] not in known_agents:
            notes.append(f"⚠️ Skipped hand-off {item['title']!r}: no agent named {item['agent']!r}.")
            continue
        h = store.create_handoff(item["agent"], item["title"], item["brief"], item["why"], from_run_id=run_id)
        notes.append(f"📋 Hand-off #{h['id']} for {h['agent']}: {h['title']}")
    return notes
