"""Operations on agents and runs, shared by the MCP server (Claude Desktop) and the local UI.

Here Claude itself does the writing: these operations hand it each stage's instructions and
store what it produces, stage approvals and every revision. No Anthropic API key is needed.
"""

from __future__ import annotations

from pathlib import Path

import json
import re
import shutil
import tempfile
from datetime import datetime, timedelta, timezone

from .agents import on_stage_approved
from .config import Settings
from . import packs as packs_mod
from . import tools as tools_mod
from .skills import SHARED_SCOPE, AgentSkill, MemoryCollection, discover_agents, load_orchestrator_instructions, load_skill
from .store import Store
from .workspace import BRIEF, RunWorkspace


class ServiceError(ValueError):
    """A problem the caller can fix (unknown agent, bad stage name, ...)."""


class AgentService:
    def __init__(self, settings: Settings | None = None, source: str = "mcp"):
        self.settings = settings or Settings()
        self.source = source

    # ------------------------------------------------------------------ helpers
    def _log(self, component: str, event: str, message: str, level: str = "info", **kw) -> int | None:
        """One line in the system log (logs.py), marked with who asked (mcp, ui, cli)."""
        return self.settings.log.write(level, component, event, message, caller=self.source, **kw)

    @property
    def store(self) -> Store:
        return self.settings.store()

    def agents(self) -> dict[str, AgentSkill]:
        # Re-read every call so edits made in the UI apply immediately.
        return discover_agents(self.settings.skill_sources())

    def _agent(self, name: str) -> AgentSkill:
        agents = self.agents()
        if name not in agents:
            raise ServiceError(f"Unknown agent {name!r}. Available: {', '.join(agents)}")
        return agents[name]

    def _workspace(self, run_id: int) -> RunWorkspace:
        try:
            return RunWorkspace(self.store, int(run_id), self.source)
        except KeyError as exc:
            raise ServiceError(str(exc)) from exc

    def _stage(self, agent: AgentSkill, name: str):
        try:
            return agent.stage(name)
        except KeyError as exc:
            raise ServiceError(exc.args[0]) from exc

    def _stage_payload(self, agent: AgentSkill, stage_name: str) -> dict:
        stage = self._stage(agent, stage_name)
        return {
            "stage": stage.name,
            "number": stage.index,
            "of": len(agent.stages),
            "title": stage.title,
            "instructions": stage.instructions,
        }

    def _next_stage(self, agent: AgentSkill, ws: RunWorkspace) -> str | None:
        statuses = self.store.stage_statuses(ws.run_id)
        return next((s.name for s in agent.stages if statuses.get(s.name) != "approved"), None)

    # ------------------------------------------------------------------ agents
    def list_agents(self) -> list[dict]:
        return [
            {"name": a.name, "title": a.title, "description": a.description, "stages": [s.name for s in a.stages],
             "source": a.source, "guide": a.guide}
            for a in self.agents().values()
        ]

    def get_agent(self, agent: str) -> dict:
        a = self._agent(agent)
        return {
            "name": a.name,
            "title": a.title,
            "description": a.description,
            "instructions": a.instructions,
            "stages": [{"name": s.name, "title": s.title} for s in a.stages],
            "memory": [m.as_dict() for m in a.memory],
            "guide": a.guide,
            "tools": self.tools_for(a),
        }

    def orchestrator_instructions(self) -> str:
        return load_orchestrator_instructions(self.settings.skill_sources())

    def business_profile(self) -> str:
        return self.settings.business_profile() or (
            "No business profile yet. Ask the owner for the basics (what the business does, customers, offers, "
            "voice), then save it with save_business_profile."
        )

    def save_business_profile(self, content: str) -> dict:
        if not content.strip():
            raise ServiceError("The business profile is empty")
        path = self.settings.context_dir / "business-profile.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.rstrip() + "\n", encoding="utf-8")
        self._log("system", "profile_saved", f"Business profile saved ({len(content)} characters)")
        return {"saved": str(path)}

    # ------------------------------------------------------------------ runs
    def start_run(self, agent: str, title: str, brief: str) -> dict:
        a = self._agent(agent)
        if not a.stages:
            raise ServiceError(f"{agent} has no stages")
        ws = RunWorkspace.create(self.store, a.name, title, self.source)
        ws.save_brief(brief)
        self._log("agent", "run_started", f"Started {a.name} run #{ws.run_id}: {title}", agent=a.name, run_id=ws.run_id,
                  data={"stages": [s.name for s in a.stages], "brief_chars": len(brief)})
        return {
            "run_id": ws.run_id,
            "agent": a.name,
            "agent_instructions": a.instructions,
            "business_profile": self.business_profile(),
            "memory": self.memory_context(a),
            "tools": self.tools_for(a),
            "next_stage": self._stage_payload(a, a.stages[0].name),
        }

    # ------------------------------------------------------------------ agent packs & building agents
    _FILE_RE = re.compile(r"^(SKILL\.md|(stages|reference|examples)/[A-Za-z0-9][A-Za-z0-9._-]*\.(md|json|txt|ya?ml))$")

    def _packs(self):
        return packs_mod.list_packs(self.settings.packs_dir)

    def destinations(self) -> list[dict]:
        from . import paths

        local_note = ("This computer only (your Keel folder)." if paths.app_mode() else
                      "This repository's skills/ folder: open source — share it with a pull request.")
        out = [{"id": "local", "title": "My agents", "path": str(self.settings.skills_dir), "note": local_note}]
        for p in self._packs()[0]:
            git = packs_mod.git_status(p.path) or {}
            out.append({"id": p.name, "title": p.title, "path": str(p.skills_dir.resolve()),
                        "note": f"Agent pack ({p.license or 'no license set'})" + (f", git: {git['remote']}" if git.get("remote") else "")})
        return out

    def list_packs(self) -> dict:
        packs, problems = self._packs()
        conflicts: list[str] = []
        discover_agents(self.settings.skill_sources(), conflicts)
        return {"packs": [p.info() for p in packs], "problems": problems + conflicts,
                "packs_dir": str(self.settings.packs_dir), "destinations": self.destinations()}

    def _pack_call(self, fn, *args):
        try:
            return fn(self.settings.packs_dir, *args)
        except packs_mod.PackError as exc:
            self._log("pack", f"{fn.__name__}_failed", str(exc), level="error", data={"args": [str(a) for a in args]})
            raise ServiceError(str(exc)) from exc

    def add_pack(self, source: str) -> dict:
        pack = self._pack_call(packs_mod.add_pack, source)
        conflicts: list[str] = []
        discover_agents(self.settings.skill_sources(), conflicts)
        problems = [c for c in conflicts if c.startswith(pack.name + ":")]
        self._log("pack", "pack_added", f"Added pack {pack.name}", level="warning" if problems else "info",
                  data={"source": source, "problems": problems})
        return {"added": pack.info(), "problems": [c for c in conflicts if c.startswith(pack.name + ":")]}

    def update_pack(self, name: str) -> dict:
        git = self._pack_call(packs_mod.update_pack, name)
        self._log("pack", "pack_updated", f"Updated pack {name}", data={"git": git})
        return {"updated": name, "git": git}

    def remove_pack(self, name: str, force: bool = False) -> dict:
        detail = self._pack_call(packs_mod.remove_pack, name, force)
        self._log("pack", "pack_removed", f"Removed pack {name}", data={"force": force})
        return {"removed": name, "detail": detail}

    def sync_pack(self, name: str, message: str) -> dict:
        detail = self._pack_call(packs_mod.sync_pack, name, message)
        self._log("pack", "pack_synced", f"Synced pack {name}: {message}", data={"detail": detail})
        return {"synced": name, "detail": detail}

    def new_pack(self, path: str, name: str, title: str = "", description: str = "", author: str = "",
                 license: str = "Proprietary") -> dict:
        try:
            folder = packs_mod.new_pack(Path(path), name, title, description, author, license)
        except packs_mod.PackError as exc:
            raise ServiceError(str(exc)) from exc
        added = self.add_pack(str(folder))
        return {**added, "next": "Add a git remote (git remote add origin <url>) to share it, then sync_pack."}

    def _check_files(self, name: str, files: dict[str, str]) -> list[str]:
        problems = []
        if not packs_mod.NAME_RE.match(name or ""):
            problems.append("Agent name must be lowercase words with hyphens, e.g. acme-linkedin-agent")
        if "SKILL.md" not in files:
            problems.append("files must include SKILL.md")
        for rel, content in files.items():
            if not self._FILE_RE.match(rel):
                problems.append(f"{rel!r}: allowed files are SKILL.md, stages/*.md, reference/*, examples/*")
            elif len(content.encode()) > 200_000:
                problems.append(f"{rel}: too large (200 KB max)")
        return problems

    def _build_in_temp(self, name: str, files: dict[str, str]) -> tuple[Path, AgentSkill | None, list[str]]:
        problems = self._check_files(name, files)
        tmp = Path(tempfile.mkdtemp(prefix="agent-")) / name
        if problems:
            return tmp, None, problems
        for rel, content in files.items():
            target = tmp / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content.rstrip() + "\n", encoding="utf-8")
        try:
            skill = load_skill(tmp)
        except (ValueError, KeyError, TypeError) as exc:
            return tmp, None, [str(exc).replace(str(tmp.parent) + "/", "")]
        except Exception as exc:  # e.g. YAML errors in frontmatter
            return tmp, None, [f"Could not read the files: {exc}"]
        if not skill.stages:
            problems.append("SKILL.md has no agent.stages: list the stages in order under agent: stages:")
        if not skill.description:
            problems.append("SKILL.md needs a description (Claude uses it to decide when to use the agent)")
        for st in skill.stages:
            if not st.instructions.strip():
                problems.append(f"stage {st.name} has no instructions")
        return tmp, skill, problems

    def validate_agent(self, name: str, files: dict[str, str]) -> dict:
        tmp, skill, problems = self._build_in_temp(name, files)
        shutil.rmtree(tmp.parent, ignore_errors=True)
        existing = self.agents().get(name)
        warnings = [f"An agent named {name} already exists (from {existing.source}); installing will need overwrite=true "
                    "in the same destination, or pick another name."] if existing else []
        if skill:
            known = self.tools()
            warnings += [f"agent.tools lists {t!r}, which is not installed (see list_keel_tools)" for t in skill.tools if t not in known]
        return {
            "ok": not problems,
            "problems": problems,
            "warnings": warnings,
            "agent": {"name": skill.name, "title": skill.title, "stages": [s.name for s in skill.stages],
                      "memory": [m.collection for m in skill.memory]} if skill else None,
        }

    def install_agent(self, destination: str, name: str, files: dict[str, str], overwrite: bool = False) -> dict:
        dest = next((d for d in self.destinations() if d["id"] == destination), None)
        if dest is None:
            raise ServiceError(f"Unknown destination {destination!r}. Use one of: {', '.join(d['id'] for d in self.destinations())}")
        tmp, skill, problems = self._build_in_temp(name, files)
        try:
            if problems:
                raise ServiceError("Not installed: " + "; ".join(problems))
            existing = self.agents().get(name)
            if existing and (existing.source != destination or not overwrite):
                raise ServiceError(f"An agent named {name} already exists in {existing.source}. "
                                   "Choose another name, or pass overwrite=true to replace it in the same destination.")
            target = Path(dest["path"]) / name
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(tmp, target)
        finally:
            shutil.rmtree(tmp.parent, ignore_errors=True)
        self._log("agent", "agent_installed", f"Installed agent {name} into {destination}", agent=name,
                  data={"stages": [s.name for s in skill.stages], "overwrite": overwrite})
        next_steps = ["Tools work now (start_run with this agent). Restart Claude Desktop to see it in the + menu."]
        if destination != "local":
            next_steps.append(f"It is saved in the {destination} pack's folder but not shared yet: call sync_pack "
                              f"(with the owner's OK) to commit and push it.")
        return {"installed": name, "title": skill.title, "destination": destination, "path": str(target),
                "stages": [s.name for s in skill.stages], "next_steps": next_steps}

    # ------------------------------------------------------------------ tools
    _TOOL_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)?\.(md|py|js|mjs|ts|sh|json|txt|ya?ml|toml|csv)$")

    def tools(self, problems: list[str] | None = None) -> dict[str, tools_mod.Tool]:
        return tools_mod.discover_tools(self.settings.tool_sources(), problems)

    def _tool(self, name: str) -> tools_mod.Tool:
        tools = self.tools()
        if name not in tools:
            raise ServiceError(f"Unknown tool {name!r}. Available: {', '.join(tools) or 'none'}")
        return tools[name]

    def tools_for(self, agent: AgentSkill) -> list[dict]:
        """The tools an agent declares (agent.tools), with how to use them."""
        tools = self.tools()
        out = []
        for name in agent.tools:
            if name in tools:
                t = tools[name]
                out.append({**t.summary(), "usage": t.usage, "ready": not tools_mod.missing_secrets(t)})
            else:
                out.append({"name": name, "missing": True, "note": "Not installed; add it or its pack (list_keel_tools)."})
        return out

    def list_tools(self, agent: str | None = None) -> dict:
        problems: list[str] = []
        tools = self.tools(problems)
        used_by: dict[str, list[str]] = {}
        for a in self.agents().values():
            for name in a.tools:
                used_by.setdefault(name, []).append(a.name)
        if agent:
            wanted = set(self._agent(agent).tools)
            tools = {n: t for n, t in tools.items() if n in wanted}
        return {
            "tools": [{**t.summary(), "secrets_set": tools_mod.secret_status(t.secrets), "used_by": used_by.get(n, [])}
                      for n, t in tools.items()],
            "problems": problems,
            "tools_dir": str(self.settings.tools_dir),
            "files_dir": str(self.settings.files_dir),
        }

    def get_tool(self, name: str) -> dict:
        t = self._tool(name)
        files = sorted(str(p.relative_to(t.path)) for p in t.path.rglob("*")
                       if p.is_file() and "__pycache__" not in p.parts and not p.name.startswith("."))
        return {**t.details(), "secrets_set": tools_mod.secret_status(t.secrets), "files": files,
                "problems": tools_mod.check_tool(t.path),
                "recent_runs": self.store.list_tool_runs(tool=name, limit=10)}

    def read_tool_file(self, name: str, rel: str) -> dict:
        t = self._tool(name)
        path = (t.path / rel).resolve()
        if t.path.resolve() not in path.parents or not path.is_file():
            raise ServiceError(f"{name} has no file {rel!r}")
        return {"tool": name, "file": rel, "content": path.read_text(encoding="utf-8", errors="replace")[:200_000]}

    def run_tool(self, name: str, inputs: dict | None = None, confirm: bool = False, run_id: int | None = None) -> dict:
        t = self._tool(name)
        try:
            result, ms = tools_mod.timed_run(t, inputs, self.settings, confirm)
        except tools_mod.ToolError as exc:
            ms = getattr(exc, "duration_ms", 0)
            self.store.log_tool_run(name, t.source, self.source, False, json.dumps(inputs or {}, default=str),
                                    str(exc), ms, run_id)
            self._log("tool", "tool_failed", str(exc) if str(exc).startswith(name) else f"{name} failed: {exc}", level="error", tool=name, run_id=run_id,
                      duration_ms=ms, data={"inputs": inputs or {}, "source": t.source, "effects": t.effects})
            raise ServiceError(str(exc)) from exc
        summary = json.dumps(result["output"], ensure_ascii=False, default=str)
        self._log("tool", "tool_run", f"{name} ran in {ms} ms", tool=name, run_id=run_id, duration_ms=ms,
                  data={"inputs": inputs or {}, "source": t.source, "effects": t.effects, "output": summary[:500]})
        self.store.log_tool_run(name, t.source, self.source, True, json.dumps(inputs or {}, default=str),
                                summary[:2000], ms, run_id)
        if run_id:
            try:
                self.store.log(int(run_id), "tool", f"{name} ({ms} ms)")
            except Exception:
                pass
        return {"tool": name, **result, "duration_ms": ms}

    def tool_runs(self, name: str | None = None, limit: int = 50) -> list[dict]:
        return self.store.list_tool_runs(tool=name or None, limit=limit)

    def set_secret(self, name: str, value: str) -> dict:
        try:
            tools_mod.set_secret(name, value)
        except tools_mod.ToolError as exc:
            raise ServiceError(str(exc)) from exc
        # The name only — never the value.
        self._log("tool", "secret_set" if value else "secret_removed", f"Secret {name} {'saved' if value else 'removed'}")
        return {"secret": name, "set": bool(value)}

    def tool_destinations(self) -> list[dict]:
        out = [{"id": "local", "title": "My tools", "path": str(self.settings.tools_dir)}]
        for p in self._packs()[0]:
            out.append({"id": p.name, "title": p.title, "path": str(p.tools_dir.resolve())})
        return out

    def _build_tool_in_temp(self, name: str, files: dict[str, str]) -> tuple[Path, list[str]]:
        tmp = Path(tempfile.mkdtemp(prefix="tool-")) / name
        problems = []
        if not tools_mod.NAME_RE.match(name or ""):
            problems.append("Tool name must be lowercase words with hyphens, e.g. acme-crm-lookup")
        if "TOOL.md" not in files:
            problems.append("files must include TOOL.md")
        for rel, content in files.items():
            if not self._TOOL_FILE_RE.match(rel):
                problems.append(f"{rel!r}: use plain file names (one folder deep at most) with a code, text or data extension")
            elif len(content.encode()) > 200_000:
                problems.append(f"{rel}: too large (200 KB max)")
        if problems:
            return tmp, problems
        for rel, content in files.items():
            target = tmp / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content.rstrip() + "\n", encoding="utf-8")
        return tmp, tools_mod.check_tool(tmp)

    def validate_tool(self, name: str, files: dict[str, str]) -> dict:
        tmp, problems = self._build_tool_in_temp(name, files)
        tool = None
        if not problems:
            tool = tools_mod.load_tool(tmp).summary()
        shutil.rmtree(tmp.parent, ignore_errors=True)
        existing = self.tools().get(name)
        warnings = [f"A tool named {name} already exists (from {existing.source})."] if existing else []
        return {"ok": not problems, "problems": problems, "warnings": warnings, "tool": tool}

    def install_tool(self, destination: str, name: str, files: dict[str, str], overwrite: bool = False) -> dict:
        dest = next((d for d in self.tool_destinations() if d["id"] == destination), None)
        if dest is None:
            raise ServiceError(f"Unknown destination {destination!r}. Use one of: "
                               f"{', '.join(d['id'] for d in self.tool_destinations())}")
        tmp, problems = self._build_tool_in_temp(name, files)
        try:
            if problems:
                raise ServiceError("Not installed: " + "; ".join(problems))
            existing = self.tools().get(name)
            if existing and (existing.source != destination or not overwrite):
                raise ServiceError(f"A tool named {name} already exists in {existing.source}. "
                                   "Choose another name, or pass overwrite=true to replace it in the same destination.")
            target = Path(dest["path"]) / name
            if target.exists():
                shutil.rmtree(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(tmp, target)
        finally:
            shutil.rmtree(tmp.parent, ignore_errors=True)
        tool = tools_mod.load_tool(target)
        self._log("tool", "tool_installed", f"Installed tool {name} into {destination}", tool=name,
                  data={"effects": tool.effects, "secrets": len(tool.secrets), "overwrite": overwrite})
        next_steps = [f"Try it: run_tool {name} with sample inputs."]
        if tool.secrets:
            next_steps.append(f"The owner adds {', '.join(tool.secrets)} in the dashboard (Tools → {name}).")
        next_steps.append("List it under agent.tools in the SKILL.md of each agent that should use it.")
        if destination != "local":
            next_steps.append(f"Saved in the {destination} pack but not shared yet: sync_pack (with the owner's OK).")
        return {"installed": name, "destination": destination, "path": str(target), "next_steps": next_steps}

    # ------------------------------------------------------------------ memory
    MEMORY_PER_COLLECTION = 15

    def _collection(self, agent: str, collection: str) -> tuple[str, MemoryCollection]:
        """Find where ``agent`` stores ``collection``: its own declaration, or a shared one."""
        agents = self.agents()
        a = self._agent(agent)
        own = a.memory_collection(collection)
        if own:
            return own.scope(a.name), own
        for other in agents.values():
            shared = other.memory_collection(collection)
            if shared and shared.shared:
                return SHARED_SCOPE, shared
        options = [m.collection for m in a.memory] + sorted(
            {m.collection for o in agents.values() for m in o.memory if m.shared} - {m.collection for m in a.memory})
        raise ServiceError(f"{agent} has no memory collection {collection!r}. Use one of: {', '.join(options)} "
                           "(or declare a new one under agent.memory in its SKILL.md).")

    def remember(self, agent: str, collection: str, content: str, key: str | None = None, data: dict | None = None,
                 tags: str = "", run_id: int | None = None) -> dict:
        scope, decl = self._collection(agent, collection)
        if not content.strip():
            raise ServiceError("A memory needs some content")
        if decl.key and not (key or "").strip():
            raise ServiceError(f"{collection} entries are identified by {decl.key!r}: pass it as key")
        if run_id:
            self._workspace(run_id)
        saved = self.store.remember(scope, collection, content.strip(), key=(key or "").strip() or None,
                                    data=json.dumps(data, ensure_ascii=False) if data else None, tags=tags, source_run_id=run_id)
        self._log("memory", "memory_saved", f"{scope}/{collection}: {content.strip()[:120]}", agent=agent, run_id=run_id,
                  data={"id": saved.get("id"), "key": key, "scope": scope, "collection": collection})
        return {**saved, "note": "Replaced the earlier entry with this key." if saved["created_at"] != saved["updated_at"] else "Saved."}

    def recall(self, agent: str | None = None, collection: str | None = None, query: str = "", limit: int = 30) -> list[dict]:
        scopes = [self._agent(agent).name, SHARED_SCOPE] if agent else None
        return self.store.recall(scopes, collection or None, query or None, limit)

    def forget(self, memory_id: int) -> dict:
        try:
            gone = self.store.forget(int(memory_id))
        except KeyError as exc:
            raise ServiceError(str(exc)) from exc
        self._log("memory", "memory_forgotten", f"Forgot memory #{memory_id} ({gone.get('scope')}/{gone.get('collection')})")
        return {"forgotten": gone}

    def memory_context(self, agent: AgentSkill) -> dict:
        """What an agent is told at the start of a run: what it may remember, and what it already knows."""
        shared = {m.collection: m for o in self.agents().values() for m in o.memory if m.shared}
        collections = {m.collection: m for m in agent.memory} | {k: v for k, v in shared.items() if k not in {m.collection for m in agent.memory}}
        known = {}
        for name, decl in collections.items():
            items = self.store.recall([decl.scope(agent.name)], name, None, self.MEMORY_PER_COLLECTION)
            if items:
                known[name] = [{"id": i["id"], "key": i["key"], "content": i["content"], "updated": i["updated_at"][:10]} for i in items]
        return {
            "collections": [m.as_dict() for m in collections.values()],
            "known": known,
            "how": "Use what you know here. Call remember(agent, collection, content, key) when you learn something "
                   "worth keeping beyond this run (only with the owner's agreement for personal or sensitive details); "
                   f"recall(...) to search older entries (only the latest {self.MEMORY_PER_COLLECTION} per collection are shown).",
        }

    def memory_overview(self) -> dict:
        decls = []
        for a in self.agents().values():
            for m in a.memory:
                decls.append({**m.as_dict(), "agent": a.name, "scope": m.scope(a.name)})
        return {"collections": decls, "counts": self.store.memory_counts(), "recent": self.store.recall(limit=200)}

    # ------------------------------------------------------------------ hand-offs & the board
    def hand_off(self, agent: str, title: str, brief: str, why: str = "", from_run_id: int | None = None) -> dict:
        self._agent(agent)
        if from_run_id:
            self._workspace(from_run_id)
        if not title.strip() or not brief.strip():
            raise ServiceError("A hand-off needs a title and a brief")
        h = self.store.create_handoff(agent, title.strip(), brief.strip(), why.strip(), from_run_id)
        self._log("handoff", "handoff_proposed", f"Hand-off #{h['id']} to {agent}: {title.strip()}", agent=agent,
                  run_id=from_run_id, data={"handoff_id": h["id"], "why": why.strip()})
        return h

    def list_handoffs(self, status: str | None = "proposed") -> list[dict]:
        return self.store.list_handoffs(status=status or None)

    def _handoff(self, handoff_id: int) -> dict:
        try:
            return self.store.get_handoff(int(handoff_id))
        except KeyError as exc:
            raise ServiceError(str(exc)) from exc

    def start_handoff(self, handoff_id: int) -> dict:
        h = self._handoff(handoff_id)
        if h["status"] == "started":
            raise ServiceError(f"Hand-off #{h['id']} was already started as run #{h['run_id']}; use get_run to continue it.")
        brief = h["brief"]
        if h["why"]:
            brief += f"\n\nWhy this matters: {h['why']}"
        source = None
        if h["from_run_id"]:
            src = self.store.get_run(h["from_run_id"])
            brief += f"\n\n(Handed off from run #{src.id}: {src.agent} — {src.title}. Use read_document on that run for details.)"
            source = {"run_id": src.id, "agent": src.agent, "title": src.title,
                      "documents": [d["name"] for d in self.store.list_documents(src.id)]}
        result = self.start_run(h["agent"], h["title"], brief)
        self.store.update_handoff(h["id"], status="started", run_id=result["run_id"])
        self.store.log(result["run_id"], "from_handoff", f"#{h['id']}")
        self._log("handoff", "handoff_started", f"Hand-off #{h['id']} started as {h['agent']} run #{result['run_id']}",
                  agent=h["agent"], run_id=result["run_id"], data={"handoff_id": h["id"], "from_run_id": h["from_run_id"]})
        return {**result, "handoff_id": h["id"], "source_run": source}

    def dismiss_handoff(self, handoff_id: int, reason: str = "") -> dict:
        h = self._handoff(handoff_id)
        self._log("handoff", "handoff_dismissed", f"Hand-off #{h['id']} dismissed" + (f": {reason.strip()}" if reason.strip() else ""),
                  agent=h["agent"], data={"handoff_id": h["id"]})
        return self.store.update_handoff(h["id"], status="dismissed", note=reason.strip())

    def status_board(self) -> dict:
        """One view of everything: what needs the owner, what's in progress, what's queued."""
        agents = self.agents()
        started_from = {h["run_id"]: h["id"] for h in self.store.list_handoffs(status="started") if h["run_id"]}
        waiting, in_progress, done = [], [], []
        cutoff = datetime.now(timezone.utc) - timedelta(days=14)
        last = {}
        for r in self.store.list_runs(limit=500):
            last.setdefault(r.agent, {"run_id": r.id, "status": r.status, "date": r.updated_at[:10]})
            if r.status == "completed":
                if datetime.fromisoformat(r.updated_at) >= cutoff and len(done) < 10:
                    done.append({"run_id": r.id, "agent": r.agent, "title": r.title, "completed": r.updated_at[:10]})
                continue
            if r.status != "active" or r.agent not in agents:
                continue
            a = agents[r.agent]
            statuses = self.store.stage_statuses(r.id)
            nxt = next((s for s in a.stages if statuses.get(s.name) != "approved"), None)
            item = {
                "run_id": r.id, "agent": r.agent, "title": r.title, "updated": r.updated_at,
                "progress": f"{sum(1 for s in a.stages if statuses.get(s.name) == 'approved')}/{len(a.stages)}",
                "stage": nxt.name if nxt else None, "stage_status": statuses.get(nxt.name, "pending") if nxt else None,
                "from_handoff": started_from.get(r.id),
            }
            (waiting if item["stage_status"] in ("draft", "revising") else in_progress).append(item)
        proposed = self.store.list_handoffs(status="proposed")
        today = datetime.now(timezone.utc).date().isoformat()
        suggestions = []
        if "clarity-agent" in agents and "clarity-agent" not in last:
            suggestions.append("No clarity session yet: start one with the clarity-agent (it asks what you want clarity on) so every other agent knows the business.")
        if "daily-check-in" in agents and last.get("daily-check-in", {}).get("date") != today:
            suggestions.append("No check-in today: a 10-minute daily-check-in turns what happened into posts and ideas.")
        if waiting:
            suggestions.append(f"{len(waiting)} stage(s) are waiting for the owner's review.")
        if proposed:
            suggestions.append(f"{len(proposed)} hand-off(s) are waiting to be started or dismissed.")
        return {
            "waiting_on_owner": waiting,
            "in_progress": in_progress,
            "proposed_handoffs": proposed,
            "recently_completed": done,
            "last_run_per_agent": last,
            "suggestions": suggestions,
        }

    def save_stage_output(self, run_id: int, stage: str, content: str) -> dict:
        ws = self._workspace(run_id)
        a = self._agent(ws.run.agent)
        st = self._stage(a, stage)
        ref = ws.save(st.output, content)
        ws.mark_draft(st.name)
        self._log("agent", "stage_saved", f"{a.name} run #{ws.run_id}: saved {st.name} ({ref})", agent=a.name,
                  run_id=ws.run_id, data={"stage": st.name, "chars": len(content)})
        return {"saved": ref, "status": "draft", "reminder": "Show this to the owner and ask them to approve it or give feedback."}

    def approve_stage(self, run_id: int, stage: str) -> dict:
        ws = self._workspace(run_id)
        a = self._agent(ws.run.agent)
        st = self._stage(a, stage)
        output = ws.load(st.output)
        if output is None:
            raise ServiceError(f"Nothing saved for stage {stage!r} yet; call save_stage_output first.")
        try:
            notes = on_stage_approved(a.name, st, output, ws, self.settings)
        except Exception as exc:
            self._log("agent", "stage_hook_failed", f"{a.name} run #{ws.run_id}: after approving {st.name}: {exc}",
                      level="error", agent=a.name, run_id=ws.run_id, exc=exc)
            raise
        ws.mark_approved(st.name)
        self._log("agent", "stage_approved", f"{a.name} run #{ws.run_id}: approved {st.name}", agent=a.name,
                  run_id=ws.run_id, data={"stage": st.name, "notes": notes})
        nxt = self._next_stage(a, ws)
        if nxt is None:
            ws.set_status("completed")
            self._log("agent", "run_completed", f"{a.name} run #{ws.run_id} completed", agent=a.name, run_id=ws.run_id)
            return {"approved": stage, "notes": notes, "run_complete": True, "next_stage": None}
        return {"approved": stage, "notes": notes, "run_complete": False, "next_stage": self._stage_payload(a, nxt)}

    def request_revision(self, run_id: int, stage: str, feedback: str) -> dict:
        ws = self._workspace(run_id)
        a = self._agent(ws.run.agent)
        st = self._stage(a, stage)
        ws.mark_revising(st.name, feedback)
        self._log("agent", "revision_requested", f"{a.name} run #{ws.run_id}: revise {st.name}", agent=a.name,
                  run_id=ws.run_id, data={"stage": st.name, "feedback": feedback})
        return {
            "stage": self._stage_payload(a, st.name),
            "current_output": ws.load(st.output) or "",
            "feedback": feedback,
            "reminder": "Revise the whole deliverable using the feedback, then call save_stage_output again.",
        }

    def get_run(self, run_id: int) -> dict:
        ws = self._workspace(run_id)
        run = ws.run
        statuses = self.store.stage_statuses(ws.run_id)
        stages = []
        try:
            a = self._agent(run.agent)
            stages = [{"name": s.name, "title": s.title, "output": s.output, "status": statuses.get(s.name, "pending")} for s in a.stages]
            nxt = self._next_stage(a, ws)
        except ServiceError:  # agent was deleted or renamed since the run started
            a, nxt = None, None
        return {
            "run_id": run.id,
            "agent": run.agent,
            "title": run.title,
            "status": run.status,
            "source": run.source,
            "created_at": run.created_at,
            "updated_at": run.updated_at,
            "brief": ws.load(BRIEF) or "",
            "stages": stages,
            "next_stage": self._stage_payload(a, nxt) if (a and nxt) else None,
            "memory": self.memory_context(a) if (a and nxt and run.status == "active") else None,
            "documents": self.store.list_documents(ws.run_id),
        }

    def list_runs(self, agent: str | None = None, status: str | None = None) -> list[dict]:
        out = []
        for r in self.store.list_runs(agent=agent or None, status=status or None):
            statuses = self.store.stage_statuses(r.id)
            out.append(
                {
                    "run_id": r.id,
                    "agent": r.agent,
                    "title": r.title,
                    "status": r.status,
                    "source": r.source,
                    "created_at": r.created_at,
                    "updated_at": r.updated_at,
                    "approved_stages": [s for s, st in statuses.items() if st == "approved"],
                }
            )
        return out

    def read_document(self, run_id: int, name: str, version: int | None = None) -> dict:
        ws = self._workspace(run_id)
        content = self.store.load_document(ws.run_id, name, version)
        if content is None:
            raise ServiceError(f"No document {name!r} in run #{run_id}")
        return {"run_id": ws.run_id, "name": name, "version": version or "latest", "content": content}

    def save_document(self, run_id: int, name: str, content: str) -> dict:
        ws = self._workspace(run_id)
        if "/" in name or "\\" in name or not name.strip():
            raise ServiceError("Document names are plain file names like notes.md or listing.json")
        return {"saved": ws.save(name, content)}

    def run_events(self, run_id: int) -> list[dict]:
        return self.store.list_events(self._workspace(run_id).run_id)

    # ------------------------------------------------------------------ system log
    def search_logs(self, query: str = "", level: str = "", component: str = "", agent: str = "", tool: str = "",
                    run_id: int | None = None, since: str = "", until: str = "", limit: int = 50,
                    include_archived: bool = False, folder: str = "") -> dict:
        from . import logs

        try:
            filters = logs.build_filters(q=query, level=level or None, component=component or None, agent=agent or None,
                                         tool=tool or None, run_id=run_id, since=since or None, until=until or None,
                                         folder=folder or None)
        except ValueError as exc:
            raise ServiceError(str(exc)) from exc
        limit = max(1, min(int(limit or 50), 500))
        items, total = self.store.search_logs(limit=limit, **filters)
        archived = logs.search_archives(self.settings, filters, limit=limit) if include_archived else []
        trim = lambda r: {k: v for k, v in r.items() if v not in (None, "") and k not in ("severity", "process")}  # noqa: E731
        return {"total": total, "showing": len(items), "lines": [trim(r) for r in items],
                "archived_lines": [trim(r) for r in archived]}

    def log_stats(self, since: str = "7d") -> dict:
        from . import logs

        try:
            stats = self.store.log_stats(since=logs.parse_when(since or "7d"))
        except ValueError as exc:
            raise ServiceError(str(exc)) from exc
        info = logs.maintenance_info(self.settings)
        folders = [{"folder": f["folder"], "days_on_disk": len(f["days"]), "archived_months": len(f["archives"]),
                    "retention_days": f["retention_days"]} for f in logs.folders_info(self.settings)]
        return {**stats, "since": since or "7d", "retention_days": info["retention_days"],
                "folder_retention": info["folder_retention"], "archive_days": info["archive_days"],
                "folders": folders, "logs_dir": info["logs_dir"]}

    def export_run(self, run_id: int, out_dir: Path | None = None) -> dict:
        folder = self._workspace(run_id).export(out_dir or self.settings.runs_dir)
        return {"exported_to": str(folder)}
