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


@dataclass
class AgentSkill:
    name: str
    title: str
    description: str
    instructions: str
    path: Path
    stages: list[Stage] = field(default_factory=list)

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

    return AgentSkill(
        name=meta["name"],
        title=agent_meta.get("title", meta["name"]),
        description=meta.get("description", ""),
        instructions=body,
        path=path,
        stages=stages,
    )


def discover_agents(skills_dir: Path) -> dict[str, AgentSkill]:
    """Every skill folder whose SKILL.md declares an ``agent:`` block (folders starting with _ are skipped)."""
    agents: dict[str, AgentSkill] = {}
    for skill_md in sorted(Path(skills_dir).glob("*/SKILL.md")):
        folder = skill_md.parent
        if folder.name.startswith("_"):
            continue
        meta, _ = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
        if meta.get("agent"):
            agents[folder.name] = load_skill(folder)
    return agents


def load_orchestrator_instructions(skills_dir: Path) -> str:
    _, body = parse_frontmatter((Path(skills_dir) / "business-orchestrator" / "SKILL.md").read_text(encoding="utf-8"))
    return body
