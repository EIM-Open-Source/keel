# Extensions

An extension is a Python package that adds to Keel without changing Keel's code: MCP tools,
dashboard pages, bundled agents and tools, branding, and a hook that runs when Keel starts.
Use one for anything you want to keep in your own repository: a company's internal build, a
branded app built on Keel, or integrations that don't belong in the open-source project.

Packs ([agent-packs.md](agent-packs.md)) are for agents and tools written as files. Extensions
are for Python code that changes Keel itself: new MCP tools, new pages, branding.

## Making one

An extension is a module. Every attribute is optional.

```python
# acme_keel/__init__.py
from pathlib import Path

NAME = "acme"                      # lowercase-with-hyphens; used in URLs and log lines
TITLE = "Acme for Keel"
VERSION = "1.0.0"

BRANDING = {                       # the first extension that sets BRANDING wins
    "app_name": "Acme Desk",       # window title, dashboard header, MCP server title
    "tagline": "...",
    "accent": "#2f5d8a",           # replaces the dashboard's accent colour
    "logo": "/ext/acme/logo.svg",  # shown in the dashboard header
    "support_url": "https://...",
    "about": "...",
}

HERE = Path(__file__).parent
STATIC_DIR = HERE / "static"       # served at /ext/acme/<file>
PAGES = [                          # added to the dashboard's top bar
    {"id": "account", "title": "Account", "script": "/ext/acme/account.js"},
]

def skill_dirs(settings):          # bundled agents: folders of SKILL.md folders
    return [HERE / "skills"]

def tool_dirs(settings):           # bundled tools: folders of TOOL.md folders
    return [HERE / "tools"]

def register_mcp(server, settings, reported):
    @server.tool()
    @reported                      # logs the call and turns failures into readable errors
    def acme_account_status() -> dict:
        """What Claude sees as the tool's description."""
        return {"ok": True}

def web_routes(settings):          # mounted at /api/ext/acme/<path>
    def status(settings, match, query, body):
        return {"ok": True}
    return [("GET", r"status", status)]

def on_start(settings, process):   # once per process: "mcp", "app" or "ui"
    settings.log.info("system", "acme_started", "Acme extension ready")
```

Register it as an entry point in the extension's `pyproject.toml`:

```toml
[project.entry-points."keel.extensions"]
acme = "acme_keel"
```

Then `pip install` it into the same environment as Keel. `keel extensions` lists what loaded
and any problems.

### Dashboard pages

A page's script registers a function. Keel calls it with the page's element and a few helpers:

```js
// static/account.js
window.keelPages["acme/account"] = async (el, keel) => {
  const status = await keel.api("/api/ext/acme/status");
  el.innerHTML = `<h1>Account</h1><p>${keel.esc(JSON.stringify(status))}</p>`;
};
```

The helpers are `api` (fetch JSON; throws with the server's error), `esc` (escape HTML),
`toast`, `markdown` and `state`. The page lives at `#/ext/acme/account`.

### Rules

- Loading or calling an extension never stops Keel. Failures are logged (component `system`,
  event `extension_failed`, with the traceback) and shown by `keel extensions`.
- Agents from an extension are read-only in the dashboard; copy one to change it.
- Agents and tools keep the usual priority: your own come first, then packs, then extensions.
- Log through `settings.log` like Keel's own code (see [logging.md](logging.md)); never log
  secret values.
- Web handlers get the same guards as Keel's own API (localhost only, or behind the server's
  password). Anything that touches the local machine must refuse in server mode
  (`keel.paths.server_mode()`).
- Pin the Keel versions an extension works with (for example `keel>=0.1,<0.2`): the hooks above
  are kept stable within a minor version.

## Turning extensions off

`KEEL_EXTENSIONS=off` loads none. `KEEL_EXTENSIONS=acme_keel,other_module` loads the named
modules as well as the installed entry points (handy while developing).

## Building an app with an extension

`packaging/macos/keel.spec` builds the desktop app. Another product can reuse it with its own
name, icon and extensions bundled in:

| Variable | Meaning |
|---|---|
| `KEEL_BUILD_APP_NAME` | app name (default `Keel`) |
| `KEEL_BUILD_BUNDLE_ID` | macOS bundle identifier |
| `KEEL_BUILD_VERSION` | app version (default: Keel's) |
| `KEEL_BUILD_ICON` | `.icns` file |
| `KEEL_BUILD_COPYRIGHT` | shown in Finder's Get Info |
| `KEEL_BUILD_EXTENSIONS` | extension modules to bundle and load (comma-separated) |
| `DMG_NAME` | DMG file name prefix (`build_dmg.sh`) |

The spec writes `keel-build.json` into the app so the bundled extensions load without package
metadata. The app keeps Keel's per-user data folder, so it shares agents, runs and memory with
the Claude Desktop extension.

## Versions

Keel's version is in `pyproject.toml` and `keel.__version__` (a test keeps them equal). Every
release is tagged `vX.Y.Z`; `keel --version` prints it. See [CHANGELOG.md](../CHANGELOG.md).
