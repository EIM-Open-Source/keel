"""Operations on agents and runs, shared by the MCP server (Claude Desktop) and the local UI.

Here Claude itself does the writing: these operations hand it each stage's instructions and
store what it produces, stage approvals and every revision. No Anthropic API key is needed.
"""

from __future__ import annotations

from pathlib import Path

from .agents import hooks_for
from .config import Settings
from .skills import AgentSkill, discover_agents, load_orchestrator_instructions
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
            "next_stage": self._stage_payload(a, a.stages[0].name),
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
        notes = hooks_for(a.name).after_stage(st, output, ws)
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
