"""Command line: `keel list | run | runs | chat | ui | mcp | install-desktop | ...`."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

from .config import Settings
from .integrations.base import DryRunPublisher
from .integrations.luma import LumaPublisher
from .review import AutoApprove, ConsoleReviewer
from .skills import discover_agents
from .workspace import RunWorkspace


def cmd_list(settings: Settings, _args) -> int:
    for agent in discover_agents(settings.skill_sources()).values():
        source = "" if agent.source == "local" else f"  [pack: {agent.source}]"
        print(f"{agent.name:<16} {agent.title}{source}")
        print(f"{'':<16} stages: {' → '.join(s.name for s in agent.stages)}")
    return 0


def cmd_run(settings: Settings, args) -> int:
    from .llm import ClaudeLLM
    from .pipeline import AgentRunner

    agents = discover_agents(settings.skill_sources())
    if args.agent not in agents:
        print(f"Unknown agent {args.agent!r}. Available: {', '.join(agents)}", file=sys.stderr)
        return 2
    agent = agents[args.agent]

    store = settings.store()
    if args.resume:
        try:
            ws = RunWorkspace(store, args.resume)
        except KeyError:
            print(f"No run #{args.resume}. See: keel runs", file=sys.stderr)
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
        print(f"Resume with: keel run {agent.name} --resume {ws.run_id}")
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


def cmd_mcp(settings: Settings, args) -> int:
    from .mcp_server import build_server, start_logging

    start_logging(settings, "mcp")
    if args.http:
        import sys

        from . import paths
        from .mcp_server import run_http

        public = (args.public_url or paths.public_url()).rstrip("/")
        if public:
            print(f"Remote connector: {public}/mcp (OAuth; serving on 127.0.0.1:{args.port} behind your HTTPS proxy)",
                  file=sys.stderr)
        else:
            print(f"MCP server on http://127.0.0.1:{args.port}/mcp (this computer only; Ctrl-C to stop)", file=sys.stderr)
        run_http(settings, args.port, public)
    else:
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
    print("   Quit and reopen Claude Desktop, then look for 'keel' in the tools (🔨) / '+' menu.")
    return 0


def cmd_db(settings: Settings, _args) -> int:
    store = settings.store()
    safe_url = store.engine.url.render_as_string(hide_password=True)
    print(f"Database: {store.backend}  ({safe_url})")
    print(f"Runs: {len(store.list_runs(limit=100000))}")
    return 0


def cmd_share(settings: Settings, args) -> int:
    from . import logs
    from .share import share

    logs.install(settings, "mcp")
    return share(settings, tunnel=args.tunnel, port=args.port, url=args.url)


def cmd_connector(settings: Settings, args) -> int:
    from . import oauth, paths

    try:
        if args.connector_cmd == "list":
            url = paths.public_url() or (paths.share_info() or {}).get("url", "")
            print(f"Remote connector: {url + '/mcp' if url else 'off (run keel share, or use a cloud server)'}")
            pending = oauth.pending(settings)
            if pending:
                print("\nWaiting for approval:")
                for p in pending:
                    print(f"  {p['code']}  {p['client']}  (returns to {p['redirect_host']})")
            apps = oauth.connected(settings)
            print("\nConnected apps:" if apps else "\nNo connected apps.")
            for a in apps:
                print(f"  {a['name']:<28} last used {a['last_used_at'] or 'never':<26} id {a['client_id']}")
        elif args.connector_cmd in ("approve", "deny"):
            r = oauth.decide(settings, args.code, args.connector_cmd == "approve", caller="cli")
            print(f"✅ {r['client']} {r['status']}.")
        elif args.connector_cmd == "revoke":
            match = [a for a in oauth.connected(settings) if args.app in (a["client_id"], a["name"])]
            if len(match) != 1:
                raise ValueError(f"{'No' if not match else 'More than one'} connected app matches {args.app!r}; "
                                 "use the id from `keel connector list`.")
            r = oauth.revoke(settings, match[0]["client_id"], caller="cli")
            print(f"✅ {r['name']} disconnected.")
    except ValueError as exc:
        print(f"❌ {exc}")
        return 1
    return 0


def cmd_extensions(settings: Settings, _args) -> int:
    from . import __version__, extensions

    info = extensions.info()
    print(f"{info['branding']['app_name']} (Keel {__version__})")
    if not info["extensions"]:
        print("No extensions installed.")
    for e in info["extensions"]:
        status = f"❌ {e['error']}" if e["error"] else "✅"
        print(f"  {status} {e['name']} {e['version']}  {e['title']}")
        for problem in e["errors"]:
            print(f"     ⚠ {problem}")
        for page in e["pages"]:
            print(f"     page: {page['title']} (#/ext/{e['name']}/{page['id']})")
    for source, path in extensions.skill_dirs(settings) + extensions.tool_dirs(settings):
        print(f"  {source}: {path}")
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


def cmd_pack(settings: Settings, args) -> int:
    from .service import AgentService, ServiceError

    svc = AgentService(settings, source="cli")
    try:
        if args.pack_cmd == "list":
            info = svc.list_packs()
            print(f"Packs folder: {info['packs_dir']}")
            for p in info["packs"]:
                git = p["git"] or {}
                where = git.get("remote") or ("linked folder" if p["linked"] else "local folder")
                changes = f", {git['changed_files']} unsynced change(s)" if git.get("changed_files") else ""
                print(f"  {p['name']:<20} {p['title']} — {len(p['agents'])} agent(s) — {where}{changes}")
                for a in p["agents"]:
                    print(f"      · {a}")
            if not info["packs"]:
                print("  (none) — add one with: keel pack add <git-url-or-folder>")
            for problem in info["problems"]:
                print(f"  ⚠️ {problem}")
        elif args.pack_cmd == "add":
            r = svc.add_pack(args.source)
            print(f"✅ Added {r['added']['title']} ({r['added']['name']}): {', '.join(r['added']['agents']) or 'no agents yet'}")
            for problem in r["problems"]:
                print(f"⚠️ {problem}")
        elif args.pack_cmd == "update":
            names = args.names or [p["name"] for p in svc.list_packs()["packs"] if (p["git"] or {}).get("remote")]
            for name in names:
                print(f"{name}: {svc.update_pack(name)['git']}")
        elif args.pack_cmd == "remove":
            print(svc.remove_pack(args.name, args.force)["detail"])
        elif args.pack_cmd == "sync":
            print(svc.sync_pack(args.name, args.message)["detail"])
        elif args.pack_cmd == "new":
            r = svc.new_pack(args.path, args.name, args.title, args.description, args.author, args.license)
            print(f"✅ Created {r['added']['path']} and installed it as pack {args.name!r}.")
            print("   Next: create a (private) repo, then: git -C <folder> remote add origin <url> && keel pack sync "
                  f"{args.name}")
    except ServiceError as exc:
        print(f"❌ {exc}")
        return 1
    return 0


def _parse_inputs(raw: str | None, pairs: list[str]) -> dict:
    inputs = json.loads(raw) if raw else {}
    for pair in pairs:
        key, _, value = pair.partition("=")
        try:
            inputs[key] = json.loads(value)  # numbers, true/false, lists, objects
        except json.JSONDecodeError:
            inputs[key] = value
    return inputs


def new_tool(settings: Settings, name: str, destination: str = "local", http: bool = False) -> Path:
    """Copy templates/tool into a tools folder as a starting point."""
    from . import paths
    from .service import AgentService, ServiceError
    from .tools import NAME_RE

    if not NAME_RE.match(name):
        raise ServiceError("Tool names are lowercase words with hyphens, e.g. acme-crm-lookup")
    svc = AgentService(settings, source="cli")
    dest = next((d for d in svc.tool_destinations() if d["id"] == destination), None)
    if dest is None:
        raise ServiceError(f"Unknown destination {destination!r}: use local or a pack name")
    if name in svc.tools():
        raise ServiceError(f"A tool named {name} already exists")
    template = next(t for t in (paths.home() / "templates" / "tool", paths.resources_dir() / "templates" / "tool") if t.is_dir())
    target = Path(dest["path"]) / name
    target.mkdir(parents=True)
    text = (template / "TOOL.md").read_text(encoding="utf-8")
    text = text.replace("name: my-tool", f"name: {name}").replace("title: My tool", f"title: {name.replace('-', ' ').capitalize()}")
    if http:  # swap the command for the commented http example
        text = text.replace('command: ["{python}", "tool.py"]', "# command: [\"{python}\", \"tool.py\"]")
        text = re.sub(r"# http:\n((?:#   .*\n)+)", lambda m: "http:\n" + m.group(1).replace("#   ", "  "), text)
        text = text.replace("secrets: []", "secrets: [EXAMPLE_API_KEY]")
        text = re.sub(r"inputs:\n.*?\n---", "inputs:\n  email:\n    type: string\n    description: The customer's email\n"
                      "    required: true\n---", text, count=1, flags=re.S)
    else:
        shutil.copy2(template / "tool.py", target / "tool.py")
    (target / "TOOL.md").write_text(text, encoding="utf-8")
    return target


LEVEL_COLORS = {"debug": "\033[2m", "info": "", "warning": "\033[33m", "error": "\033[31m", "critical": "\033[1;31m"}


def _log_line(r: dict, color: bool) -> str:
    where = " ".join(x for x in (r.get("agent") or "", f"#{r['run_id']}" if r.get("run_id") else "", r.get("tool") or "") if x)
    text = (f"{r['ts'][:23].replace('T', ' ')}  {r['level'].upper():<8} {r['component']}/{r['event']}"
            + (f"  [{where}]" if where else "") + f"  {r.get('message') or ''}"
            + (f"  ({r['duration_ms']} ms)" if r.get("duration_ms") is not None else "")
            + ("  (archived)" if r.get("archived") else "") + f"  · #{r['id']}")
    code = LEVEL_COLORS.get(r["level"], "") if color else ""
    return f"{code}{text}\033[0m" if code else text


def _log_filters(args) -> dict:
    from . import logs

    return logs.build_filters(q=" ".join(getattr(args, "words", None) or []), level=args.level, component=args.component,
                              agent=args.agent, tool=args.tool, run_id=args.run, event=getattr(args, "event", None),
                              since=args.since, until=getattr(args, "until", None), folder=getattr(args, "folder", None))


def cmd_logs(settings: Settings, args) -> int:
    """Search, follow, summarise, export, prune and back up the system log."""
    import time

    from . import logs

    store = settings.store()
    color = sys.stdout.isatty() and not getattr(args, "json", False)
    try:
        if args.logs_cmd in ("search", "tail"):
            filters = _log_filters(args)
            if args.logs_cmd == "search":
                rows, total = store.search_logs(limit=args.limit, **filters)
                archived = logs.search_archives(settings, filters, limit=args.limit) if args.archived else []
                rows = list(reversed(rows))  # oldest first, like a log file
                if args.json:
                    print(json.dumps({"total": total, "lines": rows, "archived": archived}, indent=2, default=str))
                    return 0
                for r in reversed(archived):
                    print(_log_line(r, color))
                for r in rows:
                    print(_log_line(r, color))
                print(f"\n{len(rows)} of {total} matching lines" + (f" (+{len(archived)} archived)" if archived else "")
                      + (" — use --limit for more" if total > len(rows) else ""), file=sys.stderr)
                return 0
            rows, _ = store.search_logs(limit=args.lines, **filters)
            for r in reversed(rows):
                print(_log_line(r, color), flush=True)
            if not args.follow:
                return 0
            last = rows[0]["id"] if rows else 0
            try:
                while True:
                    time.sleep(1)
                    for r in store.logs_after(last, **{k: v for k, v in filters.items() if k != "until"}):
                        print(_log_line(r, color), flush=True)
                        last = r["id"]
            except KeyboardInterrupt:
                return 0
        if args.logs_cmd == "show":
            r = store.get_log(args.id)
            print(_log_line(r, color))
            for key in ("process", "caller", "data"):
                if r.get(key):
                    value = r[key]
                    if key == "data":
                        value = json.dumps(json.loads(value), indent=2, ensure_ascii=False)
                    print(f"\n{key}: {value}")
            if r.get("trace"):
                print("\n" + r["trace"])
            return 0
        if args.logs_cmd == "stats":
            st = store.log_stats(since=logs.parse_when(args.since))
            info = logs.maintenance_info(settings)
            if args.json:
                print(json.dumps({**st, "maintenance": info}, indent=2, default=str))
                return 0
            print(f"Since {args.since}:  " + (", ".join(f"{r['n']} {r['level']}" for r in st["by_level"]) or "nothing logged"))
            print("By component: " + ", ".join(f"{r['component']} {r['n']}" for r in st["by_component"]))
            if st["by_agent"]:
                print("By agent:     " + ", ".join(f"{r['agent']} {r['n']}" for r in st["by_agent"]))
            if st["top_problems"]:
                print("\nMost frequent warnings and errors:")
                for r in st["top_problems"]:
                    print(f"  {r['n']:>5}×  {r['level']:<8} {r['component']}/{r['event']}  {r['message'][:100]}")
            print(f"\nIn the database: {st['total_stored']} lines since {st['oldest'] or '-'}")
            print(f"Kept {info['retention_days'] or 'forever'} days, then archived (archives kept "
                  f"{info['archive_days'] or 'forever'} days) in {info['logs_dir']}/archive")
            print(f"Archives: {len(info['archives'])}   Backups: {len(info['backups'])} in {info['backup_dir']}"
                  f"   Last prune: {info['last_prune'] or 'never'}")
            return 0
        if args.logs_cmd == "export":
            rows = logs.collect(settings, _log_filters(args), limit=args.limit, archived=args.archived)
            text = logs.export_text(rows, args.format)
            if args.out:
                Path(args.out).write_text(text, encoding="utf-8")
                print(f"Wrote {len(rows)} lines to {args.out}", file=sys.stderr)
            else:
                sys.stdout.write(text)
            return 0
        if args.logs_cmd == "folders":
            folders = logs.folders_info(settings)
            if args.json:
                print(json.dumps(folders, indent=2))
                return 0
            print(f"{settings.logs_dir}/")
            for f in folders:
                kept = f"{f['retention_days']} days" if f["retention_days"] else "forever"
                size = f"{(f['bytes'] + f['archive_bytes']) // 1024 + 1} KB" if f["days"] or f["archives"] else "empty"
                span = f"{f['oldest']} … {f['newest']}" if f["days"] else "-"
                print(f"  {f['folder'] + '/':<28} {len(f['days']):>4} days  {span:<25} "
                      f"{len(f['archives']):>3} archived months  {size:>8}  kept {kept}")
            print("\nAbout the folders:")
            for name, about in logs.FOLDERS.items():
                print(f"  {name + '/':<14} {about}")
            return 0
        if args.logs_cmd == "zip":
            data, name = logs.folder_zip(settings, args.folder_path, since=logs.parse_when(args.since),
                                         until=logs.parse_when(args.until), include_archives=not args.no_archives)
            out = Path(args.out or name)
            out.write_bytes(data)
            print(f"Wrote {out} ({len(data) // 1024 + 1} KB)")
            return 0
        if args.logs_cmd == "prune":
            result = logs.prune(settings, retention_days=args.days)
            if result["skipped"]:
                print(f"Skipped: {result['skipped']}")
                return 1
            print(f"Archived {result['archived']} lines past retention"
                  + (f" into archive/{', archive/'.join(result['files'])}" if result["files"] else "")
                  + (f"; removed {result['deleted_day_files']} daily files" if result["deleted_day_files"] else ""))
            if result["deleted_archives"]:
                print(f"Deleted archives older than {result['archive_days']} days: {', '.join(result['deleted_archives'])}")
            return 0
        if args.logs_cmd == "backup":
            info = logs.backup(settings, Path(args.to).expanduser() if args.to else None)
            print(f"Backed up {info['database_lines']} database lines and {info['files']} log files to {info['path']} "
                  f"({info['bytes'] // 1024 + 1} KB)")
            if info["removed_old_backups"]:
                print(f"Removed older backups: {', '.join(info['removed_old_backups'])}")
            return 0
    except (KeyError, ValueError) as exc:
        print(f"error: {exc.args[0] if exc.args else exc}", file=sys.stderr)
        return 2
    return 1


def cmd_tool(settings: Settings, args) -> int:
    import getpass

    from . import tools as tools_mod
    from .service import AgentService, ServiceError

    svc = AgentService(settings, source="cli")
    try:
        if args.tool_cmd == "list":
            info = svc.list_tools()
            print(f"Tools folder: {info['tools_dir']}   Files for tools: {info['files_dir']}")
            for t in info["tools"]:
                missing = [n for n, ok in t["secrets_set"].items() if not ok]
                flags = f"  [{t['source']}]" if t["source"] != "local" else ""
                flags += f"  needs {', '.join(missing)}" if missing else ""
                print(f"  {t['name']:<20} {t['effects']:<9} {t['title']}{flags}")
            for problem in info["problems"]:
                print(f"  ⚠️ {problem}")
        elif args.tool_cmd == "show":
            t = svc.get_tool(args.name)
            print(f"{t['title']} ({t['name']}) — {t['kind']}, effects: {t['effects']}, from {t['source']}\n{t['description']}\n")
            for i in t["inputs"]:
                print(f"  {i['name']:<16} {i['type']:<8} {'required' if i['required'] else 'optional'}  {i['description']}")
            for name, ok in t["secrets_set"].items():
                print(f"  secret {name}: {'set' if ok else 'NOT SET — keel tool secret ' + name}")
            print(f"\n{t['usage']}\n\nFolder: {t['path']}")
            for problem in t["problems"]:
                print(f"⚠️ {problem}")
        elif args.tool_cmd == "run":
            result = svc.run_tool(args.name, _parse_inputs(args.input, args.pairs), args.confirm)
            print(json.dumps(result["output"], indent=2, ensure_ascii=False, default=str))
            print(f"({result['duration_ms']} ms)", file=sys.stderr)
        elif args.tool_cmd == "check":
            problems: list[str] = []
            tools = svc.tools(problems)
            names = args.names or list(tools)
            for name in names:
                if name not in tools:
                    problems.append(f"{name}: not found")
                    continue
                found = tools_mod.check_tool(tools[name].path)
                problems += found
                print(f"{'✅' if not found else '❌'} {name}")
            for problem in problems:
                print(f"  ⚠️ {problem}")
            return 1 if problems else 0
        elif args.tool_cmd == "new":
            target = new_tool(settings, args.name, args.pack or "local", args.http)
            print(f"✅ Created {target}. Edit TOOL.md{'' if args.http else ' and tool.py'}, then: keel tool check {args.name}")
        elif args.tool_cmd == "secret":
            value = "" if args.clear else getpass.getpass(f"Value for {args.name} (not shown): ")
            svc.set_secret(args.name, value)
            print(f"✅ {args.name} {'removed' if args.clear else 'saved'} in {tools_mod.secrets_file()}")
        elif args.tool_cmd == "runs":
            for r in svc.tool_runs(args.name):
                print(f"  {r['created_at']}  {'✅' if r['ok'] else '❌'} {r['tool']:<18} {r['caller']:<4} {r['duration_ms']:>6} ms  {r['summary'][:70]}")
    except (ServiceError, json.JSONDecodeError) as exc:
        print(f"❌ {exc}")
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="keel", description="Skill-driven AI agents for business work.")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List available agents").set_defaults(func=cmd_list)

    run = sub.add_parser("run", help="Run one specialist agent stage by stage")
    run.add_argument("agent", help="e.g. blog-agent, event-agent")
    run.add_argument("--brief", help="What you want, in plain language")
    run.add_argument("--brief-file", help="Read the brief from a file")
    run.add_argument("--title", help="Working title (used for the run folder name)")
    run.add_argument("--auto", action="store_true", help="Approve every stage without asking")
    run.add_argument("--resume", metavar="RUN_ID", type=int, help="Continue an earlier run (see: keel runs)")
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

    mcp = sub.add_parser("mcp", help="Run the MCP server on stdio (Claude Desktop starts this for you)")
    mcp.add_argument("--http", action="store_true", help="Serve over HTTP on 127.0.0.1 instead, for tools that connect to a URL")
    mcp.add_argument("--port", type=int, default=8766)
    mcp.add_argument("--public-url", default="", help="with --http: the HTTPS address in front of it (turns on OAuth "
                     "sign-in for remote apps; default KEEL_PUBLIC_URL)")
    mcp.set_defaults(func=cmd_mcp)

    inst = sub.add_parser("install-desktop", help="Add the MCP server to Claude Desktop's config")
    inst.add_argument("--print", action="store_true", help="Only print the config snippet")
    inst.set_defaults(func=cmd_install_desktop)

    sub.add_parser("db", help="Show which database is in use").set_defaults(func=cmd_db)

    sh = sub.add_parser("share", help="Put this computer's Keel on the internet as a remote connector (OAuth + tunnel)")
    sh.add_argument("--tunnel", choices=["auto", "tailscale", "cloudflare"], default="auto",
                    help="auto: Tailscale Funnel if installed, else a Cloudflare quick tunnel")
    sh.add_argument("--url", default="", help="your own HTTPS tunnel/proxy address forwarding to 127.0.0.1:<port>")
    sh.add_argument("--port", type=int, default=8766)
    sh.set_defaults(func=cmd_share)

    con = sub.add_parser("connector", help="Remote connector: approve sign-ins, list and disconnect apps")
    csub = con.add_subparsers(dest="connector_cmd", required=True)
    csub.add_parser("list", help="Sign-ins waiting for approval, and connected apps")
    c = csub.add_parser("approve", help="Approve a sign-in by the code on its sign-in page")
    c.add_argument("code")
    c = csub.add_parser("deny", help="Refuse a sign-in")
    c.add_argument("code")
    c = csub.add_parser("revoke", help="Disconnect an app (its tokens stop working at once)")
    c.add_argument("app", help="the app's name or id (keel connector list)")
    con.set_defaults(func=cmd_connector)
    sub.add_parser("extensions", help="Show installed extensions (packages that add to Keel)").set_defaults(func=cmd_extensions)
    p.add_argument("--version", action="version", version=f"keel {__import__('keel').__version__}")

    ui = sub.add_parser("ui", help="Open the local web UI to browse and edit agents")
    ui.add_argument("--port", type=int, default=8765)
    ui.add_argument("--no-browser", action="store_true", help="Don't open a browser tab")
    ui.set_defaults(func=cmd_ui)

    pack = sub.add_parser("pack", help="Agent packs: agents kept in their own (often private) git repositories")
    psub = pack.add_subparsers(dest="pack_cmd", required=True)
    psub.add_parser("list", help="Show installed packs and their agents")
    a = psub.add_parser("add", help="Install a pack from a git URL or a folder")
    a.add_argument("source", help="git URL (cloned with your git login) or a folder (linked)")
    u = psub.add_parser("update", help="git pull installed packs")
    u.add_argument("names", nargs="*", help="Pack names (default: all with a git remote)")
    r = psub.add_parser("remove", help="Uninstall a pack (a linked folder is only unlinked)")
    r.add_argument("name")
    r.add_argument("--force", action="store_true", help="Delete even with uncommitted changes")
    sy = psub.add_parser("sync", help="Commit, pull and push a pack's changes")
    sy.add_argument("name")
    sy.add_argument("-m", "--message", default="Update agents")
    n = psub.add_parser("new", help="Create a new pack repository and install it")
    n.add_argument("path", help="Folder to create, e.g. ~/Code/acme-agents")
    n.add_argument("--name", required=True, help="Pack name, e.g. acme-agents")
    n.add_argument("--title", default="")
    n.add_argument("--description", default="")
    n.add_argument("--author", default="")
    n.add_argument("--license", default="Proprietary")
    pack.set_defaults(func=cmd_pack)

    tool = sub.add_parser("tool", help="Tools: what agents can do (web pages, data, APIs, your own code)")
    tsub = tool.add_subparsers(dest="tool_cmd", required=True)
    tsub.add_parser("list", help="Show every tool, its effects and missing secrets")
    t = tsub.add_parser("show", help="Show one tool: inputs, secrets, how to use it")
    t.add_argument("name")
    t = tsub.add_parser("run", help="Run a tool: keel tool run fetch-page url=https://example.com")
    t.add_argument("name")
    t.add_argument("pairs", nargs="*", metavar="key=value", help="inputs (values may be JSON)")
    t.add_argument("--input", help="all inputs as a JSON object")
    t.add_argument("--confirm", action="store_true", help="allow a tool that sends something outside Keel")
    t = tsub.add_parser("check", help="Check tools for mistakes (all, or the ones named)")
    t.add_argument("names", nargs="*")
    t = tsub.add_parser("new", help="Start a new tool from the template")
    t.add_argument("name", help="e.g. acme-crm-lookup")
    t.add_argument("--pack", help="create it in this pack instead of your own tools")
    t.add_argument("--http", action="store_true", help="a web API call with no code")
    t = tsub.add_parser("secret", help="Set a secret a tool needs (asked for without showing it)")
    t.add_argument("name", help="e.g. SLACK_WEBHOOK_URL")
    t.add_argument("--clear", action="store_true", help="remove it")
    t = tsub.add_parser("runs", help="Recent tool runs")
    t.add_argument("name", nargs="?")
    tool.set_defaults(func=cmd_tool)

    lg = sub.add_parser("logs", help="The system log: search, follow, summarise, export, prune, back up")
    lsub = lg.add_subparsers(dest="logs_cmd", required=True)

    def filters(sp, words: bool = True):
        if words:
            sp.add_argument("words", nargs="*", help='words that must all appear; "a phrase"; -word excludes')
        sp.add_argument("--level", help="at least this level: debug, info, warning, error, critical")
        sp.add_argument("--component", help="agent, orchestrator, handoff, memory, tool, pack, mcp, web, cli, llm, system")
        sp.add_argument("--agent")
        sp.add_argument("--tool")
        sp.add_argument("--run", type=int, help="run id")
        sp.add_argument("--event", help="e.g. tool_failed")
        sp.add_argument("--folder", help="what one log folder holds: agents/blog-agent, tools/csv-query, errors, system, ...")
        sp.add_argument("--since", help="30m, 24h, 7d, or a date like 2026-12-01")
        sp.add_argument("--until")

    t = lsub.add_parser("search", help="Search log lines (newest last)")
    filters(t)
    t.add_argument("--limit", type=int, default=50)
    t.add_argument("--archived", action="store_true", help="also search the monthly archives")
    t.add_argument("--json", action="store_true")
    t = lsub.add_parser("tail", help="Show the latest lines; -f to keep following")
    filters(t)
    t.add_argument("-n", "--lines", type=int, default=30)
    t.add_argument("-f", "--follow", action="store_true")
    t = lsub.add_parser("show", help="One line in full, with details and traceback")
    t.add_argument("id", type=int)
    t = lsub.add_parser("stats", help="Summary: by level, component and agent; most frequent problems")
    t.add_argument("--since", default="7d")
    t.add_argument("--json", action="store_true")
    t = lsub.add_parser("export", help="Export matching lines as CSV or JSON lines (for reports)")
    filters(t)
    t.add_argument("--format", choices=["csv", "jsonl"], default="csv")
    t.add_argument("--out", help="file to write (default: print)")
    t.add_argument("--limit", type=int, default=100_000)
    t.add_argument("--archived", action="store_true", help="include the monthly archives")
    t = lsub.add_parser("folders", help="The log folders (one per agent and tool, ...), how much each holds and keeps")
    t.add_argument("--json", action="store_true")
    t = lsub.add_parser("zip", help="Zip one folder's daily files (and archives) for a period")
    t.add_argument("folder_path", metavar="folder", help="e.g. agents/blog-agent, tools, errors")
    t.add_argument("--since", help="30m, 24h, 7d, or a date")
    t.add_argument("--until")
    t.add_argument("--no-archives", action="store_true", help="only the daily files")
    t.add_argument("--out", help="zip file to write (default: a name with the folder and date)")
    t = lsub.add_parser("prune", help="Archive lines older than the retention period now")
    t.add_argument("--days", type=int, help="override KEEL_LOG_RETENTION_DAYS for this run")
    t = lsub.add_parser("backup", help="Zip every log line and the whole log folder tree")
    t.add_argument("--to", help="folder for the backup (default: KEEL_LOG_BACKUP_DIR or <home>/logs/backups)")
    lg.set_defaults(func=cmd_logs)

    pkg = sub.add_parser("package-skills", help="Zip each skill for upload to Claude Desktop / Claude.ai")
    pkg.add_argument("--out", default="dist/skills")
    pkg.set_defaults(func=cmd_package_skills)
    return p


def main(argv: list[str] | None = None) -> int:
    from . import logs

    args = build_parser().parse_args(argv)
    settings = Settings()
    logs.install(settings, "cli")
    command = " ".join(a for a in (argv if argv is not None else sys.argv[1:])[:3] if not a.startswith("-"))
    try:
        code = args.func(settings, args)
    except KeyboardInterrupt:
        raise
    except SystemExit:
        raise
    except Exception as exc:
        log_id = settings.log.exception("cli", "command_failed", exc, data={"command": command})
        print(f"error: {type(exc).__name__}: {exc}" + (f" (log #{log_id}: keel logs show {log_id})" if log_id else ""),
              file=sys.stderr)
        return 1
    if code:
        settings.log.warning("cli", "command_failed", f"keel {command} exited with {code}", data={"command": command})
    return code


if __name__ == "__main__":
    raise SystemExit(main())
