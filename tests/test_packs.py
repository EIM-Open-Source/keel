"""Agent packs (agents in their own git repos) and building agents with install_agent."""

import shutil
import subprocess
from pathlib import Path

import pytest

from business_agents.config import Settings
from business_agents.service import AgentService, ServiceError
from business_agents.web.server import Api, ApiError

SKILLS = Path(__file__).resolve().parents[1] / "skills"

SKILL_MD = """---
name: acme-linkedin-agent
description: Writes LinkedIn posts in Acme's voice. Use when someone wants a LinkedIn post.
agent:
  title: Acme LinkedIn Agent
  stages:
    - angle
    - draft
  memory:
    - collection: posted-topics
      key: topic
      description: Topics already posted.
---

# Acme LinkedIn Agent

Writes posts using reference/method.md.
"""

STAGE = """---
name: {name}
title: {title}
output: {n:02d}-{name}.md
checkpoint: true
---

Goal: {title}.

End with **Open questions**.
"""

FILES = {
    "SKILL.md": SKILL_MD,
    "stages/01-angle.md": STAGE.format(name="angle", title="Angle", n=1),
    "stages/02-draft.md": STAGE.format(name="draft", title="Draft", n=2),
    "reference/method.md": "# Acme method\n\n1. Hook. 2. Story. 3. Lesson.\n",
}


@pytest.fixture(autouse=True)
def git_identity(monkeypatch):
    for var, value in {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
                       "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"}.items():
        monkeypatch.setenv(var, value)
    if not shutil.which("git"):
        pytest.skip("git not installed")


def _settings(tmp: Path, name: str) -> Settings:
    return Settings(skills_dir=SKILLS, runs_dir=tmp / name / "runs", context_dir=tmp / name / "ctx",
                    packs_dir=tmp / name / "packs", database_url=f"sqlite:///{tmp / name / 'db.sqlite'}")


def test_validate_agent_reports_problems(settings):
    svc = AgentService(settings)
    assert svc.validate_agent("acme-linkedin-agent", FILES)["ok"]
    bad = svc.validate_agent("acme-linkedin-agent", {**FILES, "stages/02-draft.md": "no frontmatter"})
    assert not bad["ok"] and "draft" in bad["problems"][0]
    assert not svc.validate_agent("Bad Name", FILES)["ok"]
    assert not svc.validate_agent("acme-linkedin-agent", {**FILES, "../evil.md": "x"})["ok"]
    assert svc.validate_agent("blog-agent", {"SKILL.md": SKILL_MD.replace("acme-linkedin-agent", "blog-agent")})["warnings"]


def test_build_into_pack_push_and_install_elsewhere(tmp_path):
    # The agency's private remote (a bare repo stands in for GitHub).
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    subprocess.run(["git", "-C", str(remote), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)  # like GitHub's default branch

    # Our machine: create a pack, build an agent into it, push.
    ours = AgentService(_settings(tmp_path, "ours"))
    created = ours.new_pack(str(tmp_path / "acme-agents"), "acme-agents", title="Acme Agency Agents")
    assert created["added"]["linked"]
    subprocess.run(["git", "-C", str(tmp_path / "acme-agents"), "remote", "add", "origin", str(remote)], check=True)
    assert {d["id"] for d in ours.destinations()} == {"local", "acme-agents"}

    result = ours.install_agent("acme-agents", "acme-linkedin-agent", FILES)
    assert result["destination"] == "acme-agents" and any("sync_pack" in n for n in result["next_steps"])
    assert (tmp_path / "acme-agents" / "skills" / "acme-linkedin-agent" / "reference" / "method.md").exists()
    agents = {a["name"]: a for a in ours.list_agents()}
    assert agents["acme-linkedin-agent"]["source"] == "acme-agents"
    assert ours.list_packs()["packs"][0]["git"]["changed_files"] > 0

    assert "pushed" in ours.sync_pack("acme-agents", "Add LinkedIn agent")["detail"]
    assert ours.list_packs()["packs"][0]["git"]["changed_files"] == 0

    # Someone else at the agency: install the pack from the remote and run the agent.
    theirs = AgentService(_settings(tmp_path, "theirs"))
    added = theirs.add_pack(f"file://{remote}")
    assert added["added"]["agents"] == ["acme-linkedin-agent"] and not added["added"]["linked"]
    run = theirs.start_run("acme-linkedin-agent", "Post", "Our new hire")
    assert run["next_stage"]["stage"] == "angle"
    assert "posted-topics" in {c["collection"] for c in run["memory"]["collections"]}

    # An update pushed by us reaches them with update_pack.
    ours.install_agent("acme-agents", "acme-linkedin-agent",
                       {**FILES, "reference/method.md": "# Acme method v2\n"}, overwrite=True)
    ours.sync_pack("acme-agents", "Method v2")
    theirs.update_pack("acme-agents")
    pack_dir = Path(theirs.list_packs()["packs"][0]["path"])
    assert "v2" in (pack_dir / "skills" / "acme-linkedin-agent" / "reference" / "method.md").read_text()

    # Removing a linked pack leaves the working copy alone.
    ours.remove_pack("acme-agents")
    assert (tmp_path / "acme-agents" / "agent-pack.yaml").exists()
    assert "acme-linkedin-agent" not in {a["name"] for a in ours.list_agents()}


def test_name_clashes_are_reported_not_fatal(tmp_path, settings):
    pack = tmp_path / "clash"
    (pack / "skills").mkdir(parents=True)
    (pack / "agent-pack.yaml").write_text("name: clash\ntitle: Clash\n")
    shutil.copytree(SKILLS / "blog-agent", pack / "skills" / "blog-agent")
    (pack / "skills" / "broken").mkdir()
    (pack / "skills" / "broken" / "SKILL.md").write_text("---\nname: wrong\nagent:\n  stages: [x]\n---\n")
    svc = AgentService(settings)
    svc.add_pack(str(pack))
    problems = "\n".join(svc.list_packs()["problems"])
    assert "blog-agent" in problems and "broken" in problems
    assert {a["name"]: a for a in svc.list_agents()}["blog-agent"]["source"] == "local"
    with pytest.raises(ServiceError):
        svc.install_agent("clash", "blog-agent", {"SKILL.md": SKILL_MD.replace("acme-linkedin-agent", "blog-agent")})
    with pytest.raises(ServiceError):
        svc.install_agent("nowhere", "acme-linkedin-agent", FILES)


def test_add_pack_errors(settings, tmp_path):
    svc = AgentService(settings)
    with pytest.raises(ServiceError, match="agent-pack.yaml"):
        svc.add_pack(str(tmp_path))
    with pytest.raises(ServiceError):
        svc.add_pack("not a url or folder")
    with pytest.raises(ServiceError, match="git clone failed"):
        svc.add_pack(f"file://{tmp_path}/missing.git")


def test_dashboard_reads_and_edits_pack_agents(tmp_path, settings):
    svc = AgentService(settings)
    svc.new_pack(str(tmp_path / "acme-agents"), "acme-agents")
    svc.install_agent("acme-agents", "acme-linkedin-agent", FILES)
    api = Api(settings)
    skill = next(s for s in api.list_skills()["skills"] if s["name"] == "acme-linkedin-agent")
    assert skill["source"] == "acme-agents" and skill["file"] == "@acme-agents/acme-linkedin-agent/SKILL.md"
    stage_file = skill["stages"][0]["file"]
    content = api.read_skill_file(stage_file)["content"].replace("Goal:", "Goal (edited):")
    api.write_skill_file(stage_file, content)
    assert "Goal (edited)" in (tmp_path / "acme-agents" / "skills" / "acme-linkedin-agent" / "stages" / "01-angle.md").read_text()
    with pytest.raises(ApiError):
        api.read_skill_file("@acme-agents/../../etc/passwd")
    created = api.create_agent("acme-newsletter", "Newsletter", "Monthly newsletter.", "acme-agents")
    assert created["skill"]["source"] == "acme-agents"
    assert (tmp_path / "acme-agents" / "skills" / "acme-newsletter" / "SKILL.md").exists()
