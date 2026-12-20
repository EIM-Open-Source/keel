import json

from business_agents.pipeline import AgentRunner
from business_agents.review import Decision
from business_agents.skills import discover_agents
from business_agents.workspace import RunWorkspace

from conftest import SKILLS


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


def make(settings, agent="blog-agent", reviewer=None):
    skill = discover_agents(SKILLS)[agent]
    llm = FakeLLM()
    notes = []
    ws = RunWorkspace.create(settings.store(), agent, "Test run")
    ws.save_brief("Write about onboarding.")
    return AgentRunner(skill, llm, settings, reviewer, notify=notes.append), llm, ws, notes


def test_runs_all_stages_and_passes_earlier_output_forward(settings):
    runner, llm, ws, _ = make(settings)
    result = runner.run(ws)
    assert result.finished and len(result.completed) == 8
    assert ws.load("01-clarity.md").strip() == "output #1" and ws.load("08-promote.md")
    assert "output #1" in llm.prompts[1]  # clarity output is in the outline prompt
    assert "Write about onboarding." in llm.prompts[0]
    assert settings.store().get_run(ws.run_id).status == "completed"


def test_stop_then_resume_skips_approved_stages(settings):
    runner, llm, ws, _ = make(settings, reviewer=ScriptedReviewer([Decision("approve"), Decision("stop")]))
    result = runner.run(ws)
    assert result.stopped_at == "outline" and result.completed == ["clarity"]
    assert settings.store().stage_statuses(ws.run_id) == {"clarity": "approved", "outline": "draft"}

    runner.reviewer = ScriptedReviewer([])
    calls_before = len(llm.prompts)
    resumed = RunWorkspace(settings.store(), ws.run_id)  # e.g. a new process using --resume
    assert runner.run(resumed).finished
    assert len(llm.prompts) - calls_before == 7  # clarity was not regenerated


def test_revision_includes_feedback_and_keeps_versions(settings):
    runner, llm, ws, _ = make(settings, reviewer=ScriptedReviewer([Decision("revise", "Focus on dentists.")]))
    runner.run(ws, only="clarity")
    assert "Focus on dentists." in llm.prompts[1] and "<previous_attempt>" in llm.prompts[1]
    store = settings.store()
    assert store.load_document(ws.run_id, "01-clarity.md", version=1).strip() == "output #1"
    assert store.load_document(ws.run_id, "01-clarity.md").strip() == "output #2"


def test_event_agent_exports_listing_json(settings):
    runner, _, ws, notes = make(settings, agent="event-agent")
    assert runner.run(ws).finished
    assert json.loads(ws.load("event-listing.json"))["name"] == "Demo"
    assert any("event-listing.json" in n for n in notes)


def test_export_writes_markdown_files(settings, tmp_path):
    runner, _, ws, _ = make(settings)
    runner.run(ws, only="clarity")
    folder = ws.export(tmp_path / "out")
    assert (folder / "00-brief.md").read_text().startswith("Write about onboarding.")
    assert (folder / "01-clarity.md").exists()
