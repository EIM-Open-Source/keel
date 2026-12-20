---
name: install
title: Install — put it to work
output: 05-install.md
checkpoint: true
---

Goal: agents actually use the tool, and the owner knows how to look after it.

1. For each agent that should use it, propose the change to its SKILL.md (add the tool to
   `agent.tools`, and a sentence in its Tools section on when to use it). Apply it with
   `install_agent` (same destination, overwrite=true) only after the owner agrees, or tell them
   where to edit it in the dashboard.
2. `remember` the service in the shared `integrations` collection (key: the service name) and
   any follow-up tool ideas in `tool-ideas`.
3. If it is in a pack, ask whether to share it now. Only with a clear yes, `sync_pack` with a
   short message (it commits and pushes to their repository).

Write:
- **Installed** — tool name, destination, path, effects, secrets it uses.
- **Used by** — agents updated (or to update).
- **How to try it** — a sentence to say in Claude, and the dashboard page (Tools → name) where
  they can run it, see recent runs and change its secrets.
- **Next** — 2–3 follow-up tools worth building.
