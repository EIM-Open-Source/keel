# Changelog

Keel follows [semantic versioning](https://semver.org/). Until 1.0, a minor version (0.x) may
change the extension hooks, the MCP tools or the database; a patch version never does.
Releases are tagged `vX.Y.Z`, and CI attaches the `.mcpb` and Mac app to each one.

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
