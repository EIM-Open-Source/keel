# Changelog

Keel follows [semantic versioning](https://semver.org/). Until 1.0, a minor version (0.x) may
change the extension hooks, the MCP tools or the database; a patch version never does.
Releases are tagged `vX.Y.Z`, and CI attaches the `.mcpb` and Mac app to each one.

## Unreleased

- Clarity agent: now starts with "what would you like clarity on?" and a menu (what to sell,
  your offer, getting known, getting customers, systems and time, or not sure) instead of a fixed
  six-part interview. Stages are now focus → deep dive (a playbook per area) → insights (the real
  issue, patterns, and ideas for new agents or tools) → clarity report, whose hand-offs can go to
  the agent-builder and tool-builder. Runs started with the old stages show the new ones; the
  Mac app keeps a user's existing copy of an agent, so app installs pick this up only on a fresh
  install.
- Business profile by interview: the Business Orchestrator asks about eight questions, reads the
  owner's website if given, shows the draft and saves it with `save_business_profile` after
  their OK. New MCP prompt `set-up-business-profile`; the manual editor stays.
- Dashboard: Welcome is now connect → business profile (interview or by hand) → start talking,
  with two clear ways in (the orchestrator for a goal, one agent when you know which); the
  Talk and Profile pages show the same.
- Remote connector: Keel's MCP server is its own OAuth server. Apps (Claude custom connectors,
  ChatGPT, always-on assistants) sign in with the owner's approval of a short code, in the
  dashboard's Connect page, the `keel share` terminal or `keel connector approve`. Per-app
  access that can be disconnected; tokens stored hashed; every MCP call logs which app made it.
  The private token URL keeps working. docs/remote-connector.md.
- `keel share`: this computer's connector on the internet through Tailscale Funnel, a Cloudflare
  quick tunnel or your own proxy. `keel mcp --http --public-url`.
- Cloud servers: Caddy routes sign-in paths to Keel (`sudo keel-update` to pick it up).
- docs/roadmap.md: where Keel is heading with always-on assistants.
- Makefile: help grouped into sections with colors (off with NO_COLOR=1 or when piped); targets
  install only when pyproject.toml changes; new `share`, `connectors`, `connector-approve`,
  `connector-revoke`, `extensions`, `reinstall`, `test-pg` and `version`; clear usage errors.

## 0.1.0 — 2026-12-20

First tagged release.

- Agents: blog, event, clarity, offer and daily check-in, with the business orchestrator,
  hand-offs between agents and a status board.
- Agent Builder and agent packs (agents and tools from separate, often private, git repos).
- Shared agent memory.
- Tools layer: TOOL.md format (command or http), secrets, effects and confirmations, Tool Builder.
- System log: one searchable log, folders per agent and tool, retention, archives, backups and the
  Keel Logs skill.
- MCP server for Claude Desktop and Claude Code; local dashboard; SQLite or Postgres.
- Claude Desktop extension (.mcpb) and a Mac app; deploy to your own cloud server.
- Extensions: Python packages that add MCP tools, dashboard pages, bundled agents and tools,
  and branding without changing Keel (docs/extensions.md). `keel extensions`, `keel --version`.
