from pathlib import Path

import pytest

from business_agents.integrations.base import extract_json_block
from business_agents.skills import discover_agents, load_skill

SKILLS = Path(__file__).resolve().parents[1] / "skills"


def test_discovers_blog_and_event_agents():
    agents = discover_agents(SKILLS)
    assert {"blog-agent", "event-agent"} <= set(agents)
    assert "business-orchestrator" not in agents


@pytest.mark.parametrize("folder", sorted(p.name for p in SKILLS.iterdir() if (p / "SKILL.md").exists()))
def test_every_skill_loads(folder):
    skill = load_skill(SKILLS / folder)
    assert skill.description, "skills need a description so Claude knows when to use them"


def test_blog_stage_order():
    blog = discover_agents(SKILLS)["blog-agent"]
    assert [s.name for s in blog.stages] == ["clarity", "outline", "draft", "edit", "seo", "media", "publish", "promote"]
    assert all(s.instructions for s in blog.stages)


def test_extract_json_block_takes_last_valid_object():
    md = 'x\n```json\n{"a": 1}\n```\ny\n```json\n{"b": 2}\n```\n```json\nnot json\n```'
    assert extract_json_block(md) == {"b": 2}
    assert extract_json_block("no json here") is None
