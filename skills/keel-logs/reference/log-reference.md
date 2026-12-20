# Keel log reference

## Fields

| Field | Meaning |
|---|---|
| `id` | line number; `keel logs show <id>`, "log #<id>" in error messages |
| `ts` | time, UTC, ISO 8601 with milliseconds |
| `level` / `severity` | debug 10, info 20, warning 30, error 40, critical 50 |
| `component` | agent, orchestrator, handoff, memory, tool, pack, mcp, web, cli, llm, system |
| `event` | short snake_case name (below); MCP calls use the action name, dashboard changes `POST /api/...` |
| `message` | one readable sentence |
| `agent`, `run_id`, `tool` | what the line is about, when known |
| `caller` | who asked: `mcp` (an AI app), `ui` (dashboard), `cli`, `system` |
| `process` | which Keel program wrote it: `mcp`, `ui`, `cli`, `app` |
| `duration_ms` | time taken (calls, tool runs, Claude calls) |
| `data` | JSON details: arguments, inputs, results, problems (secrets redacted) |
| `trace` | Python traceback for failures |
| `archived` | true on lines read back from monthly archives |

## Events by folder

- **agents/<agent>** — `run_started` (data: stages, brief length), `stage_saved` (stage, chars),
  `revision_requested` (stage, feedback), `stage_approved` (stage, notes from hooks),
  `run_completed`, `run_paused`, `stage_hook_failed` (error after approval, e.g. export or
  publish step), `agent_installed`; component `llm`: `stage_generated` (model, chars, revision),
  `stage_generation_failed`.
- **orchestrator** — the same events for `business-orchestrator`, and anything logged by it.
- **tools/<tool>** — `tool_run` (inputs, source, effects, start of output), `tool_failed`
  (message is the reason: missing secret, bad input, timeout, non-zero exit, HTTP error),
  `tool_installed`. **tools/_other** — `secret_set` / `secret_removed` (name only).
- **handoffs** — `handoff_proposed` (handoff_id, why), `handoff_started` (run started from it),
  `handoff_dismissed`.
- **memory** — `memory_saved` (scope, collection, key), `memory_forgotten`.
- **packs** — `pack_added` (warning when it has problems), `pack_updated`, `pack_synced`,
  `pack_removed`, `add_pack_failed` / `update_pack_failed` / `sync_pack_failed` / ...
- **system** — `server_started`; `extension_loaded` / `extension_failed` (an extension package,
  data.extension and data.hook say which); MCP actions (`start_run`, `approve_stage`, `run_tool`, ...;
  warning when Keel refused the call, error with traceback when Keel crashed; over the remote
  connector data.args.client names the app); remote connector sign-ins: `connector_registered`,
  `connector_sign_in` (data.code), `connector_approved` / `connector_denied`, `connector_connected`,
  `connector_revoked`, `share_started` / `share_stopped` (`keel share`); dashboard
  `POST|PUT|DELETE /api/...` with status, `request_failed` (500 with traceback);
  `command_failed` (CLI); `uncaught_exception`, `thread_exception`, Python library warnings
  (event = logger name); `logs_pruned`, `logs_backed_up`, `logs_prune_failed`; `profile_saved`.
- **errors** — copies of every warning, error and critical line.

## Reading common failures

| You see | Usually means |
|---|---|
| `tool_failed` "needs secret(s) X" | the owner hasn't added X: Tools page → the tool → Secrets |
| `tool_failed` "needs confirm" / external | the tool sends something outside Keel; ask the owner, then call with confirm |
| `tool_failed` "timed out" / exit code | the tool's code or the remote service failed; check `data.inputs`, try again, or hand off to tool-builder |
| MCP warning "Unknown agent" / "No run" | the AI app called with a wrong name or number; not a Keel bug |
| `request_failed`, `uncaught_exception`, MCP error with trace | a Keel bug: quote the last traceback line and the log id |
| `stage_hook_failed` | the stage was not approved because the after-approval step (export, publish) failed |
| `pack_added` warning with problems | a pack's agent or tool name clashes or has a mistake |
| `db_error` in a file line | the database couldn't be written at that moment; the line exists only in the files |

## Terminal recipes

```bash
keel logs stats --since 24h
keel logs search --level warning --since 24h
keel logs search --run 42 --level debug
keel logs search --folder tools/slack-notify --since 7d
keel logs search '"timed out"' --since 30d --archived
keel logs show 123
keel logs folders
keel logs export --folder errors --since 30d --out errors.csv
keel logs zip agents/blog-agent --since 30d
jq -c 'select(.level=="error")' logs/errors/2026-12-20.jsonl
zcat logs/archive/agents/blog-agent/2026-09.jsonl.gz | jq -c 'select(.run_id==42)'
```
