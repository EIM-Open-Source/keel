"""Top-level agent: talks with the business owner and delegates to specialist agents.

Claude decides which specialist to call via tool use; each specialist runs as a staged
pipeline (``AgentRunner``) with the owner reviewing each stage. The loop is written by hand
(not the SDK tool runner) so a human can be in the loop at every checkpoint.
"""

from __future__ import annotations

import json

import anthropic

from .config import Settings
from .llm import ClaudeLLM
from .pipeline import AgentRunner
from .review import ConsoleReviewer, Reviewer
from .skills import AgentSkill, discover_agents, load_orchestrator_instructions
from .workspace import RunWorkspace

MAX_TOOL_ROUNDS = 20
TOOL_RESULT_CHAR_LIMIT = 20_000


class Orchestrator:
    def __init__(self, settings: Settings | None = None, reviewer: Reviewer | None = None, client: anthropic.Anthropic | None = None):
        self.settings = settings or Settings()
        self.llm = ClaudeLLM(self.settings, client)
        self.client = self.llm.client
        self.reviewer = reviewer or ConsoleReviewer()
        self.agents: dict[str, AgentSkill] = discover_agents(self.settings.skill_sources())
        self.messages: list[dict] = []

    # ------------------------------------------------------------------ tools
    def tools(self) -> list[dict]:
        return [
            {
                "name": "list_agents",
                "description": "List the specialist agents available, with what each does and its stages.",
                "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
                "strict": True,
            },
            {
                "name": "run_agent",
                "description": (
                    "Start a specialist agent on a task. The agent works stage by stage and the business owner "
                    "reviews each stage, so this can take a while. Returns a summary, where files were saved, "
                    "and the final stage's output so it can be reused in other briefs."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "agent": {"type": "string", "enum": sorted(self.agents)},
                        "title": {"type": "string", "description": "Short working title for this piece of work."},
                        "brief": {
                            "type": "string",
                            "description": "Full brief: objective, audience, key facts, constraints, deadline, "
                            "material from the owner, and what done looks like.",
                        },
                    },
                    "required": ["agent", "title", "brief"],
                    "additionalProperties": False,
                },
                "strict": True,
            },
        ]

    def list_agents(self) -> str:
        return json.dumps(
            [
                {"name": a.name, "title": a.title, "description": a.description, "stages": [s.name for s in a.stages]}
                for a in self.agents.values()
            ],
            indent=2,
        )

    def run_agent(self, agent: str, title: str, brief: str) -> str:
        skill = self.agents[agent]
        ws = RunWorkspace.create(self.settings.store(), agent, title, source="chat")
        ws.save_brief(brief)
        print(f"\n▶ Handing off to {skill.title}: {title}")
        result = AgentRunner(skill, self.llm, self.settings, self.reviewer).run(ws)
        last = skill.stage(result.completed[-1]) if result.completed else None
        last_output = (ws.load(last.output) or "") if last else ""
        return f"{result.summary()}\n\nFinal stage output:\n{last_output[:TOOL_RESULT_CHAR_LIMIT]}"

    def _call_tool(self, name: str, args: dict) -> tuple[str, bool]:
        try:
            if name == "list_agents":
                return self.list_agents(), False
            if name == "run_agent":
                return self.run_agent(**args), False
            return f"Unknown tool {name}", True
        except Exception as exc:  # report tool failures to Claude instead of crashing the chat
            return f"{type(exc).__name__}: {exc}", True

    # ------------------------------------------------------------------ loop
    def system_prompt(self) -> str:
        parts = [load_orchestrator_instructions(self.settings.skills_dir)]
        profile = self.settings.business_profile()
        if profile:
            parts.append("# Business profile\n\n" + profile)
        return "\n\n".join(parts)

    def send(self, user_text: str) -> str:
        """Send one owner message; run tool calls until Claude replies. Returns Claude's reply text."""
        self.messages.append({"role": "user", "content": user_text})
        for _ in range(MAX_TOOL_ROUNDS):
            response = self.client.beta.messages.create(
                max_tokens=16000,
                system=self.system_prompt(),
                tools=self.tools(),
                cache_control={"type": "ephemeral"},
                messages=self.messages,
                **self.llm.request_options(),
            )
            # Append the full content (thinking, fallback and tool_use blocks included), unchanged.
            self.messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason == "refusal":
                return "Sorry — that request was declined. Try rephrasing it."
            if response.stop_reason != "tool_use":
                return "".join(b.text for b in response.content if b.type == "text")

            results = []
            for block in response.content:
                if block.type == "tool_use":
                    output, is_error = self._call_tool(block.name, block.input)
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": output, "is_error": is_error})
            self.messages.append({"role": "user", "content": results})
        return "Stopped: too many tool rounds in one turn."
