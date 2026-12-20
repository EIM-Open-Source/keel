"""Load Claude skills (SKILL.md + stages/*.md) so Python can run them as agents.

The markdown in ``skills/`` is the single source of truth: the same files are used by
Claude Code / Claude.ai as skills and by this package as staged agent pipelines.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split a markdown document into (frontmatter dict, body)."""
    if not text.startswith("---"):
        return {}, text
    _, raw, body = text.split("---", 2)
    return yaml.safe_load(raw) or {}, body.strip()


@dataclass
class Stage:
    name: str
    title: str
    instructions: str
    output: str
    checkpoint: bool = True
    index: int = 0


SHARED_SCOPE = "business"
LESSONS = {
    "collection": "lessons",
    "description": "The owner's preferences and corrections that apply to future work "
    "(tone, words to avoid, formats they like). Save one when feedback would help next time.",
    "key": None,
    "shared": False,
}


@dataclass
class MemoryCollection:
    """One kind of thing an agent remembers between runs (declared under agent.memory)."""

    collection: str
    description: str
    key: str | None = None  # name of the identifying field, e.g. "slug"; same key = replace
    shared: bool = False  # True: stored for the whole business, every agent reads it

    def scope(self, agent: str) -> str:
        return SHARED_SCOPE if self.shared else agent

    def as_dict(self) -> dict:
        return {"collection": self.collection, "description": self.description, "key": self.key, "shared": self.shared}


@dataclass
class AgentSkill:
    name: str
    title: str
    description: str
    instructions: str
    path: Path
    stages: list[Stage] = field(default_factory=list)
    memory: list[MemoryCollection] = field(default_factory=list)
    source: str = "local"  # "local", or the name of the agent pack it came from
    guide: dict = field(default_factory=dict)  # how to talk to it (see read_guide)
    tools: list[str] = field(default_factory=list)  # Keel tools it uses (agent.tools in SKILL.md)

    def memory_collection(self, name: str) -> MemoryCollection | None:
        return next((m for m in self.memory if m.collection == name), None)

    def stage(self, name: str) -> Stage:
        for s in self.stages:
            if s.name == name:
                return s
        raise KeyError(f"{self.name} has no stage {name!r}; stages: {[s.name for s in self.stages]}")


def load_skill(path: Path) -> AgentSkill:
    """Load one skill folder. Stages come from ``agent.stages`` in SKILL.md frontmatter."""
    path = Path(path)
    meta, body = parse_frontmatter((path / "SKILL.md").read_text(encoding="utf-8"))
    if meta.get("name") != path.name:
        raise ValueError(f"{path}/SKILL.md: frontmatter name {meta.get('name')!r} must match folder name")

    stage_files: dict[str, Path] = {}
    for f in sorted((path / "stages").glob("*.md")):
        stage_meta, _ = parse_frontmatter(f.read_text(encoding="utf-8"))
        stage_files[stage_meta.get("name", f.stem)] = f

    agent_meta = meta.get("agent") or {}
    stages = []
    for i, stage_name in enumerate(agent_meta.get("stages", []), start=1):
        if stage_name not in stage_files:
            raise ValueError(f"{path.name}: stage {stage_name!r} listed in SKILL.md but no stages/*.md has that name")
        s_meta, s_body = parse_frontmatter(stage_files[stage_name].read_text(encoding="utf-8"))
        stages.append(
            Stage(
                name=stage_name,
                title=s_meta.get("title", stage_name),
                instructions=s_body,
                output=s_meta.get("output", f"{i:02d}-{stage_name}.md"),
                checkpoint=bool(s_meta.get("checkpoint", True)),
                index=i,
            )
        )

    memory = [MemoryCollection(**LESSONS)]
    for entry in agent_meta.get("memory") or []:
        if not isinstance(entry, dict) or not entry.get("collection") or not entry.get("description"):
            raise ValueError(f"{path.name}: each agent.memory entry needs 'collection' and 'description'")
        if entry["collection"] == "lessons":
            continue  # every agent has lessons already
        memory.append(MemoryCollection(
            collection=str(entry["collection"]), description=str(entry["description"]),
            key=entry.get("key"), shared=bool(entry.get("shared", False)),
        ))

    tools = agent_meta.get("tools") or []
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        raise ValueError(f"{path.name}: agent.tools is a list of tool names, e.g. [fetch-page, search-workspace]")

    title = agent_meta.get("title", meta["name"])
    return AgentSkill(
        name=meta["name"],
        title=title,
        description=meta.get("description", ""),
        instructions=body,
        path=path,
        stages=stages,
        memory=memory,
        guide=read_guide(meta, title),
        tools=[str(t) for t in tools],
    )


def read_guide(meta: dict, title: str) -> dict:
    """The "how to talk to this agent" card, from ``agent.guide`` (or top-level ``guide``) in SKILL.md.

    Every field is optional; agents without a guide get one built from their description, so
    agents from any pack still show something useful.
    """
    raw = (meta.get("agent") or {}).get("guide") or meta.get("guide") or {}
    if not isinstance(raw, dict):
        raw = {}
    description = str(meta.get("description", ""))
    summary = str(raw.get("summary") or description.split(". Use when")[0].split(". ")[0].rstrip(".") + ".")
    as_list = lambda v: [str(x) for x in v] if isinstance(v, list) else ([str(v)] if v else [])
    prompts = as_list(raw.get("prompts")) or [f"Use my {title} to help me with …"]
    return {
        "summary": summary,
        "when": str(raw.get("when", "")),
        "bring": as_list(raw.get("bring")),
        "prompts": prompts,
        "time": str(raw.get("time", "")),
        "generated": not raw,
    }


SkillSources = Path | str | list[tuple[str, Path]]


def _sources(skills: SkillSources) -> list[tuple[str, Path]]:
    return [("local", Path(skills))] if isinstance(skills, (str, Path)) else list(skills)


def discover_agents(skills: SkillSources, conflicts: list[str] | None = None) -> dict[str, AgentSkill]:
    """Every skill folder whose SKILL.md declares an ``agent:`` block (folders starting with _ are skipped).

    ``skills`` is one folder, or ``[(source, folder), ...]`` (local skills first, then each agent
    pack). An agent name already taken by an earlier source is skipped and noted in ``conflicts``.
    """
    agents: dict[str, AgentSkill] = {}
    for source, skills_dir in _sources(skills):
        for skill_md in sorted(Path(skills_dir).glob("*/SKILL.md")):
            folder = skill_md.parent
            if folder.name.startswith("_"):
                continue
            meta, _ = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
            if not meta.get("agent"):
                continue
            if folder.name in agents:
                if conflicts is not None:
                    conflicts.append(f"{source}: agent {folder.name!r} skipped — the name is already used by {agents[folder.name].source}")
                continue
            try:
                skill = load_skill(folder)
            except ValueError as exc:
                if source == "local":
                    raise
                if conflicts is not None:  # a broken pack agent must not take everything down
                    conflicts.append(f"{source}: {exc}")
                continue
            skill.source = source
            agents[folder.name] = skill
    return agents


def load_orchestrator_instructions(skills: SkillSources) -> str:
    _, body = parse_frontmatter((_sources(skills)[0][1] / "business-orchestrator" / "SKILL.md").read_text(encoding="utf-8"))
    return body
