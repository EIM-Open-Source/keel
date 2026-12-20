"""Operations on agents and runs, shared by the MCP server (Claude Desktop) and the local UI.

Here Claude itself does the writing: these operations hand it each stage's instructions and
store what it produces, stage approvals and every revision. No Anthropic API key is needed.
"""

from __future__ import annotations

from pathlib import Path

import json
from datetime import datetime, timedelta, timezone

from .agents import on_stage_approved
from .config import Settings
from .skills import SHARED_SCOPE, AgentSkill, MemoryCollection, discover_agents, load_orchestrator_instructions
from .store import Store
from .workspace import BRIEF, RunWorkspace


class ServiceError(ValueError):
    """A problem the caller can fix (unknown agent, bad stage name, ...)."""


class AgentService:
    def __init__(self, settings: Settings | None = None, source: str = "mcp"):
        self.settings = settings or Settings()
        self.source = source

    # ------------------------------------------------------------------ helpers
    @property
    def store(self) -> Store:
        return self.settings.store()

    def agents(self) -> dict[str, AgentSkill]:
        # Re-read every call so edits made in the UI apply immediately.
        return discover_agents(self.settings.skills_dir)

    def _agent(self, name: str) -> AgentSkill:
        agents = self.agents()
        if name not in agents:
            raise ServiceError(f"Unknown agent {name!r}. Available: {', '.join(agents)}")
        return agents[name]

    def _workspace(self, run_id: int) -> RunWorkspace:
        try:
            return RunWorkspace(self.store, int(run_id), self.source)
        except KeyError as exc:
            raise ServiceError(str(exc)) from exc

    def _stage(self, agent: AgentSkill, name: str):
        try:
            return agent.stage(name)
        except KeyError as exc:
            raise ServiceError(exc.args[0]) from exc

    def _stage_payload(self, agent: AgentSkill, stage_name: str) -> dict:
        stage = self._stage(agent, stage_name)
        return {
            "stage": stage.name,
            "number": stage.index,
            "of": len(agent.stages),
            "title": stage.title,
            "instructions": stage.instructions,
        }

    def _next_stage(self, agent: AgentSkill, ws: RunWorkspace) -> str | None:
        statuses = self.store.stage_statuses(ws.run_id)
        return next((s.name for s in agent.stages if statuses.get(s.name) != "approved"), None)

    # ------------------------------------------------------------------ agents
    def list_agents(self) -> list[dict]:
        return [
            {"name": a.name, "title": a.title, "description": a.description, "stages": [s.name for s in a.stages]}
            for a in self.agents().values()
        ]

    def get_agent(self, agent: str) -> dict:
        a = self._agent(agent)
        return {
            "name": a.name,
            "title": a.title,
            "description": a.description,
            "instructions": a.instructions,
            "stages": [{"name": s.name, "title": s.title} for s in a.stages],
            "memory": [m.as_dict() for m in a.memory],
        }

    def orchestrator_instructions(self) -> str:
        return load_orchestrator_instructions(self.settings.skills_dir)

    def business_profile(self) -> str:
        return self.settings.business_profile() or (
            "No business profile yet. Ask the owner for the basics (what the business does, customers, offers, "
            "voice), then save it with save_business_profile."
        )

    def save_business_profile(self, content: str) -> dict:
        if not content.strip():
            raise ServiceError("The business profile is empty")
        path = self.settings.context_dir / "business-profile.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.rstrip() + "\n", encoding="utf-8")
        return {"saved": str(path)}

    # ------------------------------------------------------------------ runs
    def start_run(self, agent: str, title: str, brief: str) -> dict:
        a = self._agent(agent)
        if not a.stages:
            raise ServiceError(f"{agent} has no stages")
        ws = RunWorkspace.create(self.store, a.name, title, self.source)
        ws.save_brief(brief)
        return {
            "run_id": ws.run_id,
            "agent": a.name,
            "agent_instructions": a.instructions,
            "business_profile": self.business_profile(),
            "memory": self.memory_context(a),
            "next_stage": self._stage_payload(a, a.stages[0].name),
        }

    # ------------------------------------------------------------------ memory
    MEMORY_PER_COLLECTION = 15

    def _collection(self, agent: str, collection: str) -> tuple[str, MemoryCollection]:
        """Find where ``agent`` stores ``collection``: its own declaration, or a shared one."""
        agents = self.agents()
        a = self._agent(agent)
        own = a.memory_collection(collection)
        if own:
            return own.scope(a.name), own
        for other in agents.values():
            shared = other.memory_collection(collection)
            if shared and shared.shared:
                return SHARED_SCOPE, shared
        options = [m.collection for m in a.memory] + sorted(
            {m.collection for o in agents.values() for m in o.memory if m.shared} - {m.collection for m in a.memory})
        raise ServiceError(f"{agent} has no memory collection {collection!r}. Use one of: {', '.join(options)} "
                           "(or declare a new one under agent.memory in its SKILL.md).")

    def remember(self, agent: str, collection: str, content: str, key: str | None = None, data: dict | None = None,
                 tags: str = "", run_id: int | None = None) -> dict:
        scope, decl = self._collection(agent, collection)
        if not content.strip():
            raise ServiceError("A memory needs some content")
        if decl.key and not (key or "").strip():
            raise ServiceError(f"{collection} entries are identified by {decl.key!r}: pass it as key")
        if run_id:
            self._workspace(run_id)
        saved = self.store.remember(scope, collection, content.strip(), key=(key or "").strip() or None,
                                    data=json.dumps(data, ensure_ascii=False) if data else None, tags=tags, source_run_id=run_id)
        return {**saved, "note": "Replaced the earlier entry with this key." if saved["created_at"] != saved["updated_at"] else "Saved."}

    def recall(self, agent: str | None = None, collection: str | None = None, query: str = "", limit: int = 30) -> list[dict]:
        scopes = [self._agent(agent).name, SHARED_SCOPE] if agent else None
        return self.store.recall(scopes, collection or None, query or None, limit)

    def forget(self, memory_id: int) -> dict:
        try:
            return {"forgotten": self.store.forget(int(memory_id))}
        except KeyError as exc:
            raise ServiceError(str(exc)) from exc

    def memory_context(self, agent: AgentSkill) -> dict:
        """What an agent is told at the start of a run: what it may remember, and what it already knows."""
        shared = {m.collection: m for o in self.agents().values() for m in o.memory if m.shared}
        collections = {m.collection: m for m in agent.memory} | {k: v for k, v in shared.items() if k not in {m.collection for m in agent.memory}}
        known = {}
        for name, decl in collections.items():
            items = self.store.recall([decl.scope(agent.name)], name, None, self.MEMORY_PER_COLLECTION)
            if items:
                known[name] = [{"id": i["id"], "key": i["key"], "content": i["content"], "updated": i["updated_at"][:10]} for i in items]
        return {
            "collections": [m.as_dict() for m in collections.values()],
            "known": known,
            "how": "Use what you know here. Call remember(agent, collection, content, key) when you learn something "
                   "worth keeping beyond this run (only with the owner's agreement for personal or sensitive details); "
                   f"recall(...) to search older entries (only the latest {self.MEMORY_PER_COLLECTION} per collection are shown).",
        }

    def memory_overview(self) -> dict:
        decls = []
        for a in self.agents().values():
            for m in a.memory:
                decls.append({**m.as_dict(), "agent": a.name, "scope": m.scope(a.name)})
        return {"collections": decls, "counts": self.store.memory_counts(), "recent": self.store.recall(limit=200)}

    # ------------------------------------------------------------------ hand-offs & the board
    def hand_off(self, agent: str, title: str, brief: str, why: str = "", from_run_id: int | None = None) -> dict:
        self._agent(agent)
        if from_run_id:
            self._workspace(from_run_id)
        if not title.strip() or not brief.strip():
            raise ServiceError("A hand-off needs a title and a brief")
        return self.store.create_handoff(agent, title.strip(), brief.strip(), why.strip(), from_run_id)

    def list_handoffs(self, status: str | None = "proposed") -> list[dict]:
        return self.store.list_handoffs(status=status or None)

    def _handoff(self, handoff_id: int) -> dict:
        try:
            return self.store.get_handoff(int(handoff_id))
        except KeyError as exc:
            raise ServiceError(str(exc)) from exc

    def start_handoff(self, handoff_id: int) -> dict:
        h = self._handoff(handoff_id)
        if h["status"] == "started":
            raise ServiceError(f"Hand-off #{h['id']} was already started as run #{h['run_id']}; use get_run to continue it.")
        brief = h["brief"]
        if h["why"]:
            brief += f"\n\nWhy this matters: {h['why']}"
        source = None
        if h["from_run_id"]:
            src = self.store.get_run(h["from_run_id"])
            brief += f"\n\n(Handed off from run #{src.id}: {src.agent} — {src.title}. Use read_document on that run for details.)"
            source = {"run_id": src.id, "agent": src.agent, "title": src.title,
                      "documents": [d["name"] for d in self.store.list_documents(src.id)]}
        result = self.start_run(h["agent"], h["title"], brief)
        self.store.update_handoff(h["id"], status="started", run_id=result["run_id"])
        self.store.log(result["run_id"], "from_handoff", f"#{h['id']}")
        return {**result, "handoff_id": h["id"], "source_run": source}

    def dismiss_handoff(self, handoff_id: int, reason: str = "") -> dict:
        h = self._handoff(handoff_id)
        return self.store.update_handoff(h["id"], status="dismissed", note=reason.strip())

    def status_board(self) -> dict:
        """One view of everything: what needs the owner, what's in progress, what's queued."""
        agents = self.agents()
        started_from = {h["run_id"]: h["id"] for h in self.store.list_handoffs(status="started") if h["run_id"]}
        waiting, in_progress, done = [], [], []
        cutoff = datetime.now(timezone.utc) - timedelta(days=14)
        last = {}
        for r in self.store.list_runs(limit=500):
            last.setdefault(r.agent, {"run_id": r.id, "status": r.status, "date": r.updated_at[:10]})
            if r.status == "completed":
                if datetime.fromisoformat(r.updated_at) >= cutoff and len(done) < 10:
                    done.append({"run_id": r.id, "agent": r.agent, "title": r.title, "completed": r.updated_at[:10]})
                continue
            if r.status != "active" or r.agent not in agents:
                continue
            a = agents[r.agent]
            statuses = self.store.stage_statuses(r.id)
            nxt = next((s for s in a.stages if statuses.get(s.name) != "approved"), None)
            item = {
                "run_id": r.id, "agent": r.agent, "title": r.title, "updated": r.updated_at,
                "progress": f"{sum(1 for s in a.stages if statuses.get(s.name) == 'approved')}/{len(a.stages)}",
                "stage": nxt.name if nxt else None, "stage_status": statuses.get(nxt.name, "pending") if nxt else None,
                "from_handoff": started_from.get(r.id),
            }
            (waiting if item["stage_status"] in ("draft", "revising") else in_progress).append(item)
        proposed = self.store.list_handoffs(status="proposed")
        today = datetime.now(timezone.utc).date().isoformat()
        suggestions = []
        if "clarity-agent" in agents and "clarity-agent" not in last:
            suggestions.append("No clarity interview yet: start with the clarity-agent so every other agent knows the business.")
        if "daily-check-in" in agents and last.get("daily-check-in", {}).get("date") != today:
            suggestions.append("No check-in today: a 10-minute daily-check-in turns what happened into posts and ideas.")
        if waiting:
            suggestions.append(f"{len(waiting)} stage(s) are waiting for the owner's review.")
        if proposed:
            suggestions.append(f"{len(proposed)} hand-off(s) are waiting to be started or dismissed.")
        return {
            "waiting_on_owner": waiting,
            "in_progress": in_progress,
            "proposed_handoffs": proposed,
            "recently_completed": done,
            "last_run_per_agent": last,
            "suggestions": suggestions,
        }

    def save_stage_output(self, run_id: int, stage: str, content: str) -> dict:
        ws = self._workspace(run_id)
        a = self._agent(ws.run.agent)
        st = self._stage(a, stage)
        ref = ws.save(st.output, content)
        ws.mark_draft(st.name)
        return {"saved": ref, "status": "draft", "reminder": "Show this to the owner and ask them to approve it or give feedback."}

    def approve_stage(self, run_id: int, stage: str) -> dict:
        ws = self._workspace(run_id)
        a = self._agent(ws.run.agent)
        st = self._stage(a, stage)
        output = ws.load(st.output)
        if output is None:
            raise ServiceError(f"Nothing saved for stage {stage!r} yet; call save_stage_output first.")
        notes = on_stage_approved(a.name, st, output, ws, self.settings)
        ws.mark_approved(st.name)
        nxt = self._next_stage(a, ws)
        if nxt is None:
            ws.set_status("completed")
            return {"approved": stage, "notes": notes, "run_complete": True, "next_stage": None}
        return {"approved": stage, "notes": notes, "run_complete": False, "next_stage": self._stage_payload(a, nxt)}

    def request_revision(self, run_id: int, stage: str, feedback: str) -> dict:
        ws = self._workspace(run_id)
        a = self._agent(ws.run.agent)
        st = self._stage(a, stage)
        ws.mark_revising(st.name, feedback)
        return {
            "stage": self._stage_payload(a, st.name),
            "current_output": ws.load(st.output) or "",
            "feedback": feedback,
            "reminder": "Revise the whole deliverable using the feedback, then call save_stage_output again.",
        }

    def get_run(self, run_id: int) -> dict:
        ws = self._workspace(run_id)
        run = ws.run
        statuses = self.store.stage_statuses(ws.run_id)
        stages = []
        try:
            a = self._agent(run.agent)
            stages = [{"name": s.name, "title": s.title, "output": s.output, "status": statuses.get(s.name, "pending")} for s in a.stages]
            nxt = self._next_stage(a, ws)
        except ServiceError:  # agent was deleted or renamed since the run started
            a, nxt = None, None
        return {
            "run_id": run.id,
            "agent": run.agent,
            "title": run.title,
            "status": run.status,
            "source": run.source,
            "created_at": run.created_at,
            "updated_at": run.updated_at,
            "brief": ws.load(BRIEF) or "",
            "stages": stages,
            "next_stage": self._stage_payload(a, nxt) if (a and nxt) else None,
            "memory": self.memory_context(a) if (a and nxt and run.status == "active") else None,
            "documents": self.store.list_documents(ws.run_id),
        }

    def list_runs(self, agent: str | None = None, status: str | None = None) -> list[dict]:
        out = []
        for r in self.store.list_runs(agent=agent or None, status=status or None):
            statuses = self.store.stage_statuses(r.id)
            out.append(
                {
                    "run_id": r.id,
                    "agent": r.agent,
                    "title": r.title,
                    "status": r.status,
                    "source": r.source,
                    "created_at": r.created_at,
                    "updated_at": r.updated_at,
                    "approved_stages": [s for s, st in statuses.items() if st == "approved"],
                }
            )
        return out

    def read_document(self, run_id: int, name: str, version: int | None = None) -> dict:
        ws = self._workspace(run_id)
        content = self.store.load_document(ws.run_id, name, version)
        if content is None:
            raise ServiceError(f"No document {name!r} in run #{run_id}")
        return {"run_id": ws.run_id, "name": name, "version": version or "latest", "content": content}

    def save_document(self, run_id: int, name: str, content: str) -> dict:
        ws = self._workspace(run_id)
        if "/" in name or "\\" in name or not name.strip():
            raise ServiceError("Document names are plain file names like notes.md or listing.json")
        return {"saved": ws.save(name, content)}

    def run_events(self, run_id: int) -> list[dict]:
        return self.store.list_events(self._workspace(run_id).run_id)

    def export_run(self, run_id: int, out_dir: Path | None = None) -> dict:
        folder = self._workspace(run_id).export(out_dir or self.settings.runs_dir)
        return {"exported_to": str(folder)}
