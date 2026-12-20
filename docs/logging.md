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
| `system` | `server_started`, `extension_loaded`, `extension_failed`, remote connector sign-ins (`connector_*`, `share_started`), `uncaught_exception`, `thread_exception`, Python warnings and errors from libraries, `logs_pruned`, `logs_backed_up`, `profile_saved` |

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

Every line is written in two places: a **database table** that everything searches, and a
**folder tree** of plain daily files, one folder per agent and per part of Keel, that you can
browse, zip and hand over without any database.

### The database: the search index

The `logs` table sits in the same database as runs and memory (SQLite or Postgres). Each line is
tagged with its `component`, `agent`, `run_id` and `tool`, and those tags are indexed, so search
by agent, run, tool or folder is fast. The Logs page, `keel logs` and `search_logs` all read it.

### The folder tree

```
<home>/logs/
├── agents/
│   ├── blog-agent/
│   │   ├── 2026-12-19.jsonl     ← one file per day (UTC), one JSON line per log line
│   │   └── 2026-12-20.jsonl
│   ├── event-agent/
│   └── _other/                  ← agent lines without an agent name (rare)
├── orchestrator/                ← the business orchestrator
├── tools/
│   ├── csv-query/
│   ├── fetch-page/
│   ├── slack-notify/
│   └── _other/                  ← tool lines not about one tool (secret_set, ...)
├── handoffs/                    ← work agents proposed for each other
├── memory/                      ← what agents remembered and forgot
├── packs/                       ← packs added, updated, synced, removed
├── system/                      ← servers, calls from AI apps, dashboard changes, CLI, crashes
├── errors/                      ← every warning and error from anywhere (a copy)
├── archive/                     ← same layout, one compressed file per month
│   ├── agents/blog-agent/2026-09.jsonl.gz
│   └── tools/csv-query/2026-11.jsonl.gz
├── backups/
│   └── keel-logs-20261220-175151.zip
├── .last-prune                  ← when retention was last applied
└── .prune.lock                  ← only while retention is being applied
```

Which folder a line goes to:

| Line | Folder |
|---|---|
| component `agent` or `llm` | `agents/<agent>/` |
| the `business-orchestrator` agent | `orchestrator/` |
| component `tool` | `tools/<tool>/` (`tools/_other/` without a tool name) |
| `handoff`, `memory`, `pack` | `handoffs/`, `memory/`, `packs/` |
| `mcp`, `web`, `cli`, `system` | `system/` |
| level warning, error or critical | its own folder **and** `errors/` |

So the blog agent's whole history is `agents/blog-agent/`, everything that went wrong yesterday is
`errors/2026-12-19.jsonl`, and every call Claude made is in `system/`. A folder appears the first
time something is logged for it, so new agents and tools (including ones from packs) get their
folder automatically.

The files are written with one append per line, so several Keel programs (dashboard, MCP
server, CLI) can write the same day's file safely. They also catch lines the database could not
take (locked, down, disk full): those carry a `db_error` field and exist only in the files.
Each line is the same JSON as in the database (`id`, `ts`, `level`, `component`, `event`,
`message`, `agent`, `run_id`, `tool`, `caller`, `process`, `duration_ms`, `data`, `trace`).

**Browsing it**: the Logs page's **Log folders** panel lists every folder with what it holds,
how many daily files and archived months it has, its size and how long it is kept. Click a folder
to download a single day or month; **zip** downloads the folder for the chosen period;
**search** shows its lines (the *All folders* filter does the same). From a terminal:
`keel logs folders`, `keel logs zip agents/blog-agent --since 30d`, `keel logs search --folder
tools/csv-query`. Claude: `search_logs(folder="agents/blog-agent")`.

`<home>` is the repo checkout for developers, the per-user app folder in the Mac app and the
Claude Desktop extension, and `/var/lib/keel` on a cloud server. `KEEL_LOGS_DIR` moves the whole
`logs/` folder. (Before the folder tree, files were `keel-<process>.log` and archives
`archive/keel-logs-YYYY-MM.jsonl.gz`; any left over are still searched and backed up.)

## Retention, archives and backups

| Setting | Default | |
|---|---|---|
| `KEEL_LOG_LEVEL` | `info` | lowest level recorded; `debug` adds read-only calls (useful while debugging) |
| `KEEL_LOG_RETENTION_DAYS` | `90` | days a line stays in the database and its folder's daily files; `0` = forever |
| `KEEL_LOG_FOLDER_RETENTION` | — | per-folder days, e.g. `tools=30,errors=365,agents/blog-agent=180` |
| `KEEL_LOG_ARCHIVE_DAYS` | `365` | monthly archives older than this are deleted; `0` keeps them forever |
| `KEEL_LOG_BACKUPS` | `10` | how many backup zips to keep |
| `KEEL_LOG_BACKUP_DIR` | `<home>/logs/backups` | put backups somewhere else: a synced folder, a mounted drive |

**Per-folder retention**: the most specific setting wins (`agents/blog-agent=180` over
`agents=60` over `KEEL_LOG_RETENTION_DAYS`). Warnings and errors are kept at least as long as
`errors/`, wherever they live: with `tools=30,errors=365` an ordinary tool run leaves after 30
days but a tool failure stays a year. The Kept column of the folders panel and `keel logs
folders` show the result.

**Applying retention** (about once a day by itself in the dashboard and MCP servers; now with
`keel logs prune` or **Archive old lines now**):

1. lines past their retention are appended to their folder's monthly archive,
   `archive/<folder>/YYYY-MM.jsonl.gz`, and only then deleted from the database;
2. daily files past their folder's retention are deleted (their lines are in the archives);
3. archives older than `KEEL_LOG_ARCHIVE_DAYS` are deleted, and empty folders removed.

A lock file stops two programs doing this at once, and running it again is harmless. Archives
stay searchable (*include archives*, `--archived`, `include_archived=true`) with the same filters,
folder included. Archives hold each line once, in its own folder; `errors/` has no archive (its
lines are in their own folders' archives, and *level: warnings and errors* finds them).

**Backups** are one zip with `database-logs.jsonl` (every line still in the database), the whole
folder tree under `logs/` (daily files and archives) and a `manifest.json`. Make one with
`keel logs backup [--to FOLDER]`, the **Back up logs now** button, or `make logs-backup`. On a
cloud server the daily `keel-backup` applies retention and backs up the logs along with the
database. Every file is plain JSON lines (gzip for archives), readable with any tool, e.g.
`zcat logs/archive/agents/blog-agent/2026-11.jsonl.gz | jq 'select(.level=="error")'`.

Size: a busy day of agent work is a few thousand lines, well under a megabyte. 90 days in SQLite
plus the daily files is typically tens of megabytes.

## Secrets

Secret values are never written on purpose: `set_secret` logs the name only, and tools log their
inputs, never their secrets. As a safety net every message, detail and traceback is redacted
before it is stored: values of keys named like `secret`, `token`, `password`, `api_key`,
`authorization`, `cookie` or `credential`; every value in `secrets.env`; and common token formats
(`Bearer ...`, `sk-ant-...`, GitHub and Slack tokens, AWS access keys, Slack webhook URLs,
passwords in URLs, the MCP secret URL). They appear as `[redacted]`.

## Asking Claude: the Keel Logs skill

`skills/keel-logs/` is a Claude skill that knows how to work with the log: which folder and
event to look in, how to go from "something broke" to the failing line, its traceback and what
led up to it, how to answer (what happened, when, why, what to do, with log ids), how to build
reports and exports, and how retention, archives and backups work. Claude uses it automatically
for questions like *"Did anything fail today?"*, *"Why did run 42 stop?"*, *"What did the blog
agent do this week?"* or *"Keep tool logs for 30 days"*. It works through the MCP actions
(`search_logs`, `get_log_stats`) in Claude Desktop and other AI apps, and through `keel logs` and
the files in Claude Code. Its field and event reference is
`skills/keel-logs/reference/log-reference.md`. It reads freely but asks before pruning, backing
up somewhere new or changing retention, and never handles secret values.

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
