# Keel — notes for Claude

- `skills/` is the source of truth for agent behaviour. Each agent = `SKILL.md` (frontmatter
  `name` matching the folder, `description`, and `agent.stages` list) + `stages/NN-<stage>.md`
  (frontmatter `name`, `title`, `output`, `checkpoint`). Python loads these files; don't
  duplicate prompt text in Python.
- When acting as an agent here, follow its SKILL.md: one stage at a time, save each stage with
  the keel MCP tools (`start_run`, `save_stage_output`, `approve_stage`), stop for
  review after each stage, never invent facts.
- Run state lives in the database via `store.py` (SQLite default, Postgres optional). Keep all
  SQL in `store.py` and make it work on both; the MCP server must never print to stdout.
- `make ui` serves `src/keel/web/` (stdlib only, localhost only); keep it dependency-free.
- Read `context/business-profile.md` (if it exists) before doing any agent work.
- Never publish to an external platform (event platforms, CMSs, social) without the user's
  explicit approval of the final content.
- Tests: `pytest` (no API key needed; uses a fake LLM). Keep them passing when adding agents.
- Paths come from `paths.py`: repo checkout for developers, a per-user folder in app mode
  (Mac app / `.mcpb` extension). Don't hard-code repo-relative paths elsewhere.
- Packaging lives in `packaging/` (`build_mcpb.py`, `macos/` PyInstaller spec + DMG script).
  When you add an MCP tool, add it to `TOOLS` in `build_mcpb.py` (a test checks they match).
- Agents talk to each other through hand-offs (```handoffs blocks / `hand_off`) and the board
  (`get_status_board`), not by calling each other directly.
- Agent memory: one `memories` table for all agents. Declare collections under `agent.memory`
  in SKILL.md instead of adding tables or columns per agent.
- Agent packs (separate git repos of agents) install into the git-ignored `packs/`; never copy
  a pack's (possibly proprietary) agents into `skills/`. Spec: docs/agent-packs.md.
- Tools (`tools/`, spec in docs/tools.md): one folder per tool with `TOOL.md` (+ code). Command
  tools take JSON on stdin and print JSON; http tools are declared in TOOL.md. Declare
  `effects` honestly (`external` = sends/changes anything outside Keel and needs confirm), and
  `secrets` by name only — never put secret values in files or ask for them in chat. Built-in
  tools use only the standard library (they must run in the Mac app). Agents list tools under
  `agent.tools`; `tests/test_tools.py` checks every listed tool exists.
- System log (`logs.py`, spec in docs/logging.md): log through `settings.log` (or `self._log` in
  `service.py`) with a component, a short snake_case event and agent/run_id/tool where known —
  not `print` (the MCP server owns stdout) and not new log tables. Log failures with `exc=` so the
  traceback is kept. Never put secret values in messages or data (redaction is a safety net, not
  a licence). Writing a log line must never raise. Lines also go to the folder tree
  (`logs/<folder>/YYYY-MM-DD.jsonl`, `folder_for` in logs.py): a new component needs a folder
  rule there and in `folder_filters`, and an update to `skills/keel-logs` (how Claude reads logs).
- Extensions (`extensions.py`, spec in docs/extensions.md) add MCP tools, dashboard pages,
  agents, tools and branding from separate packages. Keep the hooks stable within a minor
  version, list changes in CHANGELOG.md, and never put an extension's own (possibly
  proprietary) code into this repo. Use `extensions.app_name()` where the product name is shown.
  A loading or hook failure must be logged, never raised. Bump the version in both
  `pyproject.toml` and `keel/__init__.py` (a test checks they match).
- Agents come from several sources: use `settings.skill_sources()` / `discover_agents(...)`,
  not `settings.skills_dir` alone, when listing agents (tools: `settings.tool_sources()`).
- Remote connector (`oauth.py`, `share.py`, spec in docs/remote-connector.md): no app gets a
  token without the owner approving its sign-in code; keep tokens hashed (`oauth_*` tables in
  store.py) and never log or show a token. `keel share` passes the public URL to `run_http`; it
  must not set `KEEL_PUBLIC_URL` (that is server mode). Ideas for what comes next are in
  docs/roadmap.md; keep it current when one ships.
- Cloud servers (`deploy/`): Caddy does HTTPS and the dashboard password, Keel's MCP server checks tokens (oauth.py); the
  Python servers stay on 127.0.0.1. `KEEL_PUBLIC_URL` turns on server mode: anything
  that touches the local machine (Claude Desktop config, opening browsers, ~/Downloads) must call
  `_local_only` in `web/server.py`. Deploy scripts must keep working on macOS's bash 3.2 and
  pass `shellcheck -S warning` (tests/test_deploy.py checks).
