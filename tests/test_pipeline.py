import json
from pathlib import Path

from business_agents.config import Settings
from business_agents.pipeline import AgentRunner
from business_agents.review import Decision
from business_agents.skills import discover_agents
from business_agents.workspace import RunWorkspace

SKILLS = Path(__file__).resolve().parents[1] / "skills"


class FakeLLM:
    """Records prompts and returns a canned answer per stage (no network)."""

    def __init__(self):
        self.prompts = []

    def complete(self, system, prompt):
        self.prompts.append(prompt)
        if "Current stage 4/7: Listing" in prompt or "Current stage 7/7: Publish" in prompt:
            listing = {"name": "Demo", "summary": "s", "description_markdown": "d", "format": "virtual",
                       "start_at": None, "end_at": None, "timezone": "UTC", "location": {"type": "virtual"}}
            return "Listing\n```json\n" + json.dumps(listing) + "\n```"
        return f"output #{len(self.prompts)}"


class ScriptedReviewer:
    def __init__(self, decisions):
        self.decisions = list(decisions)

    def review(self, stage, output, path):
        return self.decisions.pop(0) if self.decisions else Decision("approve")


def make(tmp_path, agent="blog-agent", reviewer=None):
    settings = Settings(skills_dir=SKILLS, runs_dir=tmp_path, context_dir=tmp_path / "ctx")
    skill = discover_agents(SKILLS)[agent]
    llm = FakeLLM()
    ws = RunWorkspace.create(tmp_path, agent, "Test run")
    ws.save_brief("Write about onboarding.")
    return AgentRunner(skill, llm, settings, reviewer), llm, ws


def test_runs_all_stages_and_passes_earlier_output_forward(tmp_path):
    runner, llm, ws = make(tmp_path)
    result = runner.run(ws)
    assert result.finished and len(result.completed) == 8
    assert (ws.path / "01-clarity.md").exists() and (ws.path / "08-promote.md").exists()
    assert "output #1" in llm.prompts[1]  # clarity output is in the outline prompt
    assert "Write about onboarding." in llm.prompts[0]


def test_stop_then_resume_skips_approved_stages(tmp_path):
    runner, llm, ws = make(tmp_path, reviewer=ScriptedReviewer([Decision("approve"), Decision("stop")]))
    result = runner.run(ws)
    assert result.stopped_at == "outline" and result.completed == ["clarity"]

    runner.reviewer = ScriptedReviewer([])
    calls_before = len(llm.prompts)
    result = runner.run(ws)
    assert result.finished
    assert len(llm.prompts) - calls_before == 7  # clarity was not regenerated


def test_revision_includes_feedback(tmp_path):
    runner, llm, ws = make(tmp_path, reviewer=ScriptedReviewer([Decision("revise", "Focus on dentists.")]))
    runner.run(ws, only="clarity")
    assert "Focus on dentists." in llm.prompts[1] and "<previous_attempt>" in llm.prompts[1]


def test_event_agent_exports_listing_json(tmp_path):
    runner, _, ws = make(tmp_path, agent="event-agent")
    assert runner.run(ws).finished
    listing = json.loads((ws.path / "event-listing.json").read_text())
    assert listing["name"] == "Demo"
