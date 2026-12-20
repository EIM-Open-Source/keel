"""The system log: one searchable, time-stamped record of everything that happens in Keel.

Every part of Keel writes here — each agent, the orchestrator, hand-offs, memory, tools, packs,
the MCP server, the dashboard, the CLI and Python itself (unexpected exceptions and warnings) —
so when something goes wrong you can find it in one place, see what led up to it, and pull
the lines out for a report.

Where lines go
  * the ``logs`` table in Keel's database (SQLite or Postgres): the search index that the
    dashboard's Logs page, ``keel logs ...`` and the ``search_logs`` MCP tool use;
  * a folder tree of daily JSON-lines files in ``<home>/logs/``, one folder per agent and per
    part of Keel, so the logs can be browsed and handed over without a database:

        agents/<agent>/YYYY-MM-DD.jsonl     orchestrator/   tools/<tool>/   handoffs/
        memory/   packs/   system/   errors/ (every warning and error, from anywhere)

    The files also catch lines the database could not take (locked, down, disk full).

Retention and backups
  * Lines older than their folder's retention (``KEEL_LOG_RETENTION_DAYS``, default 90, or a
    per-folder value from ``KEEL_LOG_FOLDER_RETENTION`` such as ``tools=30,errors=365``; 0 =
    forever) leave the database and the daily files and are appended to monthly archives in the
    same layout: ``archive/agents/<agent>/YYYY-MM.jsonl.gz``. Done about once a day by itself
    (``keel logs prune`` runs it now). Warnings and errors are kept at least as long as errors/.
  * Archives older than ``KEEL_LOG_ARCHIVE_DAYS`` (default 365; 0 = forever) are deleted.
  * ``keel logs backup`` (and the dashboard's Backup button, and the cloud server's daily
    backup) writes one zip of everything — the lines in the database and the whole folder tree
    — to ``<home>/logs/backups`` or ``KEEL_LOG_BACKUP_DIR``, keeping the newest
    ``KEEL_LOG_BACKUPS`` (default 10).

Secrets are never logged: values of anything named like a secret, token, password or key,
values from secrets.env, and common token formats are replaced with ``[redacted]``.

Writing a log line never raises: logging must not be the thing that breaks Keel.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import logging
import os
import re
import sys
import threading
import time
import traceback
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

LEVELS = {"debug": 10, "info": 20, "warning": 30, "error": 40, "critical": 50}
COMPONENTS = ["agent", "orchestrator", "handoff", "memory", "tool", "pack", "mcp", "web", "cli", "llm", "system"]
ORCHESTRATOR = "business-orchestrator"
DAY_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\.jsonl$")  # a day's lines in a folder
MONTH_RE = re.compile(r"^(?:keel-logs-)?(\d{4})-(\d{2})\.jsonl\.gz$")  # a month's archive (keel-logs-*: older flat layout)
BACKUP_RE = re.compile(r"^keel-logs-\d{8}-\d{6}\.zip$")
SEGMENT_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")
# The folders of the log tree, in the order the dashboard shows them.
FOLDERS = {
    "agents": "One folder per agent: its runs, stages, revisions and what was generated",
    "orchestrator": "The business orchestrator: routing, briefs, the board",
    "tools": "One folder per tool: every run with inputs, time taken and result or error",
    "handoffs": "Work agents proposed for each other, started and dismissed",
    "memory": "What agents remembered and forgot",
    "packs": "Packs added, updated, synced and removed",
    "system": "Servers starting, calls from AI apps, dashboard changes, CLI, crashes",
    "errors": "Every warning and error from anywhere, in one place (also in its own folder)",
}
REDACTED = "[redacted]"

_process = "cli"
_installed = False
_settings = None  # the settings of the process's main Settings (set by install)
_guard = threading.local()


# ---------------------------------------------------------------------------- redaction
SECRET_KEY_RE = re.compile(r"(secret|token(?!s\b)|passw|api[_-]?key|apikey|authorization|cookie|credential|private[_-]?key)", re.I)
SECRET_VALUE_RES = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"xox[abprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"https://hooks\.slack\.com/services/[^\s\"']+"),
    re.compile(r"(?i)(bearer|basic)\s+[A-Za-z0-9._~+/=\-]{8,}"),
    re.compile(r"(?<=://)([^:/@\s]+):([^@/\s]+)@"),  # user:password@ in URLs
    re.compile(r"(/mcp/)[A-Za-z0-9]{32,}"),  # the MCP secret URL on a cloud server
]
_secret_cache: tuple[float, list[str]] = (-1.0, [])


def _secret_values() -> list[str]:
    """Values from secrets.env (cached until the file changes), longest first."""
    global _secret_cache
    from .tools import _read_secrets_file, secrets_file

    try:
        mtime = secrets_file().stat().st_mtime
    except OSError:
        return []
    if mtime != _secret_cache[0]:
        values = sorted({v for v in _read_secrets_file().values() if len(v) >= 6}, key=len, reverse=True)
        _secret_cache = (mtime, values)
    return _secret_cache[1]


def redact_text(text: str) -> str:
    if not text:
        return text
    for value in _secret_values():
        text = text.replace(value, REDACTED)
    for pattern in SECRET_VALUE_RES:
        if pattern.groups == 2:  # user:password@
            text = pattern.sub(lambda m: f"{m.group(1)}:{REDACTED}@", text)
        elif pattern.groups == 1 and pattern.pattern.startswith("(/mcp/)"):
            text = pattern.sub(lambda m: m.group(1) + REDACTED, text)
        elif pattern.groups == 1:
            text = pattern.sub(lambda m: f"{m.group(1)} {REDACTED}", text)
        else:
            text = pattern.sub(REDACTED, text)
    return text


def redact(value, depth: int = 0):
    """A copy of ``value`` safe to log: secret-looking keys blanked, secret-looking text replaced."""
    if depth > 6:
        return "…"
    if isinstance(value, dict):
        return {str(k): (REDACTED if SECRET_KEY_RE.search(str(k)) and v not in (None, "", False) else redact(v, depth + 1))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, depth + 1) for v in list(value)[:200]]
    if isinstance(value, str):
        return redact_text(value[:4000] + ("…" if len(value) > 4000 else ""))
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return redact_text(str(value)[:2000])


def _component_for(agent: str | None, component: str) -> str:
    return "orchestrator" if component == "agent" and agent == ORCHESTRATOR else component


# ---------------------------------------------------------------------------- the log
class EventLog:
    """Write log lines for one Keel process. Get it with ``get_log(settings)``."""

    def __init__(self, settings):
        self.settings = settings
        self._made: set[Path] = set()

    @property
    def min_severity(self) -> int:
        return LEVELS.get(str(self.settings.log_level).lower(), 20)

    def write(self, level: str, component: str, event: str, message: str = "", *, agent: str | None = None,
              run_id: int | None = None, tool: str | None = None, caller: str | None = None, data=None,
              duration_ms: int | None = None, exc: BaseException | None = None) -> int | None:
        """Record one line. Returns its id in the database (None if it was only written to the file)."""
        if getattr(_guard, "busy", False):
            return None  # a log write that itself logs: drop it rather than loop
        _guard.busy = True
        try:
            level = level.lower() if level.lower() in LEVELS else "info"
            severity = LEVELS[level]
            if severity < self.min_severity:
                return None
            trace = None
            if exc is not None:
                trace = redact_text("".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-12000:])
            row = {
                "ts": datetime.now(timezone.utc),
                "level": level,
                "severity": severity,
                "component": _component_for(agent, component)[:30],
                "event": (event or "")[:100],
                "message": redact_text(str(message or ""))[:8000],
                "process": _process,
                "caller": (caller or _process)[:30],
                "agent": agent,
                "run_id": int(run_id) if run_id not in (None, "") else None,
                "tool": tool,
                "duration_ms": int(duration_ms) if duration_ms is not None else None,
                "data": json.dumps(redact(data), default=str, ensure_ascii=False)[:20000] if data not in (None, {}, []) else None,
                "trace": trace,
            }
            log_id = None
            try:
                log_id = self.settings.store().write_log(**row)
            except Exception as db_exc:  # the database is down or locked: the file still has it
                row["db_error"] = f"{type(db_exc).__name__}: {db_exc}"[:500]
            try:
                self._append({**row, "id": log_id, "ts": row["ts"].isoformat(timespec="milliseconds")})
            except Exception:
                pass
            if row.get("db_error") and severity >= 40:
                print(f"keel: {level}: {row['component']}/{row['event']}: {row['message']}", file=sys.stderr)
            return log_id
        except Exception:
            return None
        finally:
            _guard.busy = False

    def _append(self, row: dict) -> None:
        """Add the line to its folder's file for the day (and to errors/ for warnings and errors)."""
        line = (json.dumps(row, default=str, ensure_ascii=False) + "\n").encode("utf-8")
        folders = [folder_for(row)] + (["errors"] if row["severity"] >= 30 else [])
        for folder in folders:
            directory = self.settings.logs_dir / folder
            if directory not in self._made:
                directory.mkdir(parents=True, exist_ok=True)
                self._made.add(directory)
            # One write with O_APPEND: lines from several Keel processes don't interleave.
            fd = os.open(directory / f"{row['ts'][:10]}.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)

    def debug(self, component: str, event: str, message: str = "", **kw):
        return self.write("debug", component, event, message, **kw)

    def info(self, component: str, event: str, message: str = "", **kw):
        return self.write("info", component, event, message, **kw)

    def warning(self, component: str, event: str, message: str = "", **kw):
        return self.write("warning", component, event, message, **kw)

    def error(self, component: str, event: str, message: str = "", **kw):
        return self.write("error", component, event, message, **kw)

    def exception(self, component: str, event: str, exc: BaseException, message: str = "", **kw):
        return self.write("error", component, event, message or f"{type(exc).__name__}: {exc}", exc=exc, **kw)

    @contextmanager
    def timed(self, component: str, event: str, message: str = "", **kw):
        """Log how long a block took; failures are logged as errors with the traceback, then re-raised."""
        start = time.monotonic()
        try:
            yield
        except Exception as exc:
            self.exception(component, event + "_failed", exc, **kw, duration_ms=int((time.monotonic() - start) * 1000))
            raise
        self.info(component, event, message, **kw, duration_ms=int((time.monotonic() - start) * 1000))


def get_log(settings) -> EventLog:
    log = getattr(settings, "_log", None)
    if log is None:
        log = EventLog(settings)
        try:
            settings._log = log
        except Exception:
            pass
    return log


class _PythonLogHandler(logging.Handler):
    """Send Python warnings and errors (from Keel and the libraries it uses) to the system log."""

    def __init__(self):
        super().__init__(level=logging.WARNING)

    def emit(self, record: logging.LogRecord) -> None:
        if _settings is None:
            return
        exc = record.exc_info[1] if record.exc_info else None
        get_log(_settings).write(record.levelname.lower(), "system", record.name[:100], record.getMessage(),
                                     data={"where": f"{record.pathname}:{record.lineno}"}, exc=exc)


def install(settings, process: str) -> EventLog:
    """Call once when a Keel process starts: names the process and catches unexpected exceptions
    (main thread and threads) and Python warnings/errors from Keel and its libraries."""
    global _process, _installed, _settings
    _process, _settings = process, settings
    log = get_log(settings)
    if _installed:
        return log
    _installed = True
    logging.getLogger().addHandler(_PythonLogHandler())

    previous = sys.excepthook

    def excepthook(kind, value, tb):
        if not issubclass(kind, KeyboardInterrupt) and _settings is not None:
            get_log(_settings).write("critical", "system", "uncaught_exception", f"{kind.__name__}: {value}", exc=value)
        previous(kind, value, tb)

    sys.excepthook = excepthook
    previous_thread = threading.excepthook

    def thread_hook(args):
        if args.exc_type is not SystemExit and _settings is not None:
            get_log(_settings).write("error", "system", "thread_exception",
                                     f"{args.exc_type.__name__} in thread {getattr(args.thread, 'name', '?')}: {args.exc_value}",
                                     exc=args.exc_value)
        previous_thread(args)

    threading.excepthook = thread_hook
    return log


# ---------------------------------------------------------------------------- times and filters
REL_RE = re.compile(r"^(\d+)\s*(m|min|h|d|w)$")


def parse_when(value: str | None) -> datetime | None:
    """'15m', '24h', '7d', '2w' (that long ago), or an ISO date/time (UTC unless it says otherwise)."""
    if not value or str(value).strip().lower() in ("all", "everything"):
        return None
    value = str(value).strip()
    m = REL_RE.match(value.lower())
    if m:
        n, unit = int(m.group(1)), m.group(2)
        delta = {"m": timedelta(minutes=n), "min": timedelta(minutes=n), "h": timedelta(hours=n),
                 "d": timedelta(days=n), "w": timedelta(weeks=n)}[unit]
        return datetime.now(timezone.utc) - delta
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Not a time: {value!r}. Use e.g. 30m, 24h, 7d or 2026-12-01 or 2026-12-01T09:00") from exc
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def build_filters(*, q: str = "", level: str | None = None, component: str | None = None, agent: str | None = None,
                  tool: str | None = None, run_id=None, event: str | None = None, caller: str | None = None,
                  since: str | None = None, until: str | None = None, folder: str | None = None) -> dict:
    """Turn user-facing options (``level`` = at least this level; ``folder`` = what that log
    folder holds) into Store filters."""
    filters: dict = {"query": q or ""}
    if folder:
        filters.update(folder_filters(folder))
    if level:
        if level.lower() not in LEVELS:
            raise ValueError(f"Unknown level {level!r}. Use one of: {', '.join(LEVELS)}")
        filters["min_severity"] = max(LEVELS[level.lower()], filters.get("min_severity") or 0)
    for key, value in (("component", component), ("agent", agent), ("tool", tool), ("event", event), ("caller", caller)):
        if value:
            filters[key] = value
    if run_id not in (None, ""):
        filters["run_id"] = int(run_id)
    filters["since"], filters["until"] = parse_when(since), parse_when(until)
    return filters


def matches(row: dict, *, query: str = "", min_severity: int | None = None, levels=None, component=None, agent=None,
            tool=None, run_id=None, event=None, caller=None, since=None, until=None, components=None,
            no_agent: bool = False, no_tool: bool = False) -> bool:
    """The same filters as Store.search_logs, for archived lines."""
    from .store import parse_log_query

    if components and row.get("component") not in components:
        return False
    if (no_agent and row.get("agent")) or (no_tool and row.get("tool")):
        return False
    if min_severity and row.get("severity", 0) < min_severity:
        return False
    if levels and row.get("level") not in levels:
        return False
    for key, value in (("component", component), ("agent", agent), ("tool", tool), ("event", event), ("caller", caller)):
        if value and row.get(key) != value:
            return False
    if run_id and row.get("run_id") != int(run_id):
        return False
    if since or until:
        ts = datetime.fromisoformat(row["ts"])
        if (since and ts < since) or (until and ts >= until):
            return False
    hay = " ".join(str(row.get(k) or "") for k in ("message", "event", "data", "trace", "agent", "tool", "component")).lower()
    for word in parse_log_query(query):
        negate = word.startswith("-") and len(word) > 1
        found = (word[1:] if negate else word).lower() in hay
        if found == negate:
            return False
    return True


# ---------------------------------------------------------------------------- export
EXPORT_COLUMNS = ["id", "ts", "level", "component", "event", "message", "agent", "run_id", "tool", "caller",
                  "process", "duration_ms", "data", "trace"]


def export_text(rows: list[dict], fmt: str = "csv") -> str:
    if fmt == "jsonl":
        return "".join(json.dumps({k: r.get(k) for k in EXPORT_COLUMNS}, default=str, ensure_ascii=False) + "\n" for r in rows)
    if fmt != "csv":
        raise ValueError("Export as csv or jsonl")
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=EXPORT_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow({k: r.get(k) for k in EXPORT_COLUMNS})
    return out.getvalue()


def collect(settings, filters: dict, limit: int = 100_000, archived: bool = False) -> list[dict]:
    """Every matching line (oldest first) for reports, optionally including the archives."""
    rows: list[dict] = []
    if archived:
        rows.extend(search_archives(settings, filters, limit=limit, newest_first=False))
    live, _ = settings.store().search_logs(limit=limit, order="asc", **filters)
    rows.extend(live)
    return rows[-limit:]


# ---------------------------------------------------------------------------- the folder tree
def _safe(name: str | None) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "-", str(name or ""))[:100].lstrip(".-")
    return cleaned or "_other"


def folder_for(row: dict) -> str:
    """Which folder a line belongs in (warnings and errors are also copied to errors/)."""
    component, agent, tool = row.get("component"), row.get("agent"), row.get("tool")
    if component in ("agent", "llm"):
        return f"agents/{_safe(agent)}" if agent else "agents/_other"
    if component == "orchestrator":
        return "orchestrator"
    if component == "tool":
        return f"tools/{_safe(tool)}" if tool else "tools/_other"
    if component in ("handoff", "memory", "pack"):
        return {"handoff": "handoffs", "memory": "memory", "pack": "packs"}[component]
    return "system"


def folder_filters(folder: str) -> dict:
    """Search filters that select exactly the lines a folder holds."""
    parts = [p for p in str(folder).strip("/").split("/") if p]
    if not parts or parts[0] not in FOLDERS or len(parts) > 2 or (len(parts) == 2 and parts[0] not in ("agents", "tools")):
        raise ValueError(f"Unknown log folder {folder!r}. Use one of: {', '.join(FOLDERS)}, agents/<agent>, tools/<tool>")
    top, sub = parts[0], (parts[1] if len(parts) == 2 else None)
    if top == "agents":
        f: dict = {"components": ["agent", "llm"]}
        if sub == "_other":
            f["no_agent"] = True
        elif sub:
            f["agent"] = sub
        return f
    if top == "tools":
        f = {"component": "tool"}
        if sub == "_other":
            f["no_tool"] = True
        elif sub:
            f["tool"] = sub
        return f
    if top == "errors":
        return {"min_severity": 30}
    if top == "system":
        return {"components": ["mcp", "web", "cli", "system"]}
    return {"component": {"orchestrator": "orchestrator", "handoffs": "handoff", "memory": "memory", "packs": "pack"}[top]}


def _folder_retention_map(settings) -> dict[str, int]:
    out: dict[str, int] = {}
    for part in str(settings.log_folder_retention or "").split(","):
        if "=" in part:
            key, value = part.split("=", 1)
            try:
                out[key.strip().strip("/")] = int(value)
            except ValueError:
                continue
    return out


def retention_for(settings, folder: str) -> int:
    """Days a folder's lines stay in the database and daily files (0 = forever). The most
    specific setting wins: agents/blog-agent=180 over agents=60 over KEEL_LOG_RETENTION_DAYS."""
    rules = _folder_retention_map(settings)
    parts = folder.strip("/").split("/")
    for i in range(len(parts), 0, -1):
        key = "/".join(parts[:i])
        if key in rules:
            return rules[key]
    return int(settings.log_retention_days or 0)


def _row_retention(settings, row: dict) -> int:
    days = retention_for(settings, folder_for(row))
    if row.get("severity", 0) >= 30:  # warnings and errors are kept at least as long as errors/
        errors = retention_for(settings, "errors")
        days = 0 if 0 in (days, errors) else max(days, errors)
    return days


def _rel(path: Path, base: Path) -> str:
    return path.relative_to(base).as_posix()


def day_files(settings, folder: str = "") -> list[Path]:
    """Daily files under ``folder`` (all of them by default), oldest first."""
    base = settings.logs_dir
    root = base / folder if folder else base
    if not root.is_dir():
        return []
    out = []
    for path in root.rglob("*.jsonl"):
        rel = path.relative_to(base).parts
        if rel[0] in ("archive", "backups") or not DAY_RE.match(path.name):
            continue
        out.append(path)
    return sorted(out, key=lambda p: (p.name, str(p)))


def archive_dir(settings) -> Path:
    return settings.logs_dir / "archive"


def backup_dir(settings) -> Path:
    return settings.log_backup_dir or settings.logs_dir / "backups"


def archives(settings, folder: str = "") -> list[Path]:
    """Monthly archives under ``folder`` (all by default; flat files from the older layout count
    as everyone's), oldest first."""
    root = archive_dir(settings)
    if not root.is_dir():
        return []
    out = []
    for path in root.rglob("*.jsonl.gz"):
        if not MONTH_RE.match(path.name):
            continue
        rel_folder = _rel(path.parent, root) if path.parent != root else ""
        if folder and rel_folder and not (rel_folder == folder or rel_folder.startswith(folder.rstrip("/") + "/")):
            continue
        out.append(path)
    return sorted(out, key=lambda p: (MONTH_RE.match(p.name).groups(), str(p)))


def _month_bounds(path: Path) -> tuple[datetime, datetime]:
    y, m = map(int, MONTH_RE.match(path.name).groups())
    return datetime(y, m, 1, tzinfo=timezone.utc), datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc)


def _day_of(path: Path) -> datetime:
    y, m, d = map(int, DAY_RE.match(path.name).groups())
    return datetime(y, m, d, tzinfo=timezone.utc)


def _read_lines(path: Path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def search_archives(settings, filters: dict, limit: int = 200, newest_first: bool = True) -> list[dict]:
    """Archived lines matching the same filters as the database search."""
    since, until = filters.get("since"), filters.get("until")
    picked = []
    for path in archives(settings):
        start, end = _month_bounds(path)
        if (since and end <= since) or (until and start >= until):
            continue
        picked.append(path)
    picked.sort(key=lambda p: _month_bounds(p)[0], reverse=newest_first)
    out: list[dict] = []
    seen: set = set()
    for path in picked:
        found = []
        for r in _read_lines(path):
            key = r.get("id") or (r.get("ts"), r.get("event"), r.get("message"))
            if key in seen or not matches(r, **filters):
                continue
            seen.add(key)
            found.append(r | {"archived": True})
        found.sort(key=lambda r: r["ts"], reverse=newest_first)
        out.extend(found)
        if len(out) >= limit and newest_first:
            break
    return out[:limit] if newest_first else out[-limit:]


def folders_info(settings) -> list[dict]:
    """Every folder in the tree with what it holds, how long it is kept and how much is on disk."""
    base, arch = settings.logs_dir, archive_dir(settings)
    found: dict[str, dict] = {}

    def entry(folder: str) -> dict:
        if folder not in found:
            top = folder.split("/")[0]
            found[folder] = {"folder": folder, "about": FOLDERS.get(top, "") if "/" not in folder else "",
                             "retention_days": retention_for(settings, folder), "days": [], "bytes": 0,
                             "archives": [], "archive_bytes": 0}
        return found[folder]

    for top in FOLDERS:  # always show the top-level folders
        entry(top)
    for path in day_files(settings):
        e = entry(_rel(path.parent, base))
        size = path.stat().st_size
        e["days"].append({"name": path.name, "path": _rel(path, base), "bytes": size})
        e["bytes"] += size
    for path in archives(settings):
        folder = _rel(path.parent, arch) if path.parent != arch else "(older layout)"
        e = entry(folder)
        size = path.stat().st_size
        e["archives"].append({"name": path.name, "path": _rel(path, arch), "bytes": size})
        e["archive_bytes"] += size
    for parent in ("agents", "tools"):  # a parent row sums up its agents' or tools' folders
        kids = [e for f, e in found.items() if f.startswith(parent + "/")]
        found[parent]["children"] = len(kids)
        found[parent]["bytes"] = sum(k["bytes"] for k in kids)
        found[parent]["archive_bytes"] = sum(k["archive_bytes"] for k in kids)
    order = list(FOLDERS)
    out = []
    for folder, e in found.items():
        e["days"].sort(key=lambda d: d["name"], reverse=True)
        e["archives"].sort(key=lambda d: d["name"], reverse=True)
        e["newest"] = e["days"][0]["name"][:10] if e["days"] else ""
        e["oldest"] = e["days"][-1]["name"][:10] if e["days"] else ""
        e["searchable"] = folder != "(older layout)"
        out.append(e)
    top_rank = lambda f: (order.index(f.split("/")[0]) if f.split("/")[0] in order else 99, f)  # noqa: E731
    return sorted(out, key=lambda e: top_rank(e["folder"]))


def folder_zip(settings, folder: str, since: datetime | None = None, until: datetime | None = None,
               include_archives: bool = True) -> tuple[bytes, str]:
    """One folder's daily files (and archived months) for a period, zipped: to hand over or attach."""
    folder = folder.strip("/")
    folder_filters(folder)  # validates the name
    base, arch = settings.logs_dir, archive_dir(settings)
    buf = io.BytesIO()
    count = 0
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in day_files(settings, folder):
            day = _day_of(path)
            if (since and day + timedelta(days=1) <= since) or (until and day >= until):
                continue
            zf.write(path, _rel(path, base))
            count += 1
        if include_archives:
            for path in archives(settings, folder):
                if path.parent == arch:
                    continue  # older flat layout mixes every folder
                start, end = _month_bounds(path)
                if (since and end <= since) or (until and start >= until):
                    continue
                zf.write(path, "archive/" + _rel(path, arch))
                count += 1
        zf.writestr("README.txt", f"Keel logs: {folder}\n{count} files, one JSON log line per line "
                                  f"(archive/*.gz are gzip-compressed months).\n")
    return buf.getvalue(), f"keel-logs-{folder.replace('/', '-')}-{datetime.now():%Y%m%d}.zip"


# ---------------------------------------------------------------------------- retention
class _PruneLock:
    def __init__(self, path: Path):
        self.path, self.fd = path, None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if self.path.exists() and time.time() - self.path.stat().st_mtime > 3600:
                self.path.unlink()  # left behind by a crash
            self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except OSError:
            self.fd = None
        return self.fd is not None

    def __exit__(self, *exc):
        if self.fd is not None:
            os.close(self.fd)
            self.path.unlink(missing_ok=True)


def prune(settings, now: datetime | None = None, retention_days: int | None = None) -> dict:
    """Apply retention: move lines past their folder's retention from the database into that
    folder's monthly archive, delete daily files past retention (their lines are archived), and
    delete archives past ``KEEL_LOG_ARCHIVE_DAYS``. Safe to run any time; returns what it did.
    ``retention_days`` overrides the default (not per-folder settings) for this run."""
    if retention_days is not None:
        from dataclasses import replace

        settings = replace(settings, log_retention_days=retention_days, _store=settings.store(), _log=settings._log)
    now = now or datetime.now(timezone.utc)
    result = {"archived": 0, "files": [], "deleted_day_files": 0, "deleted_archives": [],
              "retention_days": settings.log_retention_days, "folder_retention": _folder_retention_map(settings),
              "archive_days": settings.log_archive_days, "skipped": ""}
    with _PruneLock(settings.logs_dir / ".prune.lock") as locked:
        if not locked:
            result["skipped"] = "another process is pruning right now"
            return result
        store, arch = settings.store(), archive_dir(settings)
        positive = [d for d in [settings.log_retention_days, *_folder_retention_map(settings).values()] if d and d > 0]
        if positive:
            cutoff = now - timedelta(days=min(positive))
            written: set[str] = set()
            for batch in store.iter_logs_before(cutoff):
                by_file: dict[Path, list[dict]] = {}
                for r in batch:
                    days = _row_retention(settings, r)
                    if days and datetime.fromisoformat(r["ts"]) < now - timedelta(days=days):
                        by_file.setdefault(arch / folder_for(r) / f"{r['ts'][:7]}.jsonl.gz", []).append(r)
                ids = []
                for path, rows in by_file.items():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with gzip.open(path, "at", encoding="utf-8") as fh:  # appends a gzip member
                        for r in rows:
                            fh.write(json.dumps(r, default=str, ensure_ascii=False) + "\n")
                    written.add(_rel(path, arch))
                    ids.extend(r["id"] for r in rows)
                result["archived"] += store.delete_logs(ids)  # only once safely archived
            result["files"] = sorted(written)
        # Daily files: their lines are in the archives now (they were in the database too).
        for path in day_files(settings):
            folder = _rel(path.parent, settings.logs_dir)
            days = retention_for(settings, folder)
            if days and days > 0 and _day_of(path) + timedelta(days=1) <= now - timedelta(days=days):
                path.unlink(missing_ok=True)
                result["deleted_day_files"] += 1
        keep = settings.log_archive_days
        if keep and keep > 0:
            for path in archives(settings):
                if _month_bounds(path)[1] < now - timedelta(days=keep):
                    path.unlink(missing_ok=True)
                    result["deleted_archives"].append(_rel(path, arch))
        _remove_empty_dirs(settings.logs_dir)
        (settings.logs_dir / ".last-prune").write_text(now.isoformat(timespec="seconds"), encoding="utf-8")
    if result["archived"] or result["deleted_archives"] or result["deleted_day_files"]:
        get_log(settings).info("system", "logs_pruned",
                               f"Archived {result['archived']} log lines past retention"
                               + (f"; removed {result['deleted_day_files']} daily files" if result["deleted_day_files"] else "")
                               + (f"; deleted {len(result['deleted_archives'])} old archives" if result["deleted_archives"] else ""),
                               data=result)
    return result


def _remove_empty_dirs(base: Path) -> None:
    for path in sorted((p for p in base.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        if path.parent == base and path.name in ("archive", "backups"):
            continue
        try:
            path.rmdir()  # only succeeds when empty
        except OSError:
            pass


def last_prune(settings) -> str:
    try:
        return (settings.logs_dir / ".last-prune").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def maybe_prune(settings, every_hours: float = 20) -> dict | None:
    """Prune if it has not been done for a while (called at start-up and by the maintenance thread)."""
    try:
        marker = settings.logs_dir / ".last-prune"
        if marker.exists() and time.time() - marker.stat().st_mtime < every_hours * 3600:
            return None
        return prune(settings)
    except Exception as exc:
        get_log(settings).exception("system", "logs_prune_failed", exc)
        return None


def start_maintenance(settings, interval_seconds: int = 3600) -> threading.Thread:
    """A background thread for long-running servers: keeps retention applied without a cron job."""
    def loop():
        while True:
            maybe_prune(settings)
            time.sleep(interval_seconds)

    thread = threading.Thread(target=loop, name="keel-log-maintenance", daemon=True)
    thread.start()
    return thread


# ---------------------------------------------------------------------------- backups
def _tree_files(settings) -> list[Path]:
    """Everything in the logs folder worth backing up: daily files, archives, older log files."""
    base, backups = settings.logs_dir, backup_dir(settings)
    if not base.is_dir():
        return []
    out = []
    for path in base.rglob("*"):
        if not path.is_file() or path.name.startswith("."):
            continue
        if backups in path.parents or path.relative_to(base).parts[0] == "backups":
            continue
        out.append(path)
    return sorted(out)


def backup(settings, dest: Path | None = None) -> dict:
    """One zip of every log line: the database's lines and the whole folder tree (with archives)."""
    folder = Path(dest) if dest else backup_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = folder / f"keel-logs-{stamp}.zip"
    store = settings.store()
    count = 0
    files = _tree_files(settings)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        with zf.open("database-logs.jsonl", "w") as fh:
            offset = 0
            while True:
                rows, _ = store.search_logs(limit=5000, offset=offset, order="asc")
                if not rows:
                    break
                fh.write("".join(json.dumps(r, default=str, ensure_ascii=False) + "\n" for r in rows).encode("utf-8"))
                count += len(rows)
                offset += len(rows)
        for f in files:
            zf.write(f, "logs/" + _rel(f, settings.logs_dir))
        zf.writestr("manifest.json", json.dumps({
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "database_lines": count, "files": len(files), "database": store.backend,
            "folders": sorted({_rel(f.parent, settings.logs_dir) for f in files}),
            "how_to_read": "database-logs.jsonl and logs/**/*.jsonl hold one JSON log line per line; "
                           "logs/archive/**/*.jsonl.gz are gzip-compressed months.",
        }, indent=2))
    removed = []
    keep = max(1, int(settings.log_backups_keep or 10))
    for old in sorted(p for p in folder.glob("keel-logs-*.zip") if BACKUP_RE.match(p.name))[:-keep]:
        old.unlink(missing_ok=True)
        removed.append(old.name)
    info = {"path": str(path), "name": path.name, "bytes": path.stat().st_size, "database_lines": count,
            "files": len(files), "removed_old_backups": removed}
    get_log(settings).info("system", "logs_backed_up", f"Log backup {path.name} ({count} database lines, {len(files)} files)",
                           data=info)
    return info


def _file_info(p: Path) -> dict:
    st = p.stat()
    return {"name": p.name, "bytes": st.st_size,
            "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds")}


def maintenance_info(settings) -> dict:
    """What is kept where, for the dashboard's retention panel and ``keel logs stats``."""
    backups = backup_dir(settings)
    return {
        "level": settings.log_level,
        "retention_days": settings.log_retention_days,
        "folder_retention": _folder_retention_map(settings),
        "archive_days": settings.log_archive_days,
        "backups_keep": settings.log_backups_keep,
        "logs_dir": str(settings.logs_dir),
        "backup_dir": str(backups),
        "last_prune": last_prune(settings),
        "archives": [{**_file_info(p), "name": _rel(p, archive_dir(settings))} for p in reversed(archives(settings))],
        "backups": [_file_info(p) for p in sorted(backups.glob("keel-logs-*.zip"), reverse=True)
                    if BACKUP_RE.match(p.name)] if backups.is_dir() else [],
    }


def download_path(settings, kind: str, rel: str) -> Path:
    """The file behind a download link: a daily file, an archive or a backup (names checked,
    no way out of the logs folder)."""
    parts = [p for p in str(rel).split("/") if p]
    if not parts or any(not SEGMENT_RE.match(p) for p in parts):
        raise ValueError("Unknown log file")
    if kind == "backup" and len(parts) == 1 and BACKUP_RE.match(parts[0]):
        base = backup_dir(settings)
    elif kind == "archive" and MONTH_RE.match(parts[-1]):
        base = archive_dir(settings)
    elif kind == "file" and DAY_RE.match(parts[-1]) and parts[0] not in ("archive", "backups"):
        base = settings.logs_dir
    else:
        raise ValueError("Unknown log file")
    path = (base / Path(*parts)).resolve()
    if base.resolve() not in path.parents or not path.is_file():
        raise ValueError(f"No such file: {rel}")
    return path
