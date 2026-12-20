"""Extensions: Python packages that add to Keel without changing its code.

An extension is a module, found through the ``keel.extensions`` entry point group of an
installed package, or named in ``KEEL_EXTENSIONS`` (comma-separated module names; useful in
frozen apps, which may not ship package metadata). ``KEEL_EXTENSIONS=off`` turns them all off.

Every attribute is optional (spec: docs/extensions.md):

    NAME = "acme"                    # lowercase-hyphen id (default: the entry point name)
    TITLE = "Acme for Keel"
    VERSION = "1.0.0"
    BRANDING = {"app_name": ..., "tagline": ..., "accent": "#hex", "logo": "/ext/acme/logo.svg",
                "support_url": ..., "about": ...}
    STATIC_DIR = Path(...)           # served at /ext/<name>/...
    PAGES = [{"id": "license", "title": "License", "script": "/ext/<name>/license.js"}]
    def skill_dirs(settings) -> list[Path]          # bundled agents (read-only in the dashboard)
    def tool_dirs(settings) -> list[Path]           # bundled tools
    def register_mcp(server, settings, reported)    # add MCP tools (wrap them with `reported`)
    def web_routes(settings) -> list[(method, path_regex, handler)]
        # mounted at /api/ext/<name>/<path>; handler(settings, match, query, body) -> JSON-able
    def on_start(settings, process)                 # once per process ("mcp", "app", "ui", "cli")

Loading or calling an extension never stops Keel: failures are logged (component "system",
event "extension_failed") and the extension is listed with its error.
"""

from __future__ import annotations

import importlib
import os
import re
import threading
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path

GROUP = "keel.extensions"
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
DEFAULT_BRANDING = {
    "app_name": "Keel",
    "tagline": "The agent structure under your AI tools",
    "accent": "",
    "logo": "",
    "support_url": "https://github.com/EIM-Open-Source/keel/issues",
    "about": "",
}

_lock = threading.Lock()
_loaded: list["Extension"] | None = None


@dataclass
class Extension:
    name: str
    module: object = None
    title: str = ""
    version: str = ""
    error: str = ""
    errors: list[str] = field(default_factory=list)

    def attr(self, name: str, default=None):
        return getattr(self.module, name, default) if self.module is not None else default

    def call(self, hook: str, *args, default=None):
        """Call an optional hook; a failure is recorded and logged, never raised."""
        fn = self.attr(hook)
        if not callable(fn):
            return default
        try:
            return fn(*args)
        except Exception as exc:
            self.errors.append(f"{hook}: {type(exc).__name__}: {exc}")
            settings = next((a for a in args if hasattr(a, "log") and hasattr(a, "store")), None)
            _log_failure(settings, self, hook, exc)
            return default

    @property
    def static_dir(self) -> Path | None:
        value = self.attr("STATIC_DIR")
        return Path(value) if value else None

    def pages(self) -> list[dict]:
        out = []
        for page in self.attr("PAGES") or []:
            if isinstance(page, dict) and NAME_RE.match(str(page.get("id", ""))) and page.get("script"):
                out.append({"id": page["id"], "title": str(page.get("title") or page["id"]),
                            "script": str(page["script"]), "extension": self.name})
        return out

    def as_dict(self) -> dict:
        return {"name": self.name, "title": self.title, "version": self.version,
                "error": self.error, "errors": list(self.errors), "pages": self.pages()}


def _log_failure(settings, ext: Extension, hook: str, exc: BaseException) -> None:
    try:
        if settings is not None:
            settings.log.exception("system", "extension_failed", exc, data={"extension": ext.name, "hook": hook})
    except Exception:
        pass


def build_info() -> dict:
    """keel-build.json, written by packaging/macos/keel.spec into a frozen app ({} elsewhere)."""
    from . import paths

    if not paths.is_frozen():
        return {}
    try:
        import json

        return json.loads((paths.resources_dir() / "keel-build.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def _candidates() -> list[tuple[str, str]]:
    """(name, module path) pairs, from KEEL_EXTENSIONS and installed entry points."""
    setting = os.environ.get("KEEL_EXTENSIONS", "").strip()
    if setting.lower() in ("off", "none", "0"):
        return []
    found: list[tuple[str, str]] = []
    modules = [m.strip() for m in setting.split(",")]
    modules += build_info().get("extensions") or []
    for module in filter(None, modules):
        found.append((module.split(".")[0].replace("_", "-"), module))
    try:
        for ep in metadata.entry_points(group=GROUP):
            found.append((ep.name, ep.value.split(":")[0]))
    except Exception:
        pass
    return found


def load(reload: bool = False) -> list[Extension]:
    """The extensions for this process (loaded once; ``reload`` for tests)."""
    global _loaded
    with _lock:
        if _loaded is not None and not reload:
            return _loaded
        result: list[Extension] = []
        seen: set[str] = set()
        for fallback, module_path in _candidates():
            if module_path in seen:
                continue
            seen.add(module_path)
            try:
                module = importlib.import_module(module_path)
            except Exception as exc:
                result.append(Extension(name=fallback, error=f"{type(exc).__name__}: {exc}"))
                continue
            name = str(getattr(module, "NAME", "") or fallback)
            if not NAME_RE.match(name):
                result.append(Extension(name=fallback, error=f"invalid NAME {name!r}"))
                continue
            if any(e.name == name for e in result):
                continue
            result.append(Extension(name=name, module=module, title=str(getattr(module, "TITLE", "") or name),
                                    version=str(getattr(module, "VERSION", "") or "")))
        _loaded = result
        return result


def active() -> list[Extension]:
    return [e for e in load() if e.module is not None]


def get(name: str) -> Extension | None:
    return next((e for e in active() if e.name == name), None)


def branding() -> dict:
    """Keel's branding, overridden by the first extension that sets BRANDING."""
    out = dict(DEFAULT_BRANDING)
    for ext in active():
        value = ext.attr("BRANDING")
        if isinstance(value, dict):
            out.update({k: str(v) for k, v in value.items() if k in DEFAULT_BRANDING and v})
            break
    return out


def app_name() -> str:
    return branding()["app_name"]


def _dirs(hook: str, settings) -> list[tuple[str, Path]]:
    out = []
    for ext in active():
        for path in ext.call(hook, settings, default=[]) or []:
            if Path(path).is_dir():
                out.append((ext.name, Path(path)))
    return out


def skill_dirs(settings) -> list[tuple[str, Path]]:
    return _dirs("skill_dirs", settings)


def tool_dirs(settings) -> list[tuple[str, Path]]:
    return _dirs("tool_dirs", settings)


def is_extension_source(source: str) -> bool:
    return any(e.name == source for e in active())


def register_mcp(server, settings, reported) -> None:
    for ext in active():
        ext.call("register_mcp", server, settings, reported)


def web_routes(settings) -> list[tuple[Extension, str, re.Pattern, object]]:
    """(extension, METHOD, compiled pattern for the path after /api/ext/<name>/, handler)."""
    out = []
    for ext in active():
        for route in ext.call("web_routes", settings, default=[]) or []:
            try:
                method, pattern, handler = route
                out.append((ext, str(method).upper(), re.compile(pattern), handler))
            except Exception as exc:
                ext.errors.append(f"web_routes: bad route {route!r}: {exc}")
    return out


def on_start(settings, process: str) -> None:
    for ext in load():
        if ext.error:
            try:
                settings.log.error("system", "extension_failed", f"Extension {ext.name} did not load: {ext.error}",
                                   data={"extension": ext.name})
            except Exception:
                pass
            continue
        ext.call("on_start", settings, process)
        try:
            settings.log.info("system", "extension_loaded", f"Extension {ext.name} {ext.version} loaded".strip(),
                              data={"extension": ext.name, "version": ext.version, "process": process})
        except Exception:
            pass


def info() -> dict:
    return {"branding": branding(), "extensions": [e.as_dict() for e in load()]}
