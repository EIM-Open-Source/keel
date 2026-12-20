"""Local web UI: browse agents and their Claude skills, edit them, and view run outputs.

Standard library only. Binds to 127.0.0.1 and has no login, so it is meant for your own
machine. Start it with ``keel ui`` or ``make ui``.
"""

from __future__ import annotations

import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
import zipfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import yaml

from .. import logs as logs_mod
from .. import __version__, extensions, paths
from ..config import Settings
from ..service import AgentService, ServiceError
from ..skills import load_skill, parse_frontmatter, read_guide

STATIC_DIR = Path(__file__).parent / "static"
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
ALLOWED_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


class ApiError(Exception):
    def __init__(self, message: str, status: HTTPStatus = HTTPStatus.BAD_REQUEST):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------------------- helpers
def _route_name(path: str) -> str:
    """/api/runs/12/stages/brief/approve -> /api/runs/:id/stages/:name/approve (groups log lines)."""
    parts = path.split("/")
    out = []
    for i, part in enumerate(parts):
        if part.isdigit():
            out.append(":id")
        elif i > 0 and parts[i - 1] in ("stages", "files", "skills", "agents", "tools", "packs", "package", "handoffs", "memory"):
            out.append(":name")
        else:
            out.append(part)
    return "/".join(out)[:90]


def _route_context(path: str) -> dict:
    m = re.match(r"/api/runs/(\d+)", path)
    if m:
        return {"run_id": int(m.group(1))}
    m = re.match(r"/api/tools/([^/]+)", path)
    if m:
        return {"tool": unquote(m.group(1))}
    m = re.match(r"/api/(?:agents|skills|package)/([^/]+)", path)
    if m:
        return {"agent": unquote(m.group(1)).removesuffix(".zip")}
    return {}


def _within(base: Path, rel: str) -> Path:
    """Resolve ``rel`` under ``base``; refuse anything that escapes it."""
    target = (base / rel).resolve()
    if base.resolve() not in target.parents and target != base.resolve():
        raise ApiError("Path is outside the allowed folder", HTTPStatus.FORBIDDEN)
    return target


def _dump_skill_md(meta: dict, body: str) -> str:
    front = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=1000).strip()
    return f"---\n{front}\n---\n\n{body.strip()}\n"


def _prefix(source: str) -> str:
    """File paths in the API: "blog-agent/SKILL.md" for local skills, "@acme-agents/acme-x/SKILL.md" for packs."""
    return "" if source == "local" else f"@{source}/"


def skill_summary(folder: Path, source: str = "local") -> dict:
    meta, _ = parse_frontmatter((folder / "SKILL.md").read_text(encoding="utf-8"))
    pre = _prefix(source)
    info = {
        "name": folder.name,
        "title": (meta.get("agent") or {}).get("title") or folder.name.replace("-", " ").title(),
        "description": meta.get("description", ""),
        "is_agent": bool(meta.get("agent")),
        "source": source,
        "guide": read_guide(meta, (meta.get("agent") or {}).get("title") or folder.name.replace("-", " ").title()),
        "memory": [],
        "tools": [],
        "file": f"{pre}{folder.name}/SKILL.md",
        "stages": [],
        "error": None,
    }
    if info["is_agent"]:
        try:
            skill = load_skill(folder)
            info["memory"] = [m.as_dict() for m in skill.memory]
            info["tools"] = skill.tools
            stage_files = {
                parse_frontmatter(f.read_text(encoding="utf-8"))[0].get("name", f.stem): f.name
                for f in sorted((folder / "stages").glob("*.md"))
            }
            info["stages"] = [
                {"name": s.name, "title": s.title, "output": s.output, "file": f"{pre}{folder.name}/stages/{stage_files[s.name]}"}
                for s in skill.stages
            ]
        except Exception as exc:  # show broken skills in the UI instead of hiding them
            info["error"] = str(exc)
    return info


def validate_skill_file(path: Path, content: str) -> None:
    """Raise ApiError if saving ``content`` to ``path`` would break the skill."""
    if path.suffix != ".md":
        raise ApiError("Only markdown files can be edited")
    if not content.startswith("---"):
        raise ApiError("File must start with YAML frontmatter (a line with ---)")
    try:
        meta, _ = parse_frontmatter(content)
    except (yaml.YAMLError, ValueError) as exc:
        raise ApiError(f"Frontmatter is not valid YAML: {exc}") from exc
    if path.name == "SKILL.md":
        if meta.get("name") != path.parent.name:
            raise ApiError(f"Frontmatter 'name' must be '{path.parent.name}' (the folder name)")
        if not meta.get("description"):
            raise ApiError("Frontmatter needs a 'description' so Claude knows when to use the skill")
        if len(str(meta["description"])) > 1024:
            raise ApiError("'description' must be 1024 characters or fewer")
    elif not meta.get("name"):
        raise ApiError("Stage frontmatter needs a 'name'")


def package_skill_zip(folder: Path) -> bytes:
    """Zip a skill for upload to Claude Desktop / Claude.ai.

    The ``agent:`` block is a key only this project uses, so it is left out of the packaged
    SKILL.md; the stage table in the body still tells Claude the order.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(folder.rglob("*")):
            if f.is_dir() or f.name.startswith("."):
                continue
            arc = f"{folder.name}/{f.relative_to(folder).as_posix()}"
            if f.name == "SKILL.md" and f.parent == folder:
                meta, body = parse_frontmatter(f.read_text(encoding="utf-8"))
                clean = {k: meta[k] for k in ("name", "description") if k in meta}
                zf.writestr(arc, _dump_skill_md(clean, body))
            else:
                zf.write(f, arc)
    return buf.getvalue()


# ---------------------------------------------------------------------------- API
class Api:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.skills_dir = settings.skills_dir
        self.runs_dir = settings.runs_dir
        self.service = AgentService(settings, source="ui")

    # ------------------------------------------------------------------ logs
    def _log_filters(self, q: dict) -> dict:
        return logs_mod.build_filters(q=q.get("q", ""), level=q.get("level") or None, component=q.get("component") or None,
                                      agent=q.get("agent") or None, tool=q.get("tool") or None, run_id=q.get("run_id") or None,
                                      event=q.get("event") or None, caller=q.get("caller") or None,
                                      since=q.get("since") or None, until=q.get("until") or None,
                                      folder=q.get("folder") or None)

    def logs_search(self, q: dict) -> dict:
        filters = self._log_filters(q)
        limit = max(1, min(int(q.get("limit") or 100), 1000))
        offset = max(0, int(q.get("offset") or 0))
        items, total = self.settings.store().search_logs(limit=limit, offset=offset, **filters)
        archived = []
        if q.get("archived") in ("1", "true") and offset == 0:
            archived = logs_mod.search_archives(self.settings, filters, limit=limit)
        return {"items": items, "total": total, "limit": limit, "offset": offset, "archived": archived}

    def logs_tail(self, q: dict) -> dict:
        items = self.settings.store().logs_after(int(q.get("after") or 0), **self._log_filters(q))
        return {"items": items}

    def log_line(self, log_id: int) -> dict:
        try:
            return self.settings.store().get_log(log_id)
        except KeyError as exc:
            raise ApiError(str(exc), HTTPStatus.NOT_FOUND) from exc

    def logs_stats(self, q: dict) -> dict:
        since = logs_mod.parse_when(q.get("since") or "7d")
        stats = self.settings.store().log_stats(since=since)
        return {**stats, "since": q.get("since") or "7d", "maintenance": logs_mod.maintenance_info(self.settings),
                "components": logs_mod.COMPONENTS, "levels": list(logs_mod.LEVELS),
                "agents": sorted(self.service.agents()), "tools": sorted(self.service.tools())}

    def logs_export(self, q: dict, fmt: str) -> tuple[str, str]:
        rows = logs_mod.collect(self.settings, self._log_filters(q), limit=int(q.get("limit") or 100_000),
                                archived=q.get("archived") in ("1", "true"))
        from datetime import datetime

        return logs_mod.export_text(rows, fmt), f"keel-logs-{datetime.now():%Y%m%d-%H%M}.{fmt}"

    def log_folders(self) -> dict:
        return {"folders": logs_mod.folders_info(self.settings), "about": logs_mod.FOLDERS,
                "logs_dir": str(self.settings.logs_dir)}

    def log_folder_zip(self, q: dict) -> tuple[bytes, str]:
        return logs_mod.folder_zip(self.settings, q.get("folder", ""), since=logs_mod.parse_when(q.get("since") or None),
                                   until=logs_mod.parse_when(q.get("until") or None),
                                   include_archives=q.get("archived", "1") in ("1", "true"))

    def log_download(self, kind: str, name: str) -> Path:
        try:
            return logs_mod.download_path(self.settings, kind, name)
        except ValueError as exc:
            raise ApiError(str(exc), HTTPStatus.NOT_FOUND) from exc

    def logs_prune(self) -> dict:
        return logs_mod.prune(self.settings)

    def logs_backup(self) -> dict:
        info = logs_mod.backup(self.settings)
        info.pop("path", None)  # no server paths in the browser
        return info

    def _sources(self) -> dict[str, Path]:
        return dict(self.settings.skill_sources())

    def _resolve(self, rel: str) -> tuple[str, Path, Path]:
        """API file path -> (source, that source's skills dir, absolute file path)."""
        source, rest = "local", rel
        if rel.startswith("@"):
            source, _, rest = rel[1:].partition("/")
        base = self._sources().get(source)
        if base is None:
            raise ApiError(f"No agent pack named {source}", HTTPStatus.NOT_FOUND)
        return source, base, _within(base, rest)

    def _skill_folder(self, name: str) -> Path:
        if not NAME_RE.match(name):
            raise ApiError("Invalid skill name")
        for _source, base in self.settings.skill_sources():
            if (base / name / "SKILL.md").exists():
                return base / name
        raise ApiError(f"No skill named {name}", HTTPStatus.NOT_FOUND)

    def list_skills(self) -> dict:
        seen, skills = set(), []
        for source, base in self.settings.skill_sources():
            for p in sorted(base.glob("*/SKILL.md")):
                if p.parent.name in seen or p.parent.name.startswith("_"):
                    continue
                seen.add(p.parent.name)
                skills.append(skill_summary(p.parent, source))
        return {"skills": skills, "skills_dir": str(self.skills_dir)}

    def read_skill_file(self, rel: str) -> dict:
        _, _, path = self._resolve(rel)
        if not path.is_file():
            raise ApiError("File not found", HTTPStatus.NOT_FOUND)
        return {"path": rel, "content": path.read_text(encoding="utf-8")}

    def _writable(self, source: str) -> None:
        if extensions.is_extension_source(source):
            raise ApiError(f"Agents from the {source} extension are read-only. Copy the agent to change it.",
                           HTTPStatus.FORBIDDEN)

    def write_skill_file(self, rel: str, content: str) -> dict:
        source, _, path = self._resolve(rel)
        self._writable(source)
        if not path.is_file():
            raise ApiError("File not found", HTTPStatus.NOT_FOUND)
        validate_skill_file(path, content)
        skill_folder = path.parent if path.name == "SKILL.md" else path.parent.parent
        backup = path.read_text(encoding="utf-8")
        path.write_text(content if content.endswith("\n") else content + "\n", encoding="utf-8")
        summary = skill_summary(skill_folder, source)
        if summary["error"]:  # e.g. a stage listed in SKILL.md no longer exists: undo
            path.write_text(backup, encoding="utf-8")
            raise ApiError(f"Not saved: {summary['error']}")
        return {"saved": rel, "skill": summary}

    def create_agent(self, name: str, title: str, description: str, destination: str = "local") -> dict:
        if not NAME_RE.match(name or ""):
            raise ApiError("Name must be lowercase words separated by hyphens, e.g. newsletter-agent")
        if not description:
            raise ApiError("A description is required")
        base = self._sources().get(destination or "local")
        if base is None:
            raise ApiError(f"No agent pack named {destination}")
        self._writable(destination or "local")
        if any((b / name).exists() for _, b in self.settings.skill_sources()):
            raise ApiError(f"{name} already exists")
        folder = base / name
        template = self.skills_dir.parent / "templates" / "agent"
        if not template.is_dir():
            raise ApiError(f"Agent template not found at {template}", HTTPStatus.INTERNAL_SERVER_ERROR)
        shutil.copytree(template, folder)
        meta, body = parse_frontmatter((folder / "SKILL.md").read_text(encoding="utf-8"))
        meta.update(name=name, description=description)
        meta["agent"]["title"] = title or name
        body = body.replace("# My New Agent", f"# {title or name}", 1)
        (folder / "SKILL.md").write_text(_dump_skill_md(meta, body), encoding="utf-8")
        return {"skill": skill_summary(folder, destination or "local")}

    def add_stage(self, skill: str, name: str, title: str) -> dict:
        folder = self._skill_folder(skill)
        if not NAME_RE.match(name or ""):
            raise ApiError("Stage name must be lowercase words separated by hyphens, e.g. research")
        skill_md = folder / "SKILL.md"
        meta, body = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
        stages = meta.setdefault("agent", {}).setdefault("stages", [])
        if name in stages:
            raise ApiError(f"Stage {name} already exists")
        number = len(stages) + 1
        filename = f"{number:02d}-{name}.md"
        (folder / "stages").mkdir(exist_ok=True)
        (folder / "stages" / filename).write_text(
            f"---\nname: {name}\ntitle: {json.dumps(title or name)}\noutput: {filename}\ncheckpoint: true\n---\n\n"
            "Goal: one sentence on what this stage decides or produces.\n\nProduce:\n1. ...\n\n"
            "End with **Open questions** for the owner.\n",
            encoding="utf-8",
        )
        stages.append(name)
        skill_md.write_text(_dump_skill_md(meta, body), encoding="utf-8")
        source = next(src for src, b in self.settings.skill_sources() if b / skill == folder)
        self._writable(source)
        return {"skill": skill_summary(folder, source), "file": f"{_prefix(source)}{skill}/stages/{filename}"}

    # -- runs (database) --------------------------------------------------------
    def _guard(self, fn, *args):
        try:
            return fn(*args)
        except ServiceError as exc:
            raise ApiError(str(exc), HTTPStatus.NOT_FOUND) from exc

    def list_runs(self) -> dict:
        return {"runs": self.service.list_runs(), "backend": self.settings.store().backend}

    def get_run(self, run_id: int) -> dict:
        run = self._guard(self.service.get_run, run_id)
        run["events"] = self.service.run_events(run_id)
        return run

    def read_run_document(self, run_id: int, name: str, version: int | None) -> dict:
        return self._guard(self.service.read_document, run_id, name, version)

    def save_run_document(self, run_id: int, name: str, content: str) -> dict:
        if not content.strip():
            raise ApiError("Document is empty")
        return self._guard(self.service.save_document, run_id, name, content)

    def packs(self) -> dict:
        return self.service.list_packs()

    def pack_action(self, action: str, body: dict) -> dict:
        try:
            if action == "add":
                return self.service.add_pack(body.get("source", ""))
            if action == "new":
                return self.service.new_pack(body.get("path", ""), body.get("name", ""), body.get("title", ""),
                                             body.get("description", ""), body.get("author", ""), body.get("license") or "Proprietary")
            name = body.get("name", "")
            if action == "update":
                return self.service.update_pack(name)
            if action == "sync":
                return self.service.sync_pack(name, body.get("message") or "Update agents")
            if action == "remove":
                return self.service.remove_pack(name, bool(body.get("force")))
        except ServiceError as exc:
            raise ApiError(str(exc)) from exc
        raise ApiError("Unknown action", HTTPStatus.NOT_FOUND)

    # -- tools
    def tools(self) -> dict:
        return {**self.service.list_tools(), "recent_runs": self.service.tool_runs(limit=15),
                "destinations": self.service.tool_destinations()}

    def tool(self, name: str) -> dict:
        return self._guard(self.service.get_tool, name)

    def tool_file(self, name: str, rel: str) -> dict:
        return self._guard(self.service.read_tool_file, name, rel)

    def run_tool(self, name: str, inputs: dict, confirm: bool) -> dict:
        if not isinstance(inputs, dict):
            raise ApiError("inputs must be an object")
        try:
            return self.service.run_tool(name, inputs, confirm)
        except ServiceError as exc:  # a failed run is still an answer the page shows
            return {"tool": name, "ok": False, "error": str(exc)}

    def set_secret(self, name: str, value: str) -> dict:
        try:
            return self.service.set_secret(name, value)
        except ServiceError as exc:
            raise ApiError(str(exc)) from exc

    def memory(self) -> dict:
        return self.service.memory_overview()

    def forget(self, memory_id: int) -> dict:
        return self._guard(self.service.forget, memory_id)

    def board(self) -> dict:
        return self.service.status_board()

    def dismiss_handoff(self, handoff_id: int, reason: str) -> dict:
        return self._guard(self.service.dismiss_handoff, handoff_id, reason)

    def desktop_info(self) -> dict:
        from .. import desktop

        return {
            "repo_dir": str(self.skills_dir.parent),
            "skills_dir": str(self.skills_dir),
            "config_path": str(desktop.config_path()),
            "installed": desktop.is_installed(),
            "extension_installed": desktop.extension_installed(),
            "snippet": desktop.snippet(self.settings),
            "codex_snippet": desktop.codex_snippet(self.settings),
            "backend": self.settings.store().backend,
            **self.app_info(),
        }

    # -- Mac app / extension helpers ----------------------------------------------
    def server_info(self) -> dict:
        """How to connect AI tools to this server (only when deployed with deploy/)."""
        base = paths.public_url()
        if not base:
            return {}
        token = os.environ.get("KEEL_MCP_TOKEN", "")
        return {
            "public_url": base,
            "mcp_url": f"{base}/mcp",
            "mcp_token": token,
            "connector_url": f"{base}/mcp/{token}" if token else "",
        }

    def _local_only(self, what: str) -> None:
        if paths.server_mode():
            raise ApiError(f"{what} only works when Keel runs on your own computer.", HTTPStatus.FORBIDDEN)

    def app_info(self) -> dict:
        exe = Path(sys.executable).resolve()
        return {
            "server_mode": paths.server_mode(),
            **self.server_info(),
            "app_mode": paths.app_mode(),
            "frozen": paths.is_frozen(),
            "platform": platform.system(),
            "home": str(paths.home()),
            # A frozen Mac app run from the DMG or Downloads moves later; Claude would lose it.
            "app_location_ok": not paths.is_frozen() or platform.system() != "Darwin" or str(exe).startswith("/Applications/"),
            "can_restart_claude": platform.system() == "Darwin" and not paths.server_mode(),
            "version": __version__,
            "app_name": extensions.app_name(),
        }

    # ------------------------------------------------------------------ remote connector
    def connector_info(self) -> dict:
        from .. import oauth

        url = paths.public_url() or (paths.share_info() or {}).get("url", "")
        return {"public_url": url, "mcp_url": f"{url}/mcp" if url else "", "server_mode": paths.server_mode(),
                "pending": oauth.pending(self.settings), "connected": oauth.connected(self.settings)}

    def connector_decide(self, code: str, approve: bool) -> dict:
        from .. import oauth

        try:
            return oauth.decide(self.settings, code, approve, caller="ui")
        except ValueError as exc:
            raise ApiError(str(exc)) from exc

    def connector_revoke(self, client_id: str) -> dict:
        from .. import oauth

        try:
            return oauth.revoke(self.settings, client_id, caller="ui")
        except ValueError as exc:
            raise ApiError(str(exc), HTTPStatus.NOT_FOUND) from exc

    def extensions_info(self) -> dict:
        return {"version": __version__, **extensions.info()}

    def extension_call(self, method: str, name: str, rest: str, q: dict, body: dict | None):
        for ext, m, pattern, handler in extensions.web_routes(self.settings):
            if ext.name != name or m != method:
                continue
            match = pattern.fullmatch(rest)
            if match:
                return handler(self.settings, match, q, body)
        raise ApiError("Not found", HTTPStatus.NOT_FOUND)

    def setup_status(self) -> dict:
        from .. import desktop

        profile = self.read_profile()
        return {
            **self.app_info(),
            "profile_filled": profile["filled"],
            "claude_connected": (any(r["source"] == "mcp" for r in self.service.list_runs()) if paths.server_mode()
                                 else desktop.is_installed() or desktop.extension_installed()),
            "runs": len(self.service.list_runs()),
            "agents": len(self.service.list_agents()),
        }

    def connect_claude(self) -> dict:
        from .. import desktop

        self._local_only("Connecting Claude Desktop automatically")
        if desktop.extension_installed():
            return {"connected": True, "note": "The Keel extension is already installed in Claude Desktop."}
        try:
            path, backup = desktop.install(self.settings)
        except ValueError as exc:
            raise ApiError(str(exc)) from exc
        return {"connected": True, "config_path": str(path), "backup": str(backup) if backup else None}

    def restart_claude(self) -> dict:
        self._local_only("Restarting Claude Desktop")
        if platform.system() != "Darwin":
            raise ApiError("Restarting Claude Desktop from here only works on macOS; quit and reopen it yourself.")
        subprocess.run(["osascript", "-e", 'quit app "Claude"'], check=False, timeout=20)
        subprocess.Popen(["/bin/sh", "-c", "sleep 2; open -a Claude"])
        return {"restarting": True}

    def read_profile(self) -> dict:
        path = self.settings.context_dir / "business-profile.md"
        content = path.read_text(encoding="utf-8") if path.exists() else ""
        # "Filled" = at least a business name was written after "- Name:".
        filled = bool(re.search(r"^- Name:[ \t]*\S", content, re.M))
        return {"path": str(path), "content": content, "filled": filled}

    def write_profile(self, content: str) -> dict:
        if not content.strip():
            raise ApiError("The profile is empty")
        path = self.settings.context_dir / "business-profile.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if content.endswith("\n") else content + "\n", encoding="utf-8")
        return self.read_profile()

    def save_skill_zip(self, name: str) -> dict:
        """For the Mac app's web view, which can't download files: save to ~/Downloads."""
        self._local_only("Saving to Downloads")
        folder = self._skill_folder(name)
        downloads = Path.home() / "Downloads"
        downloads.mkdir(exist_ok=True)
        target = downloads / f"{folder.name}.zip"
        target.write_bytes(package_skill_zip(folder))
        if platform.system() == "Darwin":
            subprocess.run(["open", "-R", str(target)], check=False)
        return {"saved": str(target)}

    def open_in_browser(self, url: str) -> dict:
        """Open one of our own pages (or claude.ai) in the user's normal browser."""
        self._local_only("Opening a browser")
        parsed = urlparse(url)
        local = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}
        if not (local or (parsed.scheme == "https" and parsed.hostname in {"claude.ai", "claude.com"})):
            raise ApiError("Only local or claude.ai links can be opened")
        paths.open_url(url)
        return {"opened": url}


def make_handler(api: Api):
    class Handler(BaseHTTPRequestHandler):
        server_version = "BusinessAgentsUI/0.1"

        def log_message(self, fmt, *args):  # quieter console
            if getattr(self.server, "quiet", False) or not self.path.startswith("/api/"):
                return
            super().log_message(fmt, *args)

        # -- guards: local only, and only our own page may write ----------------
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in ALLOWED_HOSTS

        def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None):
            self._status = status
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data, status: int = 200):
            self._send(status, json.dumps(data).encode(), "application/json")

        def _body(self) -> dict:
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ApiError("Expected application/json", HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            length = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(length) or b"{}")

        def _dispatch(self, method: str):
            """Route the request; log every change (POST/PUT/DELETE) and every failure."""
            if not self._host_ok():
                return self._send(403, b"Forbidden host", "text/plain")
            self._status, self._error, start = 200, "", time.monotonic()
            path = urlparse(self.path).path
            try:
                self._route(method)
            except Exception as exc:  # a bug: answer 500 and keep the traceback in the log
                log_id = api.settings.log.exception("web", "request_failed", exc, data={"method": method, "path": path},
                                                    caller="ui", duration_ms=int((time.monotonic() - start) * 1000))
                try:
                    self._json({"error": f"Something went wrong: {type(exc).__name__}: {exc}",
                                "log_id": log_id}, 500)
                except Exception:
                    pass
                return
            if path.startswith("/api/") and (method != "GET" or self._status >= 400):
                level = "info" if self._status < 400 else "warning"
                level = "debug" if method == "GET" and self._status == 404 else level
                api.settings.log.write(level, "web", f"{method} {_route_name(path)}", f"{method} {path} → {self._status}",
                                       caller="ui", data={"status": self._status, **({"error": self._error} if self._status >= 400 else {})},
                                       duration_ms=int((time.monotonic() - start) * 1000), **_route_context(path))

        def _route(self, method: str):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            path = url.path
            try:
                if method == "GET" and not path.startswith("/api/"):
                    return self._static(path)
                if path.startswith("/api/logs"):
                    return self._logs_route(method, path, q)
                if method == "GET" and path == "/api/connector":
                    return self._json(api.connector_info())
                if method == "POST" and path == "/api/connector/decide":
                    b = self._body()
                    return self._json(api.connector_decide(str(b.get("code", "")), bool(b.get("approve"))))
                if method == "POST" and path == "/api/connector/revoke":
                    return self._json(api.connector_revoke(str(self._body().get("client_id", ""))))
                if method == "GET" and path == "/api/extensions":
                    return self._json(api.extensions_info())
                if path.startswith("/api/ext/"):
                    name, _, rest = path.removeprefix("/api/ext/").partition("/")
                    body = self._body() if method in ("POST", "PUT") else None
                    return self._json(api.extension_call(method, name, rest, q, body))
                if method == "GET" and path == "/api/skills":
                    return self._json(api.list_skills())
                if method == "GET" and path == "/api/skill-file":
                    return self._json(api.read_skill_file(q.get("path", "")))
                if method == "PUT" and path == "/api/skill-file":
                    body = self._body()
                    return self._json(api.write_skill_file(body.get("path", ""), body.get("content", "")))
                if method == "POST" and path == "/api/agents":
                    b = self._body()
                    return self._json(api.create_agent(b.get("name", ""), b.get("title", ""), b.get("description", ""),
                                                       b.get("destination") or "local"), 201)
                m = re.fullmatch(r"/api/agents/([^/]+)/stages", path)
                if method == "POST" and m:
                    b = self._body()
                    return self._json(api.add_stage(unquote(m.group(1)), b.get("name", ""), b.get("title", "")), 201)
                m = re.fullmatch(r"/api/package/([^/]+)\.zip", path)
                if method == "GET" and m:
                    folder = api._skill_folder(unquote(m.group(1)))
                    data = package_skill_zip(folder)
                    return self._send(200, data, "application/zip",
                                      {"Content-Disposition": f'attachment; filename="{folder.name}.zip"'})
                if method == "GET" and path == "/api/runs":
                    return self._json(api.list_runs())
                m = re.fullmatch(r"/api/runs/(\d+)", path)
                if method == "GET" and m:
                    return self._json(api.get_run(int(m.group(1))))
                m = re.fullmatch(r"/api/runs/(\d+)/document", path)
                if method == "GET" and m:
                    version = int(q["version"]) if q.get("version", "").isdigit() else None
                    return self._json(api.read_run_document(int(m.group(1)), q.get("name", ""), version))
                if method == "PUT" and m:
                    b = self._body()
                    return self._json(api.save_run_document(int(m.group(1)), b.get("name", ""), b.get("content", "")))
                if method == "GET" and path == "/api/desktop":
                    return self._json(api.desktop_info())
                if method == "GET" and path == "/api/packs":
                    return self._json(api.packs())
                m = re.fullmatch(r"/api/packs/(add|new|update|sync|remove)", path)
                if method == "POST" and m:
                    return self._json(api.pack_action(m.group(1), self._body()))
                if method == "GET" and path == "/api/tools":
                    return self._json(api.tools())
                m = re.fullmatch(r"/api/tools/([a-z0-9-]+)", path)
                if method == "GET" and m:
                    return self._json(api.tool(m.group(1)))
                m = re.fullmatch(r"/api/tools/([a-z0-9-]+)/file", path)
                if method == "GET" and m:
                    return self._json(api.tool_file(m.group(1), q.get("path", "")))
                m = re.fullmatch(r"/api/tools/([a-z0-9-]+)/run", path)
                if method == "POST" and m:
                    b = self._body()
                    return self._json(api.run_tool(m.group(1), b.get("inputs") or {}, bool(b.get("confirm"))))
                if method == "POST" and path == "/api/secrets":
                    b = self._body()
                    return self._json(api.set_secret(str(b.get("name", "")), str(b.get("value", ""))))
                if method == "GET" and path == "/api/memory":
                    return self._json(api.memory())
                m = re.fullmatch(r"/api/memory/(\d+)", path)
                if method == "DELETE" and m:
                    return self._json(api.forget(int(m.group(1))))
                if method == "GET" and path == "/api/board":
                    return self._json(api.board())
                m = re.fullmatch(r"/api/handoffs/(\d+)/dismiss", path)
                if method == "POST" and m:
                    return self._json(api.dismiss_handoff(int(m.group(1)), self._body().get("reason", "")))
                if method == "GET" and path == "/api/setup":
                    return self._json(api.setup_status())
                if method == "POST" and path == "/api/desktop/connect":
                    self._body()
                    return self._json(api.connect_claude())
                if method == "POST" and path == "/api/desktop/restart":
                    self._body()
                    return self._json(api.restart_claude())
                if method == "GET" and path == "/api/profile":
                    return self._json(api.read_profile())
                if method == "PUT" and path == "/api/profile":
                    return self._json(api.write_profile(self._body().get("content", "")))
                m = re.fullmatch(r"/api/package/([^/]+)/save", path)
                if method == "POST" and m:
                    self._body()
                    return self._json(api.save_skill_zip(unquote(m.group(1))))
                if method == "POST" and path == "/api/open":
                    return self._json(api.open_in_browser(self._body().get("url", "")))
                raise ApiError("Not found", HTTPStatus.NOT_FOUND)
            except ApiError as exc:
                self._error = str(exc)
                self._json({"error": str(exc)}, exc.status)
            except json.JSONDecodeError:
                self._error = "Invalid JSON"
                self._json({"error": "Invalid JSON"}, 400)
            except ValueError as exc:  # bad filter values and the like
                self._error = str(exc)
                self._json({"error": str(exc)}, 400)

        def _logs_route(self, method: str, path: str, q: dict):
            if method == "GET" and path == "/api/logs":
                return self._json(api.logs_search(q))
            if method == "GET" and path == "/api/logs/tail":
                return self._json(api.logs_tail(q))
            if method == "GET" and path == "/api/logs/stats":
                return self._json(api.logs_stats(q))
            m = re.fullmatch(r"/api/logs/(\d+)", path)
            if method == "GET" and m:
                return self._json(api.log_line(int(m.group(1))))
            m = re.fullmatch(r"/api/logs/export\.(csv|jsonl)", path)
            if method == "GET" and m:
                text, name = api.logs_export(q, m.group(1))
                ctype = "text/csv; charset=utf-8" if m.group(1) == "csv" else "application/x-ndjson; charset=utf-8"
                return self._send(200, text.encode("utf-8"), ctype, {"Content-Disposition": f'attachment; filename="{name}"'})
            if method == "GET" and path == "/api/logs/folders":
                return self._json(api.log_folders())
            if method == "GET" and path == "/api/logs/folder.zip":
                data, name = api.log_folder_zip(q)
                return self._send(200, data, "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})
            m = re.fullmatch(r"/api/logs/download/(archive|backup|file)/(.+)", path)
            if method == "GET" and m:
                file = api.log_download(m.group(1), unquote(m.group(2)))
                return self._send(200, file.read_bytes(), "application/octet-stream",
                                  {"Content-Disposition": f'attachment; filename="{file.name}"'})
            if method == "POST" and path == "/api/logs/prune":
                self._body()
                return self._json(api.logs_prune())
            if method == "POST" and path == "/api/logs/backup":
                self._body()
                return self._json(api.logs_backup())
            raise ApiError("Not found", HTTPStatus.NOT_FOUND)

        def _static(self, path: str):
            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            base = STATIC_DIR
            if rel.startswith("ext/"):  # an extension's own files: /ext/<name>/<file>
                name, _, rel = rel.removeprefix("ext/").partition("/")
                ext = extensions.get(name)
                base = ext.static_dir if ext else None
                if base is None or not rel:
                    return self._send(404, b"Not found", "text/plain")
            file = _within(base, rel)
            if not file.is_file():
                return self._send(404, b"Not found", "text/plain")
            types = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml",
                     ".png": "image/png", ".json": "application/json"}
            self._send(200, file.read_bytes(), types.get(file.suffix, "application/octet-stream"))

        def do_GET(self):
            self._dispatch("GET")

        def do_PUT(self):
            self._dispatch("PUT")

        def do_POST(self):
            self._dispatch("POST")

        def do_DELETE(self):
            self._dispatch("DELETE")

    return Handler


def start_server(settings: Settings | None = None, host: str = "127.0.0.1", port: int = 8765) -> tuple[ThreadingHTTPServer, str]:
    """Start the UI in a background thread and return (server, url). Prints nothing, so it is
    safe inside the MCP server. If ``port`` is taken, a free port is used instead."""
    settings = settings or Settings()
    handler = make_handler(Api(settings))
    try:
        httpd = ThreadingHTTPServer((host, port), handler)
    except OSError:
        httpd = ThreadingHTTPServer((host, 0), handler)
    httpd.daemon_threads = True
    httpd.quiet = True  # type: ignore[attr-defined]
    threading.Thread(target=httpd.serve_forever, name="keel-ui", daemon=True).start()
    return httpd, f"http://localhost:{httpd.server_address[1]}"


def serve(settings: Settings | None = None, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    settings = settings or Settings()
    logs_mod.install(settings, "ui")
    settings.log.info("system", "server_started", f"Keel dashboard started on port {port}")
    logs_mod.start_maintenance(settings)
    extensions.on_start(settings, "ui")
    httpd = ThreadingHTTPServer((host, port), make_handler(Api(settings)))
    url = f"http://localhost:{port}"
    print(f"Keel UI running at {url}  (Ctrl-C to stop)")
    store = settings.store()
    print(f"Skills:   {settings.skills_dir}\nDatabase: {store.backend} ({store.engine.url.render_as_string(hide_password=True)})")
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
