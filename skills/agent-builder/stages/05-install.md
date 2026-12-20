---
name: install
title: Install — add it to the system
output: 05-install.md
checkpoint: true
---

Goal: install the agent where the owner chose and show them how to use it.

1. Confirm the destination with the owner (`list_packs` shows the options). If they need a
   new pack: `new_pack` (ask for the folder path and pack name), or `add_pack` with their
   repository's git URL if it already exists.
2. Call `install_agent` with the destination, the name and the final files map.
3. If it went into a pack: ask whether to share it now. Only with a clear yes, call
   `sync_pack` with a short commit message; it commits and pushes to their repository using
   this computer's git login.
4. If it is in "My agents" inside the open-source checkout, tell them how to contribute it
   (commit on a branch and open a pull request) — and only if it contains nothing proprietary.

Then write:
- **Installed** — name, title, destination and path.
- **How to use it** — the exact sentence to say in Claude, and that the `+` menu shows it after
  restarting Claude Desktop.
- **Next improvements** — 2–3 ideas, which you may `remember` in `agent-ideas`.
