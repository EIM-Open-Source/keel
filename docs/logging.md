# The system log

Keel keeps one searchable, time-stamped record of everything that happens in it, so that when
something goes wrong you can find out what, where and why, see what led up to it, and pull the
lines out for a report. Code: `src/keel/logs.py`; storage: the `logs` table in `store.py`.

## What gets logged

| Part (`component`) | Events (examples) |
|---|---|
| `agent` | `run_started`, `stage_saved`, `revision_requested`, `stage_approved`, `run_completed`, `agent_installed`, `stage_hook_failed` |
| `orchestrator` | anything about the `business-orchestrator` agent |
| `handoff` | `handoff_proposed`, `handoff_started`, `handoff_dismissed` |
| `memory` | `memory_saved`, `memory_forgotten` |
| `tool` | `tool_run` (inputs, time taken, start of the output), `tool_failed`, `tool_installed`, `secret_set` (the name only) |
| `pack` | `pack_added`, `pack_updated`, `pack_removed`, `pack_synced`, `*_failed` |
| `mcp` | every call from Claude or another AI app, named after the MCP tool (`start_run`, `run_tool`, ...); read-only calls at debug level |
| `web` | every change made in the dashboard (`POST /api/...`) and every failed request |
| `cli` | `command_failed` |
| `llm` | `stage_generated` / `stage_generation_failed` when Keel calls Claude itself (`keel run`) |
| `system` | `server_started`, `uncaught_exception`, `thread_exception`, Python warnings and errors from libraries, `logs_pruned`, `logs_backed_up`, `profile_saved` |

Each line has:

| Field | |
|---|---|
| `id`, `ts` | number and time (UTC, milliseconds) |
| `level` | `debug`, `info`, `warning`, `error`, `critical` |
| `component`, `event` | the part of Keel and a short name for what happened |
| `message` | one readable sentence |
| `agent`, `run_id`, `tool` | what it is about, when known: the keys you filter by |
| `caller`, `process` | who asked (`mcp`, `ui`, `cli`, `system`) and which Keel process wrote it (`mcp`, `ui`, `cli`, `app`) |
| `duration_ms` | how long it took, for calls and tool runs |
| `data` | JSON details (arguments, inputs, results), secrets redacted |
| `trace` | the Python traceback, for failures |

Unexpected failures never disappear: the MCP server answers with an error naming the log line
(`log #123`), the dashboard answers 500 with the line's id (shown in the error toast), and the
CLI prints `keel logs show 123`.

## Finding things

**Dashboard → Logs.** The top shows lines, errors and warnings for the period, a bar per day
(red part: warnings and errors) and the most frequent problems; click one to filter by it. Below:

- search box: every word must appear somewhere in the line (message, event, details, traceback,
  agent, tool); `"exact phrase"`; `-word` excludes;
- filters: level ("warnings and errors" means *at least* warning), part, agent, tool, run number,
  time range (15 minutes to 90 days, everything, or a custom UTC range), *include archives*;
- click a line for its details, traceback, "everything 2 minutes either side" and "whole run";
- **Live** follows new lines every 2 seconds with the current filters;
- **Export CSV / JSON lines** downloads exactly what the filters match (archives too if ticked).

A filtered view is a link (`#/logs?agent=blog-agent&level=error&since=7d`), so you can bookmark
or share it. Run pages link to "everything logged for this run"; tool pages to their logs.

**Claude and other AI apps** have `search_logs` (same filters) and `get_log_stats`. Try *"Look at
Keel's logs: what failed this week and why?"*

**Terminal**

```bash
keel logs tail -f                                  # follow live
keel logs search slack --level error --since 7d    # newest last; --json for scripts
keel logs search --run 42 --level debug            # everything about run 42
keel logs search '"rate limit"' -webhook --archived --since 2026-01-01
keel logs show 123                                 # one line in full, with traceback
keel logs stats --since 30d                        # summary and most frequent problems
keel logs export --since 30d --level warning --out report.csv   # or --format jsonl
```

Time options take `30m`, `24h`, `7d`, `2w`, `all`, or a date/time (`2026-12-01`,
`2026-12-01T09:00`, UTC unless an offset is given). Make shortcuts: `make logs`, `make logs-tail`,
`make logs-stats`, `make logs-export`, `make logs-backup`.

## Where lines are kept

1. **The database** (`logs` table, SQLite or Postgres, next to runs and memory): what everything
   above searches. Indexed on time, level, part, agent and run.
2. **Log files**, one per process, in `<home>/logs/`: `keel-mcp.log`, `keel-ui.log`,
   `keel-cli.log`, `keel-app.log`; one JSON line per log line, rotated at 5 MB (5 old files
   kept). If the database cannot be written (locked, down, disk full), the line still lands here,
   with the database error, and errors also go to stderr. Downloadable from the Logs page.
3. **Monthly archives**: `<home>/logs/archive/keel-logs-YYYY-MM.jsonl.gz`.
4. **Backups**: `<home>/logs/backups/keel-logs-YYYYMMDD-HHMMSS.zip`, or `KEEL_LOG_BACKUP_DIR`.

`<home>` is the repo checkout for developers, the per-user app folder in the Mac app and the
Claude Desktop extension, and `/var/lib/keel` on a cloud server. `KEEL_LOGS_DIR` moves it.

## Retention, archives and backups

| Setting | Default | |
|---|---|---|
| `KEEL_LOG_LEVEL` | `info` | lowest level recorded; `debug` adds read-only calls (useful while debugging) |
| `KEEL_LOG_RETENTION_DAYS` | `90` | lines older than this leave the database for the archives; `0` keeps them forever |
| `KEEL_LOG_ARCHIVE_DAYS` | `365` | monthly archives older than this are deleted; `0` keeps them forever |
| `KEEL_LOG_BACKUPS` | `10` | how many backup zips to keep |
| `KEEL_LOG_BACKUP_DIR` | `<home>/logs/backups` | put backups somewhere else: a synced folder, a mounted drive |

**Pruning** moves lines past the retention period into the monthly archive files (appending, so
it is safe to run any time), deletes them from the database only once they are written, and
deletes archives past the archive period. The dashboard and MCP servers do it by themselves about
once a day; `keel logs prune` or **Archive old lines now** does it immediately. A lock file stops
two processes pruning at once. Archives stay searchable (*include archives*, `--archived`,
`include_archived=true`).

**Backups** are one zip with `database-logs.jsonl` (every line still in the database),
`archive/` (every monthly archive), `files/` (the log files) and a `manifest.json`. Make one with
`keel logs backup [--to FOLDER]`, the **Back up logs now** button, or `make logs-backup`. On a
cloud server the daily `keel-backup` prunes and backs up the logs along with the database. Every
file is plain JSON lines (gzip for archives), readable with any tool, e.g.
`zcat logs/archive/keel-logs-2026-11.jsonl.gz | jq 'select(.level=="error")'`.

Size: a busy day of agent work is a few thousand lines, well under a megabyte. 90 days in
SQLite is typically tens of megabytes.

## Secrets

Secret values are never written on purpose: `set_secret` logs the name only, and tools log their
inputs, never their secrets. As a safety net every message, detail and traceback is redacted
before it is stored: values of keys named like `secret`, `token`, `password`, `api_key`,
`authorization`, `cookie` or `credential`; every value in `secrets.env`; and common token formats
(`Bearer ...`, `sk-ant-...`, GitHub and Slack tokens, AWS access keys, Slack webhook URLs,
passwords in URLs, the MCP secret URL). They appear as `[redacted]`.

## Logging from code

```python
log = settings.log                       # keel.logs.EventLog for this process
log.info("tool", "tool_run", "csv-query ran in 12 ms", tool="csv-query", duration_ms=12, data={...})
log.warning("pack", "pack_added", "Added acme-agents with 1 problem", data={"problems": [...]})
try:
    ...
except Exception as exc:
    log.exception("agent", "publish_failed", exc, agent="event-agent", run_id=run_id)
with log.timed("llm", "complete", agent=name, run_id=run_id):   # logs time taken, or the failure
    ...
```

In `service.py` use `self._log(component, event, message, level=..., ...)`, which also records
who asked. Pick an existing component; keep `event` short and snake_case so it groups well in
"most frequent problems". Writing a line never raises. Processes call `logs.install(settings,
"<process>")` at start-up, which also catches uncaught exceptions (main thread and threads) and
Python `logging` warnings and errors. Tests run with logs in a temp folder (`tests/conftest.py`).

## Not yet

- Alerts (e.g. errors to Slack or email). Until then: `keel logs search --level error --since 1h`
  from cron, or ask Claude for a daily check.
- Shipping lines to an external log service (OpenTelemetry, Datadog, Loki). The JSON-lines files
  in `<home>/logs/` can be tailed by any log shipper today.
