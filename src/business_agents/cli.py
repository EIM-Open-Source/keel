"""Command line: `business-agents list | run | runs | chat | ui | mcp | install-desktop | ...`."""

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

    store = settings.store()
    if args.resume:
        try:
            ws = RunWorkspace(store, args.resume)
        except KeyError:
            print(f"No run #{args.resume}. See: business-agents runs", file=sys.stderr)
            return 2
    else:
        brief = Path(args.brief_file).read_text(encoding="utf-8") if args.brief_file else args.brief
        if not brief:
            brief = input("Describe what you want (one paragraph is fine): ").strip()
        ws = RunWorkspace.create(store, agent.name, args.title or brief[:60])
        ws.save_brief(brief)

    reviewer = AutoApprove() if args.auto else ConsoleReviewer()
    result = AgentRunner(agent, ClaudeLLM(settings), settings, reviewer).run(ws, start_at=args.from_stage, only=args.only)
    print("\n" + result.summary())
    if not result.finished:
        print(f"Resume with: business-agents run {agent.name} --resume {ws.run_id}")
    return 0


def cmd_runs(settings: Settings, args) -> int:
    from .service import AgentService

    runs = AgentService(settings, source="cli").list_runs(args.agent)
    if not runs:
        print("No runs yet.")
    for r in runs:
        print(f"#{r['run_id']:<5} {r['agent']:<14} {r['status']:<10} {len(r['approved_stages'])} approved  {r['title']}")
    return 0


def cmd_export(settings: Settings, args) -> int:
    from .service import AgentService, ServiceError

    try:
        print(AgentService(settings, source="cli").export_run(args.run_id, Path(args.out) if args.out else None)["exported_to"])
    except ServiceError as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


def cmd_mcp(settings: Settings, _args) -> int:
    from .mcp_server import build_server

    build_server(settings).run("stdio")
    return 0


def cmd_install_desktop(settings: Settings, args) -> int:
    from . import desktop

    if args.print:
        print(desktop.snippet(settings))
        return 0
    path, backup = desktop.install(settings)
    print(f"✅ Added '{desktop.SERVER_NAME}' to {path}")
    if backup:
        print(f"   Previous config backed up to {backup}")
    print("   Quit and reopen Claude Desktop, then look for 'business-agents' in the tools (🔨) / '+' menu.")
    return 0


def cmd_db(settings: Settings, _args) -> int:
    store = settings.store()
    safe_url = store.engine.url.render_as_string(hide_password=True)
    print(f"Database: {store.backend}  ({safe_url})")
    print(f"Runs: {len(store.list_runs(limit=100000))}")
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
    try:
        ws = RunWorkspace(settings.store(), args.run_id)
    except KeyError:
        print(f"No run #{args.run_id}", file=sys.stderr)
        return 2
    raw = ws.load("event-listing.json")
    if raw is None:
        print(f"Run #{args.run_id} has no event-listing.json yet; approve the event agent's listing stage first.", file=sys.stderr)
        return 2
    listing = json.loads(raw)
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
    run.add_argument("--resume", metavar="RUN_ID", type=int, help="Continue an earlier run (see: business-agents runs)")
    run.add_argument("--from-stage", help="(Re)run from this stage onward")
    run.add_argument("--only", help="(Re)run just this one stage")
    run.set_defaults(func=cmd_run)

    sub.add_parser("chat", help="Talk to the top-level orchestrator").set_defaults(func=cmd_chat)

    pub = sub.add_parser("publish-event", help="Push an approved event listing to an event platform")
    pub.add_argument("run_id", type=int)
    pub.add_argument("--platform", choices=["dry-run", "luma"], default="dry-run")
    pub.set_defaults(func=cmd_publish_event)
    runs = sub.add_parser("runs", help="List runs (from the database)")
    runs.add_argument("--agent")
    runs.set_defaults(func=cmd_runs)

    exp = sub.add_parser("export", help="Write a run's documents to a folder of markdown files")
    exp.add_argument("run_id", type=int)
    exp.add_argument("--out", help="Folder (default: ./runs)")
    exp.set_defaults(func=cmd_export)

    sub.add_parser("mcp", help="Run the MCP server on stdio (Claude Desktop starts this for you)").set_defaults(func=cmd_mcp)

    inst = sub.add_parser("install-desktop", help="Add the MCP server to Claude Desktop's config")
    inst.add_argument("--print", action="store_true", help="Only print the config snippet")
    inst.set_defaults(func=cmd_install_desktop)

    sub.add_parser("db", help="Show which database is in use").set_defaults(func=cmd_db)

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
