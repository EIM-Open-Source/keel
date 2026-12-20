"""The system log: one searchable, time-stamped record of everything that happens in Keel.

Every part of Keel writes here — each agent, the orchestrator, hand-offs, memory, tools, packs,
the MCP server, the dashboard, the CLI and Python itself (unexpected exceptions and warnings) —
so when something goes wrong you can find it in one place, see what led up to it, and pull
the lines out for a report.

Where lines go
  * the ``logs`` table in Keel's database (SQLite or Postgres): what the dashboard's Logs page,
    ``keel logs ...`` and the ``search_logs`` MCP tool search;
  * a plain JSON-lines file per process in ``<home>/logs/`` (``keel-mcp.log``, ``keel-ui.log``,
    ``keel-cli.log``; rotated at 5 MB, 5 kept) — still there if the database is not.

Retention and backups
  * Lines older than ``KEEL_LOG_RETENTION_DAYS`` (default 90; 0 = keep forever) are moved out of
    the database into monthly archives ``<home>/logs/archive/keel-logs-YYYY-MM.jsonl.gz``.
    This happens by itself about once a day (``keel logs prune`` runs it now).
  * Archives older than ``KEEL_LOG_ARCHIVE_DAYS`` (default 365; 0 = keep forever) are deleted.
  * ``keel logs backup`` (and the dashboard's Backup button, and the cloud server's daily
    backup) writes one zip of everything — the lines in the database, the archives and the
    files — to ``<home>/logs/backups`` or ``KEEL_LOG_BACKUP_DIR``, keeping the newest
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
import logging.handlers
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
ARCHIVE_RE = re.compile(r"^keel-logs-(\d{4})-(\d{2})\.jsonl\.gz$")
BACKUP_RE = re.compile(r"^keel-logs-\d{8}-\d{6}\.zip$")
FILE_RE = re.compile(r"^keel-[a-z]+\.log(\.\d+)?$")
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
        self._file: logging.Logger | None = None
        self._lock = threading.Lock()

    @property
    def min_severity(self) -> int:
        return LEVELS.get(str(self.settings.log_level).lower(), 20)

    def _file_logger(self) -> logging.Logger | None:
        if self._file is None:
            with self._lock:
                if self._file is None:
                    logger = logging.getLogger(f"keel.file.{id(self)}")
                    logger.propagate = False
                    logger.setLevel(logging.DEBUG)
                    try:
                        folder = self.settings.logs_dir
                        folder.mkdir(parents=True, exist_ok=True)
                        handler = logging.handlers.RotatingFileHandler(
                            folder / f"keel-{_process}.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
                        handler.setFormatter(logging.Formatter("%(message)s"))
                        logger.addHandler(handler)
                    except OSError:
                        logger.addHandler(logging.NullHandler())
                    self._file = logger
        return self._file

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
                logger = self._file_logger()
                if logger:
                    logger.info(json.dumps({**row, "id": log_id, "ts": row["ts"].isoformat(timespec="milliseconds")},
                                           default=str, ensure_ascii=False))
            except Exception:
                pass
            if row.get("db_error") and severity >= 40:
                print(f"keel: {level}: {row['component']}/{row['event']}: {row['message']}", file=sys.stderr)
            return log_id
        except Exception:
            return None
        finally:
            _guard.busy = False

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
        if record.name.startswith("keel.file") or _settings is None:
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
                  since: str | None = None, until: str | None = None) -> dict:
    """Turn user-facing options (``level`` = at least this level) into Store filters."""
    filters: dict = {"query": q or ""}
    if level:
        if level.lower() not in LEVELS:
            raise ValueError(f"Unknown level {level!r}. Use one of: {', '.join(LEVELS)}")
        filters["min_severity"] = LEVELS[level.lower()]
    for key, value in (("component", component), ("agent", agent), ("tool", tool), ("event", event), ("caller", caller)):
        if value:
            filters[key] = value
    if run_id not in (None, ""):
        filters["run_id"] = int(run_id)
    filters["since"], filters["until"] = parse_when(since), parse_when(until)
    return filters


def matches(row: dict, *, query: str = "", min_severity: int | None = None, levels=None, component=None, agent=None,
            tool=None, run_id=None, event=None, caller=None, since=None, until=None) -> bool:
    """The same filters as Store.search_logs, for archived lines."""
    from .store import parse_log_query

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


# ---------------------------------------------------------------------------- archives and retention
def archive_dir(settings) -> Path:
    return settings.logs_dir / "archive"


def backup_dir(settings) -> Path:
    return settings.log_backup_dir or settings.logs_dir / "backups"


def archives(settings) -> list[Path]:
    folder = archive_dir(settings)
    return sorted(p for p in folder.glob("keel-logs-*.jsonl.gz") if ARCHIVE_RE.match(p.name)) if folder.is_dir() else []


def _read_archive(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def search_archives(settings, filters: dict, limit: int = 200, newest_first: bool = True) -> list[dict]:
    files = archives(settings)
    since, until = filters.get("since"), filters.get("until")
    picked = []
    for path in files:
        y, m = map(int, ARCHIVE_RE.match(path.name).groups())
        start = datetime(y, m, 1, tzinfo=timezone.utc)
        end = datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc)
        if (since and end <= since) or (until and start >= until):
            continue
        picked.append(path)
    out: list[dict] = []
    for path in (reversed(picked) if newest_first else picked):
        found = [r | {"archived": True} for r in _read_archive(path) if matches(r, **filters)]
        out.extend(reversed(found) if newest_first else found)
        if len(out) >= limit and newest_first:
            break
    return out[:limit] if newest_first else out[-limit:]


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
    """Move lines older than the retention period into monthly archives, then delete archives
    older than the archive period. Safe to run any time; returns what it did."""
    now = now or datetime.now(timezone.utc)
    days = settings.log_retention_days if retention_days is None else retention_days
    result = {"archived": 0, "files": [], "deleted_archives": [], "retention_days": days,
              "archive_days": settings.log_archive_days, "skipped": ""}
    with _PruneLock(settings.logs_dir / ".prune.lock") as locked:
        if not locked:
            result["skipped"] = "another process is pruning right now"
            return result
        store = settings.store()
        if days and days > 0:
            cutoff = now - timedelta(days=days)
            folder = archive_dir(settings)
            folder.mkdir(parents=True, exist_ok=True)
            files: set[str] = set()
            for batch in store.iter_logs_before(cutoff):
                by_month: dict[str, list[dict]] = {}
                for r in batch:
                    by_month.setdefault(r["ts"][:7], []).append(r)
                for month, rows in by_month.items():
                    name = f"keel-logs-{month}.jsonl.gz"
                    # "ab" adds a gzip member; readers see one continuous file.
                    with gzip.open(folder / name, "at", encoding="utf-8") as fh:
                        for r in rows:
                            fh.write(json.dumps(r, default=str, ensure_ascii=False) + "\n")
                    files.add(name)
                # Only delete what is safely in the archive.
                result["archived"] += store.delete_logs_through(cutoff, batch[-1]["id"])
            result["files"] = sorted(files)
        keep = settings.log_archive_days
        if keep and keep > 0:
            limit = now - timedelta(days=keep)
            for path in archives(settings):
                y, m = map(int, ARCHIVE_RE.match(path.name).groups())
                month_end = datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc)
                if month_end < limit:
                    path.unlink(missing_ok=True)
                    result["deleted_archives"].append(path.name)
        (settings.logs_dir / ".last-prune").write_text(now.isoformat(timespec="seconds"), encoding="utf-8")
    if result["archived"] or result["deleted_archives"]:
        get_log(settings).info("system", "logs_pruned",
                               f"Archived {result['archived']} log lines older than {days} days"
                               + (f"; deleted {len(result['deleted_archives'])} old archives" if result["deleted_archives"] else ""),
                               data=result)
    return result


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
def backup(settings, dest: Path | None = None) -> dict:
    """One zip of every log line: the database's lines, the monthly archives and the log files."""
    folder = Path(dest) if dest else backup_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = folder / f"keel-logs-{stamp}.zip"
    store = settings.store()
    count = 0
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
        for a in archives(settings):
            zf.write(a, f"archive/{a.name}")
        for f in log_files(settings):
            zf.write(f, f"files/{f.name}")
        zf.writestr("manifest.json", json.dumps({
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "database_lines": count, "archives": [a.name for a in archives(settings)],
            "files": [f.name for f in log_files(settings)], "database": store.backend,
            "how_to_read": "database-logs.jsonl and archive/*.jsonl.gz hold one JSON log line per line.",
        }, indent=2))
    removed = []
    keep = max(1, int(settings.log_backups_keep or 10))
    for old in sorted(p for p in folder.glob("keel-logs-*.zip") if BACKUP_RE.match(p.name))[:-keep]:
        old.unlink(missing_ok=True)
        removed.append(old.name)
    info = {"path": str(path), "name": path.name, "bytes": path.stat().st_size, "database_lines": count,
            "removed_old_backups": removed}
    get_log(settings).info("system", "logs_backed_up", f"Log backup {path.name} ({count} database lines)", data=info)
    return info


def log_files(settings) -> list[Path]:
    folder = settings.logs_dir
    return sorted(p for p in folder.glob("keel-*.log*") if FILE_RE.match(p.name)) if folder.is_dir() else []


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
        "archive_days": settings.log_archive_days,
        "backups_keep": settings.log_backups_keep,
        "logs_dir": str(settings.logs_dir),
        "backup_dir": str(backups),
        "last_prune": last_prune(settings),
        "archives": [_file_info(p) for p in reversed(archives(settings))],
        "backups": [_file_info(p) for p in sorted(backups.glob("keel-logs-*.zip"), reverse=True)
                    if BACKUP_RE.match(p.name)] if backups.is_dir() else [],
        "files": [_file_info(p) for p in log_files(settings)],
    }


def download_path(settings, kind: str, name: str) -> Path:
    """The file behind a download link, checked against the name patterns (no path tricks)."""
    if kind == "archive" and ARCHIVE_RE.match(name):
        path = archive_dir(settings) / name
    elif kind == "backup" and BACKUP_RE.match(name):
        path = backup_dir(settings) / name
    elif kind == "file" and FILE_RE.match(name):
        path = settings.logs_dir / name
    else:
        raise ValueError("Unknown log file")
    if not path.is_file():
        raise ValueError(f"No such file: {name}")
    return path
