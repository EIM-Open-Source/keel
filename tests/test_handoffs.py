"""Hand-offs between agents, the status board, and profile updates from approved stages."""

import pytest

from business_agents.handoffs import extract_handoffs, extract_profile
from business_agents.service import AgentService, ServiceError

REPORT = """# Clarity report

1. In one sentence: bookkeeping clean-ups for busy trades businesses.

```business-profile
# Business profile
- Name: Acme Bookkeeping
```

```handoffs
[
  {"agent": "offer-agent", "title": "Fixed-price clean-up offer", "brief": "Package the clean-up.", "why": "Best clients ask for it"},
  {"agent": "blog-agent", "title": "Post: 5 signs your books need a clean-up", "brief": "From client stories."},
  {"agent": "no-such-agent", "title": "x", "brief": "y"}
]
```
"""


def _run_clarity(svc: AgentService) -> int:
    run_id = svc.start_run("clarity-agent", "Founder clarity", "New client onboarding")["run_id"]
    for stage in ["current-state", "struggles", "outreach", "customer-journey", "strengths"]:
        svc.save_stage_output(run_id, stage, f"# {stage}\n\nNotes.")
        svc.approve_stage(run_id, stage)
    svc.save_stage_output(run_id, "clarity-report", REPORT)
    return run_id


def test_extract_handoffs_and_profile():
    items, problems = extract_handoffs(REPORT)
    assert [i["agent"] for i in items] == ["offer-agent", "blog-agent", "no-such-agent"]
    assert items[1]["why"] == ""
    assert not problems
    assert extract_profile(REPORT).endswith("- Name: Acme Bookkeeping")
    _, problems = extract_handoffs("```handoffs\n[not json\n```")
    assert problems


def test_clarity_report_updates_profile_and_creates_handoffs(settings):
    settings.context_dir.mkdir(parents=True)
    (settings.context_dir / "business-profile.md").write_text("# Old profile\n")
    svc = AgentService(settings)
    run_id = _run_clarity(svc)

    result = svc.approve_stage(run_id, "clarity-report")
    assert result["run_complete"]
    notes = "\n".join(result["notes"])
    assert "Business profile updated" in notes and "no-such-agent" in notes
    assert "Acme Bookkeeping" in (settings.context_dir / "business-profile.md").read_text()
    assert svc.read_document(run_id, "business-profile.previous.md")["content"].startswith("# Old profile")

    proposed = svc.list_handoffs()
    assert {h["agent"] for h in proposed} == {"offer-agent", "blog-agent"}
    assert all(h["from_run_id"] == run_id for h in proposed)


def test_start_and_dismiss_handoffs_and_board(settings):
    svc = AgentService(settings)
    run_id = _run_clarity(svc)
    svc.approve_stage(run_id, "clarity-report")
    offer = next(h for h in svc.list_handoffs() if h["agent"] == "offer-agent")
    blog = next(h for h in svc.list_handoffs() if h["agent"] == "blog-agent")

    started = svc.start_handoff(offer["id"])
    assert started["agent"] == "offer-agent" and started["next_stage"]["stage"] == "audience-problem"
    assert started["source_run"]["run_id"] == run_id
    assert "06-clarity-report.md" in started["source_run"]["documents"]
    assert f"run #{run_id}" in svc.get_run(started["run_id"])["brief"]
    with pytest.raises(ServiceError):
        svc.start_handoff(offer["id"])

    svc.dismiss_handoff(blog["id"], "later")
    assert svc.list_handoffs() == []

    svc.save_stage_output(started["run_id"], "audience-problem", "Draft")
    board = svc.status_board()
    assert [r["run_id"] for r in board["waiting_on_owner"]] == [started["run_id"]]
    assert board["waiting_on_owner"][0]["from_handoff"] == offer["id"]
    assert board["recently_completed"][0]["agent"] == "clarity-agent"
    assert any("check-in" in s for s in board["suggestions"])
    assert not any("clarity interview" in s for s in board["suggestions"])


def test_manual_hand_off_validates(settings):
    svc = AgentService(settings)
    with pytest.raises(ServiceError):
        svc.hand_off("nope", "t", "b")
    with pytest.raises(ServiceError):
        svc.hand_off("blog-agent", "t", "  ")
    h = svc.hand_off("blog-agent", "Post about our launch", "Launch on 1 May", why="Launch")
    assert h["status"] == "proposed" and h["from_run_id"] is None


def test_daily_check_in_feeds_blog(settings):
    svc = AgentService(settings)
    run_id = svc.start_run("daily-check-in", "Check-in", "")["run_id"]
    svc.save_stage_output(run_id, "check-in", "A client asked about VAT deadlines.")
    svc.approve_stage(run_id, "check-in")
    svc.save_stage_output(run_id, "ideas", '```handoffs\n[{"agent":"blog-agent","title":"VAT deadlines explained","brief":"Client asked."}]\n```')
    svc.approve_stage(run_id, "ideas")
    (h,) = svc.list_handoffs()
    assert h["agent"] == "blog-agent" and h["from_run_id"] == run_id
