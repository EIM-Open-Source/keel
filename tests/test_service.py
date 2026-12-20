import pytest

from business_agents.service import AgentService, ServiceError


@pytest.fixture
def service(store_settings):
    return AgentService(store_settings, source="mcp")


def test_full_run_driven_by_claude(service):
    """The flow Claude Desktop follows through the MCP tools."""
    started = service.start_run("event-agent", "AI for accountants", "Virtual workshop in March")
    run_id = started["run_id"]
    assert started["next_stage"]["stage"] == "concept" and "Goal:" in started["next_stage"]["instructions"]

    service.save_stage_output(run_id, "concept", "# Concept v1")
    revision = service.request_revision(run_id, "concept", "Make it 45 minutes")
    assert revision["current_output"].strip() == "# Concept v1" and revision["feedback"] == "Make it 45 minutes"
    service.save_stage_output(run_id, "concept", "# Concept v2")
    approved = service.approve_stage(run_id, "concept")
    assert approved["next_stage"]["stage"] == "logistics" and not approved["run_complete"]

    listing = '```json\n{"name": "AI for accountants", "summary": "s", "description_markdown": "d", "format": "virtual", "start_at": null, "end_at": null, "timezone": "UTC", "location": {"type": "virtual"}}\n```'
    for stage in ["logistics", "program", "listing", "emails", "promote", "publish"]:
        service.save_stage_output(run_id, stage, listing if stage in ("listing", "publish") else f"# {stage}")
        result = service.approve_stage(run_id, stage)
    assert result["run_complete"] and any("event-listing.json" in n for n in result["notes"])

    run = service.get_run(run_id)
    assert run["status"] == "completed" and run["source"] == "mcp" and run["next_stage"] is None
    assert all(s["status"] == "approved" for s in run["stages"])
    docs = {d["name"]: d for d in run["documents"]}
    assert docs["01-concept.md"]["versions"] == 2 and "event-listing.json" in docs
    assert service.read_document(run_id, "01-concept.md", 1)["content"].strip() == "# Concept v1"
    assert [r["run_id"] for r in service.list_runs(agent="event-agent")] == [run_id]
    kinds = [e["kind"] for e in service.run_events(run_id)]
    assert "stage_revising" in kinds and "run_completed" in kinds


def test_resume_reports_next_stage(service):
    run_id = service.start_run("blog-agent", "Post", "Brief")["run_id"]
    service.save_stage_output(run_id, "clarity", "# Clarity")
    service.approve_stage(run_id, "clarity")
    run = service.get_run(run_id)
    assert run["next_stage"]["stage"] == "outline"
    assert run["brief"].strip() == "Brief"


def test_helpful_errors(service):
    with pytest.raises(ServiceError, match="Unknown agent"):
        service.start_run("nope", "t", "b")
    run_id = service.start_run("blog-agent", "Post", "Brief")["run_id"]
    with pytest.raises(ServiceError, match="no stage"):
        service.save_stage_output(run_id, "not-a-stage", "x")
    with pytest.raises(ServiceError, match="Nothing saved"):
        service.approve_stage(run_id, "clarity")
    with pytest.raises(ServiceError, match="No run"):
        service.get_run(99999)
    with pytest.raises(ServiceError, match="plain file names"):
        service.save_document(run_id, "../evil.md", "x")
