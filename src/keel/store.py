"""State storage: runs, stage status, every version of every document, and an activity log.

One code path for both databases (SQLAlchemy Core):

* SQLite (default) — a single file, nothing to install. Right for one person on one machine.
* Postgres — set KEEL_DATABASE_URL=postgresql+psycopg://... (see docker-compose.yml).
  Right when several people or services share the same state.

Tables are created automatically on first use.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.engine import Engine

metadata = MetaData()

runs = Table(
    "runs",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("agent", String(100), nullable=False, index=True),
    Column("title", String(300), nullable=False),
    Column("status", String(20), nullable=False, default="active"),  # active | completed | stopped
    Column("source", String(20), nullable=False, default="cli"),  # cli | mcp | ui | chat
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

run_stages = Table(
    "run_stages",
    metadata,
    Column("run_id", Integer, ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True),
    Column("stage", String(100), primary_key=True),
    Column("status", String(20), nullable=False, default="draft"),  # draft | revising | approved
    Column("feedback", Text),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

documents = Table(
    "documents",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", Integer, ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("name", String(200), nullable=False),  # e.g. 00-brief.md, 01-clarity.md, event-listing.json
    Column("version", Integer, nullable=False),
    Column("content", Text, nullable=False),
    Column("source", String(20), nullable=False, default="cli"),
    Column("created_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("run_id", "name", "version", name="uq_document_version"),
)

events = Table(
    "events",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", Integer, ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("kind", String(50), nullable=False),
    Column("detail", Text, nullable=False, default=""),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


handoffs = Table(
    "handoffs",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    # Where it came from (a run, or the owner/orchestrator directly) ...
    Column("from_run_id", Integer, ForeignKey("runs.id", ondelete="SET NULL"), nullable=True, index=True),
    # ... which agent should do it, and the run that is doing it once started.
    Column("agent", String(100), nullable=False),
    Column("title", String(300), nullable=False),
    Column("brief", Text, nullable=False),
    Column("why", Text, nullable=False, default=""),
    Column("status", String(20), nullable=False, default="proposed"),  # proposed | started | dismissed
    Column("run_id", Integer, ForeignKey("runs.id", ondelete="SET NULL"), nullable=True),
    Column("note", Text, nullable=False, default=""),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


memories = Table(
    "memories",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    # Whose memory: an agent's name, or "business" for memory every agent reads.
    Column("scope", String(100), nullable=False, index=True),
    # What kind of thing, as declared in the agent's SKILL.md (agent.memory), e.g. published-posts.
    Column("collection", String(100), nullable=False),
    # Optional identity: saving again with the same key replaces the entry (e.g. a post's slug).
    Column("key", String(300), nullable=True),
    Column("content", Text, nullable=False),  # always human-readable: this is what agents see
    Column("data", Text, nullable=True),  # optional JSON for structured details
    Column("tags", String(500), nullable=False, default=""),
    Column("source_run_id", Integer, ForeignKey("runs.id", ondelete="SET NULL"), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("scope", "collection", "key", name="uq_memory_key"),
)


# Every tool call (from an AI tool, the dashboard or the CLI): what ran, how it went, how long it took.
tool_runs = Table(
    "tool_runs",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("tool", String(100), nullable=False, index=True),
    Column("source", String(100), nullable=False, default="local"),  # where the tool came from
    Column("caller", String(50), nullable=False, default="mcp"),  # mcp, ui, cli
    Column("run_id", Integer, ForeignKey("runs.id", ondelete="SET NULL"), nullable=True),
    Column("ok", Integer, nullable=False),
    Column("inputs", Text, nullable=False, default="{}"),  # JSON, cut to a few KB
    Column("summary", Text, nullable=False, default=""),  # start of the output or the error
    Column("duration_ms", Integer, nullable=False, default=0),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:  # SQLite returns naive datetimes; we always store UTC
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat(timespec="seconds")


@dataclass
class Run:
    id: int
    agent: str
    title: str
    status: str
    source: str
    created_at: str
    updated_at: str


class Store:
    def __init__(self, url: str):
        self.url = url
        self.engine: Engine = create_engine(url, future=True)
        if url.startswith("sqlite"):
            # Several processes (UI, MCP server, CLI) may use the file at once.
            @event.listens_for(self.engine, "connect")
            def _sqlite_pragmas(conn, _record):
                cur = conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA busy_timeout=5000")
                cur.execute("PRAGMA foreign_keys=ON")
                cur.close()

        metadata.create_all(self.engine)

    @property
    def backend(self) -> str:
        return self.engine.dialect.name

    # ------------------------------------------------------------------ runs
    def create_run(self, agent: str, title: str, source: str = "cli") -> Run:
        now = _now()
        with self.engine.begin() as conn:
            run_id = conn.execute(
                insert(runs).values(agent=agent, title=title, status="active", source=source, created_at=now, updated_at=now)
            ).inserted_primary_key[0]
            conn.execute(insert(events).values(run_id=run_id, kind="run_started", detail=title, created_at=now))
        return self.get_run(run_id)

    def get_run(self, run_id: int) -> Run:
        with self.engine.connect() as conn:
            row = conn.execute(select(runs).where(runs.c.id == run_id)).mappings().first()
        if row is None:
            raise KeyError(f"No run #{run_id}")
        return Run(**{**row, "created_at": _iso(row["created_at"]), "updated_at": _iso(row["updated_at"])})

    def list_runs(self, agent: str | None = None, status: str | None = None, limit: int = 100) -> list[Run]:
        q = select(runs).order_by(runs.c.id.desc()).limit(limit)
        if agent:
            q = q.where(runs.c.agent == agent)
        if status:
            q = q.where(runs.c.status == status)
        with self.engine.connect() as conn:
            rows = conn.execute(q).mappings().all()
        return [Run(**{**r, "created_at": _iso(r["created_at"]), "updated_at": _iso(r["updated_at"])}) for r in rows]

    def set_run_status(self, run_id: int, status: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(update(runs).where(runs.c.id == run_id).values(status=status, updated_at=_now()))
            conn.execute(insert(events).values(run_id=run_id, kind=f"run_{status}", detail="", created_at=_now()))

    def _touch(self, conn, run_id: int) -> None:
        conn.execute(update(runs).where(runs.c.id == run_id).values(updated_at=_now()))

    # ------------------------------------------------------------------ documents
    def save_document(self, run_id: int, name: str, content: str, source: str = "cli") -> int:
        """Store a new version of a document; returns the version number."""
        with self.engine.begin() as conn:
            latest = conn.execute(
                select(func.max(documents.c.version)).where(documents.c.run_id == run_id, documents.c.name == name)
            ).scalar()
            version = (latest or 0) + 1
            conn.execute(
                insert(documents).values(run_id=run_id, name=name, version=version, content=content, source=source, created_at=_now())
            )
            self._touch(conn, run_id)
        return version

    def load_document(self, run_id: int, name: str, version: int | None = None) -> str | None:
        q = select(documents.c.content).where(documents.c.run_id == run_id, documents.c.name == name)
        q = q.where(documents.c.version == version) if version else q.order_by(documents.c.version.desc()).limit(1)
        with self.engine.connect() as conn:
            return conn.execute(q).scalar()

    def list_documents(self, run_id: int) -> list[dict]:
        """Latest version info for each document in a run."""
        q = (
            select(documents.c.name, func.max(documents.c.version).label("versions"), func.max(documents.c.created_at).label("updated_at"))
            .where(documents.c.run_id == run_id)
            .group_by(documents.c.name)
            .order_by(documents.c.name)
        )
        with self.engine.connect() as conn:
            return [{"name": r.name, "versions": r.versions, "updated_at": _iso(r.updated_at)} for r in conn.execute(q)]

    # ------------------------------------------------------------------ stages
    def set_stage(self, run_id: int, stage: str, status: str, feedback: str | None = None) -> None:
        now = _now()
        with self.engine.begin() as conn:
            exists = conn.execute(
                select(run_stages.c.stage).where(run_stages.c.run_id == run_id, run_stages.c.stage == stage)
            ).first()
            values = {"status": status, "updated_at": now}
            if feedback is not None:
                values["feedback"] = feedback
            if exists:
                conn.execute(update(run_stages).where(run_stages.c.run_id == run_id, run_stages.c.stage == stage).values(**values))
            else:
                conn.execute(insert(run_stages).values(run_id=run_id, stage=stage, **values))
            detail = stage + (f": {feedback}" if feedback else "")
            conn.execute(insert(events).values(run_id=run_id, kind=f"stage_{status}", detail=detail, created_at=now))
            self._touch(conn, run_id)

    def stage_statuses(self, run_id: int) -> dict[str, str]:
        with self.engine.connect() as conn:
            rows = conn.execute(select(run_stages.c.stage, run_stages.c.status).where(run_stages.c.run_id == run_id))
            return {r.stage: r.status for r in rows}

    # ------------------------------------------------------------------ events
    def log(self, run_id: int, kind: str, detail: str = "") -> None:
        with self.engine.begin() as conn:
            conn.execute(insert(events).values(run_id=run_id, kind=kind, detail=detail, created_at=_now()))

    def list_events(self, run_id: int, limit: int = 200) -> list[dict]:
        q = select(events).where(events.c.run_id == run_id).order_by(events.c.id.desc()).limit(limit)
        with self.engine.connect() as conn:
            return [{"kind": r.kind, "detail": r.detail, "created_at": _iso(r.created_at)} for r in conn.execute(q)]

    # ------------------------------------------------------------------ hand-offs (the board)
    def create_handoff(self, agent: str, title: str, brief: str, why: str = "", from_run_id: int | None = None) -> dict:
        now = _now()
        with self.engine.begin() as conn:
            hid = conn.execute(
                insert(handoffs).values(agent=agent, title=title, brief=brief, why=why or "", from_run_id=from_run_id,
                                        status="proposed", note="", created_at=now, updated_at=now)
            ).inserted_primary_key[0]
            if from_run_id:
                conn.execute(insert(events).values(run_id=from_run_id, kind="handoff_proposed",
                                                   detail=f"#{hid} → {agent}: {title}", created_at=now))
        return self.get_handoff(hid)

    def get_handoff(self, handoff_id: int) -> dict:
        with self.engine.connect() as conn:
            row = conn.execute(select(handoffs).where(handoffs.c.id == handoff_id)).mappings().first()
        if row is None:
            raise KeyError(f"No hand-off #{handoff_id}")
        return self._handoff_dict(row)

    def list_handoffs(self, status: str | None = None, limit: int = 200) -> list[dict]:
        q = select(handoffs).order_by(handoffs.c.id.desc()).limit(limit)
        if status:
            q = q.where(handoffs.c.status == status)
        with self.engine.connect() as conn:
            return [self._handoff_dict(r) for r in conn.execute(q).mappings()]

    def update_handoff(self, handoff_id: int, **values) -> dict:
        with self.engine.begin() as conn:
            conn.execute(update(handoffs).where(handoffs.c.id == handoff_id).values(**values, updated_at=_now()))
        return self.get_handoff(handoff_id)

    @staticmethod
    def _handoff_dict(row) -> dict:
        d = dict(row)
        d["created_at"], d["updated_at"] = _iso(d["created_at"]), _iso(d["updated_at"])
        return d

    # ------------------------------------------------------------------ memory
    def remember(self, scope: str, collection: str, content: str, key: str | None = None, data: str | None = None,
                 tags: str = "", source_run_id: int | None = None) -> dict:
        """Add a memory, or replace the one with the same (scope, collection, key)."""
        now = _now()
        values = {"content": content, "data": data, "tags": tags or "", "source_run_id": source_run_id, "updated_at": now}
        with self.engine.begin() as conn:
            existing = None
            if key:
                existing = conn.execute(
                    select(memories.c.id).where(memories.c.scope == scope, memories.c.collection == collection, memories.c.key == key)
                ).scalar()
            if existing:
                conn.execute(update(memories).where(memories.c.id == existing).values(**values))
                memory_id = existing
            else:
                memory_id = conn.execute(
                    insert(memories).values(scope=scope, collection=collection, key=key or None, created_at=now, **values)
                ).inserted_primary_key[0]
            if source_run_id:
                conn.execute(insert(events).values(run_id=source_run_id, kind="memory_saved",
                                                   detail=f"{scope}/{collection}" + (f" [{key}]" if key else ""), created_at=now))
        return self.get_memory(memory_id)

    def get_memory(self, memory_id: int) -> dict:
        with self.engine.connect() as conn:
            row = conn.execute(select(memories).where(memories.c.id == memory_id)).mappings().first()
        if row is None:
            raise KeyError(f"No memory #{memory_id}")
        return self._memory_dict(row)

    def recall(self, scopes: list[str] | None = None, collection: str | None = None, query: str | None = None,
               limit: int = 50) -> list[dict]:
        q = select(memories).order_by(memories.c.updated_at.desc(), memories.c.id.desc()).limit(limit)
        if scopes:
            q = q.where(memories.c.scope.in_(scopes))
        if collection:
            q = q.where(memories.c.collection == collection)
        for word in (query or "").split():
            pattern = f"%{word}%"
            q = q.where(memories.c.content.ilike(pattern) | memories.c.key.ilike(pattern) | memories.c.tags.ilike(pattern))
        with self.engine.connect() as conn:
            return [self._memory_dict(r) for r in conn.execute(q).mappings()]

    def forget(self, memory_id: int) -> dict:
        memory = self.get_memory(memory_id)
        with self.engine.begin() as conn:
            conn.execute(memories.delete().where(memories.c.id == memory_id))
        return memory

    def memory_counts(self) -> list[dict]:
        q = select(memories.c.scope, memories.c.collection, func.count().label("n")).group_by(memories.c.scope, memories.c.collection)
        with self.engine.connect() as conn:
            return [{"scope": r.scope, "collection": r.collection, "count": r.n} for r in conn.execute(q)]

    @staticmethod
    def _memory_dict(row) -> dict:
        d = dict(row)
        d["created_at"], d["updated_at"] = _iso(d["created_at"]), _iso(d["updated_at"])
        return d

    # ------------------------------------------------------------------ tools
    def log_tool_run(self, tool: str, source: str, caller: str, ok: bool, inputs: str, summary: str,
                     duration_ms: int, run_id: int | None = None) -> int:
        with self.engine.begin() as conn:
            return conn.execute(insert(tool_runs).values(
                tool=tool, source=source, caller=caller, ok=int(ok), inputs=inputs[:4000], summary=summary[:2000],
                duration_ms=duration_ms, run_id=run_id, created_at=_now())).inserted_primary_key[0]

    def list_tool_runs(self, tool: str | None = None, limit: int = 50) -> list[dict]:
        q = select(tool_runs).order_by(tool_runs.c.id.desc()).limit(limit)
        if tool:
            q = q.where(tool_runs.c.tool == tool)
        with self.engine.connect() as conn:
            out = []
            for r in conn.execute(q).mappings():
                d = dict(r)
                d["ok"], d["created_at"] = bool(d["ok"]), _iso(d["created_at"])
                out.append(d)
            return out

    def search_documents(self, query: str, limit: int = 20) -> list[dict]:
        """Latest version of each run document containing every word of ``query``."""
        latest = (select(documents.c.run_id, documents.c.name, func.max(documents.c.version).label("v"))
                  .group_by(documents.c.run_id, documents.c.name).subquery())
        q = (select(documents.c.run_id, documents.c.name, documents.c.content, runs.c.agent, runs.c.title)
             .join(latest, (documents.c.run_id == latest.c.run_id) & (documents.c.name == latest.c.name)
                   & (documents.c.version == latest.c.v))
             .join(runs, runs.c.id == documents.c.run_id)
             .order_by(documents.c.run_id.desc()).limit(limit))
        for word in query.split():
            q = q.where(documents.c.content.ilike(f"%{word}%"))
        with self.engine.connect() as conn:
            return [dict(r) for r in conn.execute(q).mappings()]

