"""Command line: `business-agents list | run | chat | publish-event`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import Settings
from .integrations.base import DryRunPublisher
from .integrations.luma import LumaPublisher
from .review import AutoApprove, ConsoleReviewer
from .skills import discover_agents
from .workspace import RunWorkspace


def cmd_list(settings: Settings, _args) -> int:
    for agent in discover_agents(settings.skills_dir).values():
        print(f"{agent.name:<16} {agent.title}")
        print(f"{'':<16} stages: {' → '.join(s.name for s in agent.stages)}")
    return 0


def cmd_run(settings: Settings, args) -> int:
    from .llm import ClaudeLLM
    from .pipeline import AgentRunner

    agents = discover_agents(settings.skills_dir)
    if args.agent not in agents:
        print(f"Unknown agent {args.agent!r}. Available: {', '.join(agents)}", file=sys.stderr)
        return 2
    agent = agents[args.agent]

    if args.resume:
        ws = RunWorkspace(Path(args.resume))
    else:
        brief = Path(args.brief_file).read_text(encoding="utf-8") if args.brief_file else args.brief
        if not brief:
            brief = input("Describe what you want (one paragraph is fine): ").strip()
        ws = RunWorkspace.create(settings.runs_dir, agent.name, args.title or brief[:60])
        ws.save_brief(brief)

    reviewer = AutoApprove() if args.auto else ConsoleReviewer()
    result = AgentRunner(agent, ClaudeLLM(settings), settings, reviewer).run(ws, start_at=args.from_stage, only=args.only)
    print("\n" + result.summary())
    if not result.finished:
        print(f"Resume with: business-agents run {agent.name} --resume {ws.path}")
    return 0


def cmd_chat(settings: Settings, _args) -> int:
    from .orchestrator import Orchestrator

    orch = Orchestrator(settings)
    print("Business orchestrator. Tell me what you want to get done (Ctrl-D to quit).")
    while True:
        try:
            text = input("\nyou › ").strip()
        except EOFError:
            print()
            return 0
        if text:
            print("\nagent › " + orch.send(text))


def cmd_publish_event(settings: Settings, args) -> int:
    listing_path = Path(args.run_dir) / "event-listing.json"
    if not listing_path.exists():
        print(f"No {listing_path}; run the event agent through its listing stage first.", file=sys.stderr)
        return 2
    listing = json.loads(listing_path.read_text(encoding="utf-8"))
    publisher = LumaPublisher() if args.platform == "luma" else DryRunPublisher()
    print(publisher.publish(listing))
    return 0


def cmd_ui(settings: Settings, args) -> int:
    from .web.server import serve

    serve(settings, port=args.port, open_browser=not args.no_browser)
    return 0


def cmd_package_skills(settings: Settings, args) -> int:
    from .web.server import package_skill_zip

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for skill_md in sorted(settings.skills_dir.glob("*/SKILL.md")):
        target = out / f"{skill_md.parent.name}.zip"
        target.write_bytes(package_skill_zip(skill_md.parent))
        print(f"✅ {target}")
    print("Upload these in Claude Desktop / Claude.ai under Settings → Capabilities → Skills.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="business-agents", description="Skill-driven AI agents for business work.")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List available agents").set_defaults(func=cmd_list)

    run = sub.add_parser("run", help="Run one specialist agent stage by stage")
    run.add_argument("agent", help="e.g. blog-agent, event-agent")
    run.add_argument("--brief", help="What you want, in plain language")
    run.add_argument("--brief-file", help="Read the brief from a file")
    run.add_argument("--title", help="Working title (used for the run folder name)")
    run.add_argument("--auto", action="store_true", help="Approve every stage without asking")
    run.add_argument("--resume", metavar="RUN_DIR", help="Continue an earlier run")
    run.add_argument("--from-stage", help="(Re)run from this stage onward")
    run.add_argument("--only", help="(Re)run just this one stage")
    run.set_defaults(func=cmd_run)

    sub.add_parser("chat", help="Talk to the top-level orchestrator").set_defaults(func=cmd_chat)

    pub = sub.add_parser("publish-event", help="Push an approved event listing to an event platform")
    pub.add_argument("run_dir")
    pub.add_argument("--platform", choices=["dry-run", "luma"], default="dry-run")
    pub.set_defaults(func=cmd_publish_event)
    ui = sub.add_parser("ui", help="Open the local web UI to browse and edit agents")
    ui.add_argument("--port", type=int, default=8765)
    ui.add_argument("--no-browser", action="store_true", help="Don't open a browser tab")
    ui.set_defaults(func=cmd_ui)

    pkg = sub.add_parser("package-skills", help="Zip each skill for upload to Claude Desktop / Claude.ai")
    pkg.add_argument("--out", default="dist/skills")
    pkg.set_defaults(func=cmd_package_skills)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(Settings(), args)


if __name__ == "__main__":
    raise SystemExit(main())
