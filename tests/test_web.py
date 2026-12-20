import io
import json
import shutil
import threading
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from business_agents.config import Settings
from business_agents.web.server import Api, ApiError, make_handler, package_skill_zip

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def api(tmp_path):
    shutil.copytree(REPO / "skills", tmp_path / "skills")
    shutil.copytree(REPO / "templates", tmp_path / "templates")
    return Api(Settings(skills_dir=tmp_path / "skills", runs_dir=tmp_path / "runs", context_dir=tmp_path))


def test_lists_agents_and_orchestrator(api):
    skills = {s["name"]: s for s in api.list_skills()["skills"]}
    assert skills["blog-agent"]["is_agent"] and len(skills["blog-agent"]["stages"]) == 8
    assert skills["blog-agent"]["stages"][0]["file"] == "blog-agent/stages/01-clarity.md"
    assert not skills["business-orchestrator"]["is_agent"]
    assert skills["business-orchestrator"]["title"] == "Business Orchestrator"


def test_edit_stage_file_round_trip(api):
    path = "blog-agent/stages/01-clarity.md"
    content = api.read_skill_file(path)["content"].replace("Goal:", "Goal (edited):")
    api.write_skill_file(path, content)
    assert "Goal (edited):" in api.read_skill_file(path)["content"]


def test_rejects_breaking_edits(api):
    with pytest.raises(ApiError, match="name"):
        api.write_skill_file("blog-agent/SKILL.md", "---\nname: wrong\ndescription: x\n---\nbody")
    with pytest.raises(ApiError, match="frontmatter"):
        api.write_skill_file("blog-agent/stages/01-clarity.md", "no frontmatter")
    # renaming a stage that SKILL.md lists would break the agent: refused and rolled back
    original = api.read_skill_file("blog-agent/stages/01-clarity.md")["content"]
    with pytest.raises(ApiError, match="Not saved"):
        api.write_skill_file("blog-agent/stages/01-clarity.md", original.replace("name: clarity", "name: ideas"))
    assert api.read_skill_file("blog-agent/stages/01-clarity.md")["content"] == original


def test_refuses_paths_outside_skills(api):
    with pytest.raises(ApiError):
        api.read_skill_file("../pyproject.toml")


def test_create_agent_and_add_stage(api):
    skill = api.create_agent("newsletter-agent", "Newsletter Agent", "Writes the monthly newsletter.")["skill"]
    assert skill["is_agent"] and skill["title"] == "Newsletter Agent" and not skill["error"]
    skill = api.add_stage("newsletter-agent", "research", "Research")["skill"]
    assert [s["name"] for s in skill["stages"]] == ["first-stage", "research"]
    with pytest.raises(ApiError):
        api.create_agent("Bad Name", "x", "y")


def test_package_zip_strips_agent_block(api):
    data = package_skill_zip(api.skills_dir / "event-agent")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = zf.namelist()
        skill_md = zf.read("event-agent/SKILL.md").decode()
    assert "event-agent/stages/04-listing.md" in names
    assert "agent:" not in skill_md.split("---")[1] and "name: event-agent" in skill_md


def test_http_server_serves_ui_and_blocks_foreign_hosts(api):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(api))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        assert b"Business Agents" in urllib.request.urlopen(base + "/").read()
        skills = json.load(urllib.request.urlopen(base + "/api/skills"))
        assert any(s["name"] == "event-agent" for s in skills["skills"])
        req = urllib.request.Request(base + "/api/skills", headers={"Host": "evil.example"})
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req)
        assert exc.value.code == 403
        # writes must be JSON (blocks simple cross-site form posts)
        req = urllib.request.Request(base + "/api/agents", data=b"name=x", method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req)
        assert exc.value.code == 415
    finally:
        httpd.shutdown()


def test_runs_listed_with_or_without_run_json(api):
    with_meta = api.runs_dir / "blog-agent" / "20261220-100000-a"
    with_meta.mkdir(parents=True)
    (with_meta / "run.json").write_text('{"agent": "blog-agent", "title": "A", "approved_stages": ["clarity"]}')
    (with_meta / "01-clarity.md").write_text("# Clarity")
    bare = api.runs_dir / "event-agent" / "20261220-110000-b"
    bare.mkdir(parents=True)
    (bare / "01-concept.md").write_text("# Concept")
    runs = {r["title"]: r for r in api.list_runs()["runs"]}
    assert runs["A"]["approved_stages"] == ["clarity"] and runs["A"]["files"] == ["01-clarity.md"]
    assert runs["20261220-110000-b"]["agent"] == "event-agent"
    assert "Clarity" in api.read_run_file("blog-agent/20261220-100000-a/01-clarity.md")["content"]
