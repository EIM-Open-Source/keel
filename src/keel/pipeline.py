"""Run an agent skill stage by stage, with review checkpoints and resumable state."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .agents import on_stage_approved
from .config import Settings
from .llm import LLM
from .review import AutoApprove, Reviewer
from .skills import AgentSkill, Stage
from .workspace import RunWorkspace

MAX_REVISIONS = 5


@dataclass
class RunResult:
    agent: str
    workspace: RunWorkspace
    completed: list[str] = field(default_factory=list)
    stopped_at: str | None = None

    @property
    def finished(self) -> bool:
        return self.stopped_at is None

    def summary(self) -> str:
        status = "finished" if self.finished else f"stopped at stage '{self.stopped_at}'"
        return f"{self.agent} {status}. Completed: {', '.join(self.completed) or 'none'}. Saved as {self.workspace.ref}."


class AgentRunner:
    def __init__(
        self,
        agent: AgentSkill,
        llm: LLM,
        settings: Settings,
        reviewer: Reviewer | None = None,
        notify: Callable[[str], None] = print,
    ):
        self.agent = agent
        self.llm = llm
        self.settings = settings
        self.reviewer = reviewer or AutoApprove()
        self.notify = notify

    # ------------------------------------------------------------------ prompts
    def system_prompt(self) -> str:
        parts = [self.agent.instructions]
        profile = self.settings.business_profile()
        if profile:
            parts.append("# Business profile\n\n" + profile)
        from .service import AgentService

        known = AgentService(self.settings, source="cli").memory_context(self.agent)["known"]
        if known:
            lines = [f"## {name}\n" + "\n".join(f"- {i['content']}" for i in items) for name, items in known.items()]
            parts.append("# What you remember from earlier runs\n\n" + "\n\n".join(lines))
        parts.append(
            "# How you are being run\n\n"
            "You are executing ONE stage at a time. Do only the current stage, using the brief and the "
            "approved outputs of earlier stages. Output the stage deliverable in Markdown, nothing else."
        )
        return "\n\n".join(parts)

    def stage_prompt(self, stage: Stage, ws: RunWorkspace, previous_attempt: str | None, feedback: str) -> str:
        parts = ["# Brief\n\n" + (ws.load_brief() or "(no brief provided)")]
        earlier = [s for s in self.agent.stages if s.index < stage.index]
        if earlier:
            parts.append("# Approved work from earlier stages")
            for s in earlier:
                content = ws.load(s.output)
                if content:
                    parts.append(f"## Stage {s.index}: {s.title}\n\n{content}")
        parts.append(f"# Current stage {stage.index}/{len(self.agent.stages)}: {stage.title}\n\n{stage.instructions}")
        if previous_attempt is not None:
            parts.append(
                "# Revision requested\n\nYour previous attempt at this stage:\n\n"
                f"<previous_attempt>\n{previous_attempt}\n</previous_attempt>\n\n"
                f"Feedback from the business owner:\n\n<feedback>\n{feedback}\n</feedback>\n\n"
                "Produce the complete revised deliverable for this stage."
            )
        return "\n\n".join(parts)

    # ------------------------------------------------------------------ running
    def run(self, ws: RunWorkspace, start_at: str | None = None, only: str | None = None) -> RunResult:
        result = RunResult(agent=self.agent.name, workspace=ws)
        stages = self.agent.stages
        if only:
            stages = [self.agent.stage(only)]
        elif start_at:
            first = self.agent.stage(start_at).index
            stages = [s for s in stages if s.index >= first]

        for stage in stages:
            if ws.is_approved(stage.name) and not (only or start_at == stage.name):
                result.completed.append(stage.name)  # resume: already done
                continue
            if not self._run_stage(stage, ws):
                result.stopped_at = stage.name
                return result
            result.completed.append(stage.name)
        if all(ws.is_approved(s.name) for s in self.agent.stages):
            ws.set_status("completed")
            self.settings.log.info("agent", "run_completed", f"{self.agent.name} run #{ws.run_id} completed",
                                   agent=self.agent.name, run_id=ws.run_id)
        return result

    def _run_stage(self, stage: Stage, ws: RunWorkspace) -> bool:
        previous, feedback = None, ""
        for _ in range(MAX_REVISIONS + 1):
            log = self.settings.log
            start = time.monotonic()
            try:
                output = self.llm.complete(self.system_prompt(), self.stage_prompt(stage, ws, previous, feedback))
            except Exception as exc:
                log.exception("llm", "stage_generation_failed", exc, agent=self.agent.name, run_id=ws.run_id,
                              duration_ms=int((time.monotonic() - start) * 1000),
                              data={"stage": stage.name, "model": self.settings.model})
                raise
            log.info("llm", "stage_generated", f"{self.agent.name} run #{ws.run_id}: wrote {stage.name}",
                     agent=self.agent.name, run_id=ws.run_id, duration_ms=int((time.monotonic() - start) * 1000),
                     data={"stage": stage.name, "model": self.settings.model, "chars": len(output),
                           "revision": previous is not None})
            ref = ws.save(stage.output, output)
            ws.mark_draft(stage.name)
            decision = self.reviewer.review(stage, output, ref) if stage.checkpoint else None
            if decision is None or decision.action == "approve":
                # The latest saved version is what gets approved (it may have been edited in the UI).
                for note in on_stage_approved(self.agent.name, stage, ws.load(stage.output) or output, ws, self.settings):
                    self.notify(note)
                ws.mark_approved(stage.name)
                log.info("agent", "stage_approved", f"{self.agent.name} run #{ws.run_id}: approved {stage.name}",
                         agent=self.agent.name, run_id=ws.run_id, data={"stage": stage.name})
                return True
            if decision.action == "stop":
                log.info("agent", "run_paused", f"{self.agent.name} run #{ws.run_id}: stopped at {stage.name}",
                         agent=self.agent.name, run_id=ws.run_id)
                return False
            ws.mark_revising(stage.name, decision.feedback)
            log.info("agent", "revision_requested", f"{self.agent.name} run #{ws.run_id}: revise {stage.name}",
                     agent=self.agent.name, run_id=ws.run_id, data={"stage": stage.name, "feedback": decision.feedback})
            previous, feedback = ws.load(stage.output) or output, decision.feedback
        return False
