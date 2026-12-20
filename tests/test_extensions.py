"""Extensions: packages that add tools, pages, branding and agents without changing Keel."""

import json
import shutil
import sys
import textwrap
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
import threading
from pathlib import Path

import pytest

from keel import __version__, extensions
from keel.web.server import Api, ApiError, make_handler

from conftest import REPO

SAMPLE = '''
from pathlib import Path

NAME = "acme"
TITLE = "Acme for Keel"
VERSION = "9.9.9"
BRANDING = {"app_name": "Acme Desk", "accent": "#123456", "logo": "/ext/acme/logo.svg", "unknown": "x"}
HERE = Path(__file__).parent
STATIC_DIR = HERE / "static"
PAGES = [{"id": "license", "title": "License", "script": "/ext/acme/license.js"}, {"id": "Bad Id", "script": "x"}]
started = []

def skill_dirs(settings):
    return [HERE / "skills"]

def tool_dirs(settings):
    return [HERE / "missing"]

def register_mcp(server, settings, reported):
    @server.tool()
    @reported
    def acme_license_status() -> dict:
        """License status."""
        return {"licensed": True}

def web_routes(settings):
    return [("GET", r"license", lambda s, m, q, b: {"licensed": True, "q": q}),
            ("POST", r"echo/(\\d+)", lambda s, m, q, b: {"n": int(m.group(1)), "body": b}),
            ("GET", r"boom", lambda s, m, q, b: 1 / 0)]

def on_start(settings, process):
    started.append(process)
'''


@pytest.fixture
def sample(tmp_path, monkeypatch):
    pkg = tmp_path / "ext" / "acme_ext"
    (pkg / "static").mkdir(parents=True)
    (pkg / "__init__.py").write_text(SAMPLE)
    (pkg / "static" / "license.js").write_text("window.keelPages['acme/license'] = async (el) => {};")
    shutil.copytree(REPO / "templates" / "agent", pkg / "skills" / "acme-agent")
    monkeypatch.syspath_prepend(str(tmp_path / "ext"))
    monkeypatch.setenv("KEEL_EXTENSIONS", "acme_ext, no_such_module_xyz")
    sys.modules.pop("acme_ext", None)
    extensions.load(reload=True)
    yield sys.modules["acme_ext"]
    sys.modules.pop("acme_ext", None)


def test_off_by_default_in_tests():
    assert extensions.load(reload=True) == []
    assert extensions.branding()["app_name"] == "Keel"


def test_loads_branding_pages_and_reports_broken(sample):
    loaded = {e.name: e for e in extensions.load()}
    assert loaded["acme"].version == "9.9.9" and not loaded["acme"].error
    assert "No module named" in loaded["no-such-module-xyz"].error
    b = extensions.branding()
    assert b["app_name"] == "Acme Desk" and b["accent"] == "#123456" and "unknown" not in b
    assert [p["id"] for p in loaded["acme"].pages()] == ["license"]  # the bad id is dropped


def test_skill_and_tool_sources(sample, settings):
    sources = dict(settings.skill_sources())
    assert sources["acme"] == Path(sample.__file__).parent / "skills"
    assert "acme" not in dict(settings.tool_sources())  # missing folders are skipped


def test_on_start_logs_failures_and_never_raises(sample, settings):
    extensions.on_start(settings, "ui")
    assert sample.started == ["ui"]
    rows, _ = settings.store().search_logs(event="extension_failed")
    assert any("no-such-module-xyz" in r["message"] for r in rows)
    sample.on_start = lambda s, p: 1 / 0
    extensions.on_start(settings, "mcp")  # must not raise
    assert any("on_start" in e for e in extensions.get("acme").errors)


def test_mcp_server_gets_extension_tools(sample, settings):
    import anyio
    from keel.mcp_server import build_server

    server = build_server(settings)
    tools = anyio.run(server.list_tools)
    names = {t.name for t in tools}
    assert "acme_license_status" in names and "list_agents" in names


def test_web_routes_static_and_read_only_agents(sample, settings):
    api = Api(settings)
    info = api.extensions_info()
    assert info["version"] == __version__ and info["branding"]["app_name"] == "Acme Desk"
    assert api.app_info()["app_name"] == "Acme Desk"
    with pytest.raises(ApiError, match="read-only"):
        api.write_skill_file("@acme/acme-agent/SKILL.md", "x")

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(api))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://localhost:{httpd.server_address[1]}"
    try:
        assert json.load(urllib.request.urlopen(base + "/api/ext/acme/license?x=1")) == {"licensed": True, "q": {"x": "1"}}
        req = urllib.request.Request(base + "/api/ext/acme/echo/7", data=b'{"a": 1}', method="POST",
                                     headers={"Content-Type": "application/json"})
        assert json.load(urllib.request.urlopen(req)) == {"n": 7, "body": {"a": 1}}
        assert b"keelPages" in urllib.request.urlopen(base + "/ext/acme/license.js").read()
        for path in ("/api/ext/acme/nope", "/api/ext/other/license", "/ext/acme/../__init__.py", "/ext/other/x.js"):
            with pytest.raises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(base + path)
            assert err.value.code in (403, 404), path
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(base + "/api/ext/acme/boom")
        assert err.value.code == 500 and "log_id" in json.load(err.value)
    finally:
        httpd.shutdown()


def test_version_is_single_sourced():
    text = (REPO / "pyproject.toml").read_text()
    assert f'version = "{__version__}"' in text


def test_cli_lists_extensions(sample, capsys):
    from keel.cli import main

    assert main(["extensions"]) == 0
    out = capsys.readouterr().out
    assert "Acme Desk" in out and "acme 9.9.9" in out and "no-such-module-xyz" in out
