"""Tools: the standard way to give agents abilities — reach outside services, search data, run code.

A tool is a folder with a ``TOOL.md``, the same idea as an agent's ``SKILL.md``::

    tools/
      fetch-page/
        TOOL.md        # frontmatter: what it is, its inputs, how to run it; body: how to use it well
        tool.py        # the code (command tools only)

Two kinds:

* **command** — any program. Keel sends the inputs as JSON on stdin and reads JSON from stdout
  (plain text is wrapped as ``{"text": ...}``). Python, Node, a shell script or a compiled
  binary all work. ``{python}`` in the command means Keel's own Python, so tools can
  ``import keel`` (see ``keel.toolkit`` for a three-line helper).
* **http** — a call to a web API, described in TOOL.md; no code at all. ``{input.x}`` and
  ``{secret.X}`` are filled in.

Tools come from your tools folder (which starts with the built-in ones) and from the ``tools/``
folder of every installed pack, so private tools live in a private git repo next to private
agents. Each tool declares its ``effects`` (read / write / external) and the ``secrets`` it
needs; a tool only ever sees the secrets it declares, and ``external`` tools (which send or
publish something outside) only run with ``confirm`` — after the owner has said yes.

The full format is in docs/tools.md.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from . import paths
from .skills import parse_frontmatter

TOOL_FILE = "TOOL.md"
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
SECRET_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
EFFECTS = {
    "read": "only looks things up",
    "write": "changes things inside Keel (runs, memory, files)",
    "external": "sends, posts or changes something outside Keel — needs the owner's OK every time",
}
TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}
MAX_OUTPUT = 200_000  # bytes of output kept from a tool
DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 600


class ToolError(ValueError):
    """The tool could not be found, loaded or run (the message says what to fix)."""


@dataclass
class ToolInput:
    name: str
    type: str = "string"
    description: str = ""
    required: bool = False
    default: object = None
    enum: list | None = None

    def as_dict(self) -> dict:
        d = {"name": self.name, "type": self.type, "description": self.description, "required": self.required}
        if self.default is not None:
            d["default"] = self.default
        if self.enum:
            d["enum"] = self.enum
        return d


@dataclass
class Tool:
    name: str
    title: str
    description: str
    path: Path
    kind: str  # command | http
    effects: str = "read"
    inputs: list[ToolInput] = field(default_factory=list)
    secrets: list[str] = field(default_factory=list)
    command: list[str] = field(default_factory=list)
    http: dict = field(default_factory=dict)
    timeout: int = DEFAULT_TIMEOUT
    usage: str = ""  # the markdown body: when and how to use it
    source: str = "local"
    meta: dict = field(default_factory=dict)

    def summary(self) -> dict:
        return {"name": self.name, "title": self.title, "description": self.description, "kind": self.kind,
                "effects": self.effects, "source": self.source, "secrets": self.secrets,
                "inputs": [i.as_dict() for i in self.inputs]}

    def details(self) -> dict:
        return {**self.summary(), "usage": self.usage, "timeout": self.timeout, "path": str(self.path),
                "needs_confirm": self.effects == "external"}


# ---------------------------------------------------------------------------- loading
def load_tool(path: Path) -> Tool:
    path = Path(path)
    manifest = path / TOOL_FILE
    if not manifest.exists():
        raise ToolError(f"{path} has no {TOOL_FILE}")
    try:
        meta, body = parse_frontmatter(manifest.read_text(encoding="utf-8"))
    except Exception as exc:  # YAML errors
        raise ToolError(f"{path.name}/{TOOL_FILE}: frontmatter is not valid YAML ({exc})") from exc
    name = meta.get("name")
    if name != path.name:
        raise ToolError(f"{path.name}/{TOOL_FILE}: name {name!r} must match the folder name")
    if not NAME_RE.match(name):
        raise ToolError(f"{name}: tool names are lowercase words with hyphens, e.g. crm-lookup")
    if not meta.get("description"):
        raise ToolError(f"{name}: needs a description (the AI reads it to decide when to use the tool)")

    if meta.get("command") and meta.get("http"):
        raise ToolError(f"{name}: give either command or http, not both")
    if meta.get("command"):
        kind, command = "command", meta["command"]
        if isinstance(command, str):
            command = command.split()
        if not isinstance(command, list) or not all(isinstance(c, str) for c in command) or not command:
            raise ToolError(f"{name}: command must be a list like [\"{{python}}\", \"tool.py\"]")
    elif meta.get("http"):
        kind, command = "http", []
        http = meta["http"]
        if not isinstance(http, dict) or not http.get("url"):
            raise ToolError(f"{name}: http needs at least a url")
    else:
        raise ToolError(f"{name}: say how to run it: a command (any program) or an http call")

    effects = meta.get("effects", "read")
    if effects not in EFFECTS:
        raise ToolError(f"{name}: effects must be one of {', '.join(EFFECTS)}")
    secrets = meta.get("secrets") or []
    if not isinstance(secrets, list) or not all(isinstance(s, str) and SECRET_RE.match(s) for s in secrets):
        raise ToolError(f"{name}: secrets is a list of names like SLACK_WEBHOOK_URL")

    inputs = []
    for key, spec in (meta.get("inputs") or {}).items():
        spec = spec if isinstance(spec, dict) else {"description": str(spec)}
        if spec.get("type", "string") not in TYPES:
            raise ToolError(f"{name}: input {key!r} has unknown type {spec.get('type')!r}; use {', '.join(TYPES)}")
        inputs.append(ToolInput(name=str(key), type=spec.get("type", "string"), description=str(spec.get("description", "")),
                                required=bool(spec.get("required", False)), default=spec.get("default"),
                                enum=spec.get("enum")))
    try:
        timeout = min(int(meta.get("timeout", DEFAULT_TIMEOUT)), MAX_TIMEOUT)
    except (TypeError, ValueError):
        raise ToolError(f"{name}: timeout is a number of seconds") from None

    return Tool(name=name, title=str(meta.get("title") or name), description=str(meta["description"]), path=path,
                kind=kind, effects=effects, inputs=inputs, secrets=secrets, command=command,
                http=meta.get("http") or {}, timeout=timeout, usage=body, meta=meta)


ToolSources = Path | list[tuple[str, Path]]


def discover_tools(sources: ToolSources, problems: list[str] | None = None) -> dict[str, Tool]:
    """Every tool in the given folders; earlier sources win name clashes (noted in ``problems``)."""
    sources = [("local", Path(sources))] if isinstance(sources, (str, Path)) else sources
    tools: dict[str, Tool] = {}
    for source, folder in sources:
        for manifest in sorted(Path(folder).glob(f"*/{TOOL_FILE}")):
            if manifest.parent.name.startswith(("_", ".")):
                continue
            if manifest.parent.name in tools:
                if problems is not None:
                    problems.append(f"{source}: tool {manifest.parent.name!r} skipped — the name is already used by "
                                    f"{tools[manifest.parent.name].source}")
                continue
            try:
                tool = load_tool(manifest.parent)
            except ToolError as exc:
                if problems is not None:  # one broken tool must not hide the others
                    problems.append(f"{source}: {exc}")
                continue
            tool.source = source
            tools[tool.name] = tool
    return tools


def check_tool(path: Path) -> list[str]:
    """Problems with a tool folder (empty list = fine). Loads it and checks its files exist."""
    try:
        tool = load_tool(path)
    except ToolError as exc:
        return [str(exc)]
    problems = []
    if tool.kind == "command":
        for part in tool.command[1:]:
            if re.search(r"\.(py|js|mjs|ts|sh|rb)$", part) and not (path / part).exists():
                problems.append(f"{tool.name}: command mentions {part}, which is not in the tool folder")
    for placeholder in re.findall(r"\{secret\.([A-Za-z0-9_]+)\}", json.dumps(tool.http)):
        if placeholder not in tool.secrets:
            problems.append(f"{tool.name}: uses {{secret.{placeholder}}} but does not list it under secrets")
    known = {i.name for i in tool.inputs}
    for placeholder in re.findall(r"\{input\.([A-Za-z0-9_]+)\}", json.dumps(tool.http)):
        if placeholder not in known:
            problems.append(f"{tool.name}: uses {{input.{placeholder}}} but has no input of that name")
    if not tool.usage.strip():
        problems.append(f"{tool.name}: add a short body to TOOL.md saying when to use it and what it returns")
    return problems


# ---------------------------------------------------------------------------- secrets
def secrets_file() -> Path:
    """Secrets live in <home>/secrets.env (KEY=value lines, readable only by you) or the environment."""
    return paths.home() / "secrets.env"


def _read_secrets_file() -> dict[str, str]:
    out = {}
    try:
        for line in secrets_file().read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                out[key.strip()] = value.strip()
    except OSError:
        pass
    return out


def get_secret(name: str) -> str | None:
    return os.environ.get(name) or _read_secrets_file().get(name) or None


def secret_status(names: list[str]) -> dict[str, bool]:
    return {n: bool(get_secret(n)) for n in names}


def set_secret(name: str, value: str) -> None:
    """Save (or with an empty value, remove) a secret in secrets.env. Values are never returned."""
    if not SECRET_RE.match(name or ""):
        raise ToolError("Secret names are capitals, digits and underscores, e.g. SLACK_WEBHOOK_URL")
    if "\n" in value or "\r" in value:
        raise ToolError("A secret must be one line")
    values = _read_secrets_file()
    if value:
        values[name] = value.strip()
    else:
        values.pop(name, None)
    path = secrets_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "# Secrets for Keel tools. Keep this file private; it is never shown in the dashboard.\n"
    text += "".join(f"{k}={v}\n" for k, v in sorted(values.items()))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


# ---------------------------------------------------------------------------- running
def prepare_inputs(tool: Tool, inputs: dict | None) -> dict:
    """Check inputs against the tool's declaration and fill in defaults."""
    inputs = dict(inputs or {})
    known = {i.name: i for i in tool.inputs}
    unknown = sorted(set(inputs) - set(known))
    if unknown:
        raise ToolError(f"{tool.name} has no input(s) {', '.join(unknown)}; it takes: {', '.join(known) or 'nothing'}")
    for spec in tool.inputs:
        if spec.name not in inputs or inputs[spec.name] is None:
            if spec.required:
                raise ToolError(f"{tool.name} needs {spec.name!r}: {spec.description}")
            if spec.default is not None:
                inputs[spec.name] = spec.default
            continue
        value = inputs[spec.name]
        if spec.type in ("integer", "number") and isinstance(value, str):
            try:  # forms and CLIs send text
                value = int(value) if spec.type == "integer" else float(value)
            except ValueError:
                raise ToolError(f"{tool.name}: {spec.name} must be a {spec.type}") from None
        if spec.type == "boolean" and isinstance(value, str):
            value = value.lower() in ("1", "true", "yes", "on")
        expected = TYPES[spec.type]
        if not isinstance(value, expected) or (spec.type in ("integer", "number") and isinstance(value, bool)):
            raise ToolError(f"{tool.name}: {spec.name} must be a {spec.type}")
        if spec.enum and value not in spec.enum:
            raise ToolError(f"{tool.name}: {spec.name} must be one of {spec.enum}")
        inputs[spec.name] = value
    return inputs


def missing_secrets(tool: Tool) -> list[str]:
    return [n for n, ok in secret_status(tool.secrets).items() if not ok]


def python_command() -> list[str]:
    """How to start Keel's own Python (the app binary has a built-in one)."""
    return [sys.executable, "python"] if paths.is_frozen() else [sys.executable]


_PASS_ENV = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "COMSPEC",
             "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
             "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS")


def tool_env(tool: Tool, settings) -> dict[str, str]:
    """A small environment: basics, where Keel's data is, and only the secrets the tool declares."""
    env = {k: v for k, v in os.environ.items() if k in _PASS_ENV}
    env.update({
        "KEEL_HOME": str(paths.home()),
        "KEEL_DATABASE_URL": settings.database_url,
        "KEEL_CONTEXT_DIR": str(settings.context_dir),
        "KEEL_FILES_DIR": str(settings.files_dir),
        "KEEL_TOOL": tool.name,
        "PYTHONIOENCODING": "utf-8",
    })
    if paths.app_mode():
        env["KEEL_APP_MODE"] = "1"
    for name in tool.secrets:
        value = get_secret(name)
        if value:
            env[name] = value
    return env


def _run_command(tool: Tool, inputs: dict, settings) -> object:
    cmd: list[str] = []
    for part in tool.command:
        cmd.extend(python_command() if part == "{python}" else [part])
    try:
        proc = subprocess.run(cmd, cwd=tool.path, input=json.dumps(inputs), capture_output=True, text=True,
                              timeout=tool.timeout, env=tool_env(tool, settings), encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise ToolError(f"{tool.name}: could not start {cmd[0]!r}; is it installed?") from None
    except subprocess.TimeoutExpired:
        raise ToolError(f"{tool.name} took longer than {tool.timeout}s and was stopped") from None
    out = proc.stdout[:MAX_OUTPUT]
    if proc.returncode != 0:
        detail = (proc.stderr.strip() or out.strip() or f"exit code {proc.returncode}").splitlines()
        raise ToolError(f"{tool.name} failed: {' / '.join(detail[-3:])[:1000]}")
    try:
        return json.loads(out) if out.strip() else {}
    except json.JSONDecodeError:
        return {"text": out}


_PLACEHOLDER = re.compile(r"\{(input|secret)\.([A-Za-z0-9_]+)\}")


def _fill(value, inputs: dict, secrets: dict):
    """Fill {input.x} / {secret.X} in strings, lists and dicts. A string that is exactly one
    placeholder keeps the input's type (numbers stay numbers in JSON bodies)."""
    if isinstance(value, dict):
        return {k: _fill(v, inputs, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, inputs, secrets) for v in value]
    if not isinstance(value, str):
        return value

    def lookup(kind: str, key: str):
        return inputs.get(key, "") if kind == "input" else secrets.get(key, "")

    whole = _PLACEHOLDER.fullmatch(value)
    if whole:
        return lookup(*whole.groups())
    return _PLACEHOLDER.sub(lambda m: str(lookup(*m.groups())), value)


def _run_http(tool: Tool, inputs: dict) -> object:
    secrets = {n: get_secret(n) or "" for n in tool.secrets}
    spec = _fill(tool.http, inputs, secrets)
    method = str(spec.get("method", "GET")).upper()
    url = str(spec["url"])
    if not url.startswith(("https://", "http://")):
        raise ToolError(f"{tool.name}: url must start with https:// (check its secrets are set)")
    headers = {"User-Agent": "Keel tool (+https://github.com/EIM-Open-Source/keel)", **(spec.get("headers") or {})}
    query = spec.get("query")
    if query:
        from urllib.parse import urlencode

        url += ("&" if "?" in url else "?") + urlencode({k: v for k, v in query.items() if v not in ("", None)})
    data = None
    body = spec.get("body")
    if body == "inputs":
        body = inputs
    if body is not None and method != "GET":
        data = json.dumps(body).encode()
        headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, method=method, headers={k: str(v) for k, v in headers.items()})
    try:
        with urllib.request.urlopen(request, timeout=tool.timeout) as resp:
            raw = resp.read(MAX_OUTPUT)
            status, ctype = resp.status, resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        detail = exc.read(2000).decode(errors="replace").strip()
        raise ToolError(f"{tool.name}: the service answered {exc.code} {exc.reason}" + (f": {detail[:500]}" if detail else "")) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ToolError(f"{tool.name}: could not reach the service ({reason})") from None
    text = raw.decode(errors="replace")
    if "json" in ctype:
        try:
            return {"status": status, "data": json.loads(text)}
        except json.JSONDecodeError:
            pass
    return {"status": status, "text": text}


def run_tool(tool: Tool, inputs: dict | None, settings, confirm: bool = False) -> dict:
    """Run a tool. Returns {"ok": True, "output": ...} or raises ToolError with what to fix."""
    inputs = prepare_inputs(tool, inputs)
    missing = missing_secrets(tool)
    if missing:
        raise ToolError(f"{tool.name} needs secret(s) {', '.join(missing)}. The owner adds them in the dashboard "
                        f"(Tools → {tool.name}) or with `keel tool secret {missing[0]}`; never ask for them in chat.")
    if tool.effects == "external" and not confirm:
        raise ToolError(f"{tool.name} sends or changes something outside Keel. Show the owner exactly what will be "
                        "sent, and only after they say yes, run it again with confirm=true.")
    if tool.kind == "command":
        return {"ok": True, "output": _run_command(tool, inputs, settings)}
    return {"ok": True, "output": _run_http(tool, inputs)}


def timed_run(tool: Tool, inputs: dict | None, settings, confirm: bool = False) -> tuple[dict, int]:
    start = time.monotonic()
    try:
        return run_tool(tool, inputs, settings, confirm), int((time.monotonic() - start) * 1000)
    except ToolError as exc:
        exc.duration_ms = int((time.monotonic() - start) * 1000)  # type: ignore[attr-defined]
        raise
