from pathlib import Path

import pytest

from keel.integrations.base import extract_json_block
from keel.skills import discover_agents, load_skill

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


def test_every_agent_has_a_guide():
    from keel.skills import discover_agents

    for name, agent in discover_agents(SKILLS).items():
        assert not agent.guide["generated"], f"{name} has no agent.guide in SKILL.md"
        assert agent.guide["summary"] and len(agent.guide["prompts"]) >= 2, name


def test_guide_falls_back_to_description():
    from keel.skills import read_guide

    g = read_guide({"description": "Writes newsletters. Use when someone wants one."}, "Newsletter Agent")
    assert g["generated"] and g["summary"] == "Writes newsletters." and "Newsletter Agent" in g["prompts"][0]


def test_codex_snippet_is_valid_toml(settings):
    import tomllib

    from keel import desktop

    config = tomllib.loads(desktop.codex_snippet(settings))
    entry = config["mcp_servers"]["keel"]
    assert entry["args"] == ["-m", "keel.mcp_server"] and entry["env"]["KEEL_SKILLS_DIR"]


def test_clarity_agent_starts_with_an_open_focus_question():
    clarity = load_skill(SKILLS / "clarity-agent")
    assert [s.name for s in clarity.stages] == ["focus", "deep-dive", "insights", "clarity-report"]
    focus = clarity.stage("focus").instructions
    for area in ["What to sell", "Your offer", "Getting known", "Getting customers", "Systems and time", "Not sure"]:
        assert area in focus
    deep = clarity.stage("deep-dive").instructions
    assert all(f"## {n}." in deep for n in range(1, 6))
    assert "agent-builder" in clarity.stage("insights").instructions
