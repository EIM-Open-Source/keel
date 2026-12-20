"""Build the Claude Desktop extension: dist/keel-<version>.mcpb

    python packaging/build_mcpb.py            # stage + pack (needs Node for `npx @anthropic-ai/mcpb`)
    python packaging/build_mcpb.py --stage-only

The extension uses the MCPB "uv" server type: Claude Desktop installs the Python
dependencies itself, so the bundle is small and works on macOS, Windows and Linux without
the user installing Python.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
MCPB_CLI = "@anthropic-ai/mcpb@2.1.2"

# Only what the MCP server and dashboard need (no anthropic SDK: Claude Desktop does the writing).
RUNTIME_DEPS = ["mcp>=2.4,<3", "sqlalchemy>=2.0", "pyyaml>=6.0"]

TOOLS = [
    ("list_agents", "List the specialist agents and their stages"),
    ("get_agent", "Load an agent's full instructions"),
    ("get_orchestrator_guide", "How to route a goal to the right agents"),
    ("get_business_profile", "Read the business profile every agent uses"),
    ("save_business_profile", "Save the business profile after interviewing the owner"),
    ("start_run", "Start an agent run and get the first stage"),
    ("save_stage_output", "Save a stage's deliverable as a new version"),
    ("approve_stage", "Record approval and get the next stage"),
    ("request_revision", "Record feedback on a stage"),
    ("get_run", "Show a run's stages, status and documents"),
    ("list_runs", "List recent runs"),
    ("read_document", "Read a document (any version) from a run"),
    ("save_document", "Save an extra document in a run"),
    ("export_run", "Write a run's documents to markdown files"),
    ("open_dashboard", "Open the local dashboard in the browser"),
    ("get_status_board", "What's waiting for you, in progress, and handed off between agents"),
    ("list_handoffs", "List work agents have proposed for each other"),
    ("hand_off", "Propose work for another agent"),
    ("start_handoff", "Start a proposed hand-off as a run"),
    ("dismiss_handoff", "Drop a proposed hand-off"),
    ("remember", "Save something an agent should know in future runs"),
    ("recall", "Search agent and business memory"),
    ("forget", "Delete a memory entry"),
    ("search_logs", "Search the system log: runs, tools, hand-offs, errors"),
    ("get_log_stats", "Summarise warnings and errors for a period"),
    ("list_packs", "Installed agent packs and where new agents can go"),
    ("add_pack", "Install an agent pack from a git repository or folder"),
    ("update_pack", "Pull the latest version of an agent pack"),
    ("new_pack", "Create a new agent pack repository"),
    ("sync_pack", "Commit and push an agent pack's changes"),
    ("validate_agent", "Check a new agent's files"),
    ("install_agent", "Install a new agent locally or into a pack"),
    ("list_keel_tools", "Tools agents can use, with inputs and effects"),
    ("get_tool", "One tool in full, with recent runs"),
    ("run_tool", "Run a tool (external ones need the owner's OK)"),
    ("validate_tool", "Check a new tool's files"),
    ("install_tool", "Install a new tool locally or into a pack"),
]


def version() -> str:
    return re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)


def manifest(ver: str) -> dict:
    return {
        "manifest_version": "0.4",
        "name": "keel",
        "display_name": "Keel",
        "version": ver,
        "description": "Blogging and event-planning agents that work stage by stage with your approval.",
        "long_description": (
            "Specialist agents for small businesses, run by Claude on your computer:\n\n"
            "- **Blogging Agent**: topic, outline, draft, edit, SEO, images, publish package, promotion.\n"
            "- **Event Agent**: concept, logistics, agenda and speakers, listing, emails, promotion, publishing.\n"
            "- **Clarity Agent**: interviews the founder about what they do, what's stuck, outreach and the customer journey.\n"
            "- **Offer Agent**: turns that clarity into a priced, testable offer.\n"
            "- **Daily Check-in**: a 10-minute daily interview that turns what happened into posts and ideas.\n"
            "- **Agent Builder**: design and install your own agents, or bring in an agency's agents from their own git repository.\n"
            "- **Business Orchestrator**: describe a goal and Claude picks the right agents; a shared board "
            "shows what every agent is doing and what they handed off to each other.\n\n"
            "Every draft and approval is saved locally (SQLite), so you can pick work back up later and "
            "watch progress in the local dashboard (ask Claude to *open the dashboard*). Nothing is "
            "published anywhere without your explicit approval."
        ),
        "author": {"name": "EIM Open Source", "url": "https://github.com/EIM-Open-Source"},
        "repository": {"type": "git", "url": "https://github.com/EIM-Open-Source/keel"},
        "homepage": "https://github.com/EIM-Open-Source/keel",
        "support": "https://github.com/EIM-Open-Source/keel/issues",
        "icon": "icon.png",
        "server": {
            "type": "uv",
            "entry_point": "src/server.py",
            "mcp_config": {"command": "uv", "args": ["run", "--directory", "${__dirname}", "src/server.py"]},
        },
        "tools": [{"name": n, "description": d} for n, d in TOOLS],
        # One prompt per agent (including ones you add) comes from the server itself.
        "prompts_generated": True,
        "keywords": ["blog", "events", "marketing", "small business", "agents", "luma"],
        "license": "MIT",
        "compatibility": {"platforms": ["darwin", "win32", "linux"], "runtimes": {"python": ">=3.11"}},
    }


def pyproject(ver: str) -> str:
    deps = ",\n".join(f'    "{d}"' for d in RUNTIME_DEPS)
    return (
        '[project]\nname = "keel-extension"\n'
        f'version = "{ver}"\nrequires-python = ">=3.11"\ndependencies = [\n{deps},\n]\n'
    )


def stage(out: Path) -> Path:
    ver = version()
    if out.exists():
        shutil.rmtree(out)
    (out / "src").mkdir(parents=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "src" / "keel", out / "src" / "keel", ignore=ignore)
    shutil.copy2(HERE / "mcpb" / "server.py", out / "src" / "server.py")
    shutil.copy2(HERE / "mcpb" / ".mcpbignore", out / ".mcpbignore")
    res = out / "resources"
    shutil.copytree(ROOT / "skills", res / "skills", ignore=ignore)
    shutil.copytree(ROOT / "tools", res / "tools", ignore=ignore)
    shutil.copytree(ROOT / "templates", res / "templates", ignore=ignore)
    (res / "context").mkdir()
    shutil.copy2(ROOT / "context" / "business-profile.example.md", res / "context")
    shutil.copy2(HERE / "assets" / "icon.png", out / "icon.png")
    shutil.copy2(ROOT / "LICENSE", out / "LICENSE")
    (out / "manifest.json").write_text(json.dumps(manifest(ver), indent=2) + "\n")
    (out / "pyproject.toml").write_text(pyproject(ver))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage-only", action="store_true")
    ap.add_argument("--build-dir", default=str(ROOT / "build" / "mcpb"))
    ap.add_argument("--out", default=str(ROOT / "dist"))
    args = ap.parse_args()

    staged = stage(Path(args.build_dir))
    print(f"Staged extension in {staged}")
    if args.stage_only:
        return 0
    if not shutil.which("npx"):
        print("Node.js (npx) is needed to pack the .mcpb: https://nodejs.org", file=sys.stderr)
        return 1
    target = Path(args.out) / f"keel-{version()}.mcpb"
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["npx", "-y", MCPB_CLI, "validate", str(staged / "manifest.json")], check=True)
    subprocess.run(["npx", "-y", MCPB_CLI, "pack", str(staged), str(target)], check=True)
    print(f"Built {target}\nDouble-click it (or drag it onto Claude Desktop → Settings → Extensions) to install.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
