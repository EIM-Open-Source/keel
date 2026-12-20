"""The tools layer: TOOL.md loading, inputs, secrets, command and http tools, packs, service, MCP, web."""

import json
import os
import stat
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from keel import tools as T
from keel.service import AgentService, ServiceError

REPO = Path(__file__).resolve().parents[1]
BUILTIN = ["csv-query", "fetch-page", "search-workspace", "slack-notify"]


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Keel's home in a temp folder, so secrets.env never touches the repo."""
    monkeypatch.setenv("KEEL_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    return tmp_path / "home"


def write_tool(folder: Path, name: str, front: str, body: str = "Use it well.", files: dict | None = None) -> Path:
    path = folder / name
    path.mkdir(parents=True)
    (path / "TOOL.md").write_text(f"---\nname: {name}\n{front.strip()}\n---\n\n{body}\n")
    for rel, content in (files or {}).items():
        (path / rel).write_text(content)
    return path


ECHO_PY = "import json, os, sys\ninputs = json.load(sys.stdin)\nprint(json.dumps({'inputs': inputs, 'env': sorted(os.environ)}))\n"


# ---------------------------------------------------------------------------- format
def test_builtin_tools_load_and_pass_checks():
    problems: list[str] = []
    tools = T.discover_tools(REPO / "tools", problems)
    assert sorted(tools) == BUILTIN and problems == []
    for name in BUILTIN:
        assert T.check_tool(REPO / "tools" / name) == [], name
    assert tools["slack-notify"].effects == "external" and tools["slack-notify"].kind == "http"
    assert tools["fetch-page"].kind == "command" and tools["fetch-page"].effects == "read"


@pytest.mark.parametrize("front,message", [
    ("description: x", "say how to run it"),
    ("command: [x]", "needs a description"),
    ("description: x\ncommand: [x]\neffects: maybe", "effects must be one of"),
    ("description: x\ncommand: [x]\nsecrets: [lowercase]", "secrets is a list"),
    ("description: x\ncommand: [x]\ninputs:\n  a: {type: date}", "unknown type"),
    ("description: x\ncommand: [x]\nhttp: {url: 'https://x'}", "not both"),
])
def test_bad_manifests_explain_the_fix(tmp_path, front, message):
    write_tool(tmp_path, "bad-tool", front)
    with pytest.raises(T.ToolError, match=message):
        T.load_tool(tmp_path / "bad-tool")


def test_broken_tool_does_not_hide_others_and_first_source_wins(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    write_tool(a, "good", "description: g\ncommand: [x]")
    write_tool(a, "broken", "command: [x]")
    write_tool(b, "good", "description: other\ncommand: [x]")
    problems: list[str] = []
    tools = T.discover_tools([("local", a), ("acme", b)], problems)
    assert list(tools) == ["good"] and tools["good"].description == "g"
    assert any("broken" in p for p in problems) and any("already used by local" in p for p in problems)


def test_check_catches_missing_files_and_undeclared_placeholders(tmp_path):
    write_tool(tmp_path, "t1", "description: x\ncommand: ['{python}', 'tool.py']")
    assert "not in the tool folder" in T.check_tool(tmp_path / "t1")[0]
    write_tool(tmp_path, "t2", "description: x\nhttp: {url: 'https://x/{input.q}', headers: {A: '{secret.KEY}'}}")
    problems = " ".join(T.check_tool(tmp_path / "t2"))
    assert "secret.KEY" in problems and "input.q" in problems


# ---------------------------------------------------------------------------- inputs
def test_inputs_are_checked_defaulted_and_coerced(tmp_path):
    write_tool(tmp_path, "t", """
description: x
command: [x]
inputs:
  q: {type: string, required: true}
  n: {type: integer, default: 5}
  flag: {type: boolean}
  mode: {type: string, enum: [a, b]}
""")
    tool = T.load_tool(tmp_path / "t")
    assert T.prepare_inputs(tool, {"q": "hi"}) == {"q": "hi", "n": 5}
    assert T.prepare_inputs(tool, {"q": "hi", "n": "7", "flag": "yes"}) == {"q": "hi", "n": 7, "flag": True}
    for bad, msg in [({}, "needs 'q'"), ({"q": "x", "zzz": 1}, "no input"), ({"q": "x", "n": "seven"}, "integer"),
                     ({"q": "x", "mode": "c"}, "one of"), ({"q": 3}, "string"), ({"q": "x", "n": True}, "integer")]:
        with pytest.raises(T.ToolError, match=msg):
            T.prepare_inputs(tool, bad)


# ---------------------------------------------------------------------------- secrets
def test_secrets_file_is_private_and_write_only(home):
    T.set_secret("MY_KEY", "s3cret")
    path = home / "secrets.env"
    assert T.get_secret("MY_KEY") == "s3cret"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert T.secret_status(["MY_KEY", "OTHER"]) == {"MY_KEY": True, "OTHER": False}
    T.set_secret("MY_KEY", "")
    assert T.get_secret("MY_KEY") is None
    with pytest.raises(T.ToolError):
        T.set_secret("bad name", "x")
    with pytest.raises(T.ToolError):
        T.set_secret("MY_KEY", "two\nlines")


# ---------------------------------------------------------------------------- command tools
def test_command_tool_gets_inputs_and_only_its_own_secrets(tmp_path, home, settings, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-leak")
    monkeypatch.setenv("OTHER_TOOL_KEY", "nope")
    T.set_secret("ECHO_KEY", "yes")
    write_tool(tmp_path, "echo", """
description: x
command: ["{python}", "tool.py"]
secrets: [ECHO_KEY]
inputs:
  q: {type: string}
""", files={"tool.py": ECHO_PY})
    out = T.run_tool(T.load_tool(tmp_path / "echo"), {"q": "hi"}, settings)["output"]
    assert out["inputs"] == {"q": "hi"}
    assert "ECHO_KEY" in out["env"] and "KEEL_HOME" in out["env"] and "KEEL_FILES_DIR" in out["env"]
    assert "ANTHROPIC_API_KEY" not in out["env"] and "OTHER_TOOL_KEY" not in out["env"]


def test_command_tool_errors_timeouts_and_plain_text(tmp_path, home, settings):
    write_tool(tmp_path, "boom", "description: x\ncommand: ['{python}', 'tool.py']",
               files={"tool.py": "import sys\nprint('bad thing happened', file=sys.stderr)\nsys.exit(2)\n"})
    with pytest.raises(T.ToolError, match="bad thing happened"):
        T.run_tool(T.load_tool(tmp_path / "boom"), {}, settings)
    write_tool(tmp_path, "slow", "description: x\ncommand: ['{python}', 'tool.py']\ntimeout: 1",
               files={"tool.py": "import time\ntime.sleep(5)\n"})
    with pytest.raises(T.ToolError, match="longer than 1s"):
        T.run_tool(T.load_tool(tmp_path / "slow"), {}, settings)
    write_tool(tmp_path, "text", "description: x\ncommand: ['{python}', 'tool.py']", files={"tool.py": "print('hello')\n"})
    assert T.run_tool(T.load_tool(tmp_path / "text"), {}, settings)["output"] == {"text": "hello\n"}


def test_missing_secret_and_external_confirmation(tmp_path, home, settings):
    write_tool(tmp_path, "poster", "description: x\neffects: external\nsecrets: [POST_KEY]\ncommand: ['{python}', 'tool.py']",
               files={"tool.py": "print('{\"sent\": true}')\n"})
    tool = T.load_tool(tmp_path / "poster")
    with pytest.raises(T.ToolError, match="never ask for them in chat"):
        T.run_tool(tool, {}, settings, confirm=True)
    T.set_secret("POST_KEY", "k")
    with pytest.raises(T.ToolError, match="confirm=true"):
        T.run_tool(tool, {}, settings)
    assert T.run_tool(tool, {}, settings, confirm=True)["output"] == {"sent": True}


def test_csv_query_reads_only_the_files_folder(home, settings):
    settings.files_dir.mkdir(parents=True)
    (settings.files_dir / "c.csv").write_text("Name;City\nAna;Austin\nBo;Denver\n")
    tool = T.load_tool(REPO / "tools" / "csv-query")
    assert T.run_tool(tool, {}, settings)["output"]["files"] == ["c.csv"]
    out = T.run_tool(tool, {"file": "c.csv", "where": {"city": "aus"}}, settings)["output"]
    assert out["rows"] == [{"Name": "Ana", "City": "Austin"}] and out["matched"] == 1
    with pytest.raises(T.ToolError, match="files folder"):
        T.run_tool(tool, {"file": "../secrets.env"}, settings)


def test_search_workspace_finds_documents_and_memory(home, settings):
    svc = AgentService(settings)
    run = svc.start_run("blog-agent", "Pricing post", "Explain our new pricing tiers")
    svc.remember("blog-agent", "lessons", "Owner prefers short paragraphs about pricing")
    out = svc.run_tool("search-workspace", {"query": "pricing"})["output"]
    places = {r["place"] for r in out["results"]}
    assert places == {"documents", "memory"}
    assert any(r.get("run_id") == run["run_id"] for r in out["results"])


# ---------------------------------------------------------------------------- http tools
class _Api(BaseHTTPRequestHandler):
    seen: list = []

    def _answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        _Api.seen.append({"method": self.command, "path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        if self.path.startswith("/fail"):
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b"bad key")
            return
        data = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _answer

    def log_message(self, *args):
        pass


@pytest.fixture
def api_url():
    _Api.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_http_tool_fills_inputs_and_secrets(tmp_path, home, settings, api_url):
    T.set_secret("API_KEY", "abc")
    write_tool(tmp_path, "crm", f"""
description: x
secrets: [API_KEY]
http:
  method: POST
  url: "{api_url}/contacts"
  headers: {{Authorization: "Bearer {{secret.API_KEY}}"}}
  query: {{email: "{{input.email}}", empty: "{{input.missing}}"}}
  body: {{count: "{{input.n}}", note: "n={{input.n}}"}}
inputs:
  email: {{type: string, required: true}}
  n: {{type: integer, default: 3}}
  missing: {{type: string}}
""")
    tool = T.load_tool(tmp_path / "crm")
    assert T.check_tool(tool.path) == []
    out = T.run_tool(tool, {"email": "a@b.co"}, settings)["output"]
    assert out == {"status": 200, "data": {"ok": True}}
    req = _Api.seen[-1]
    assert req["auth"] == "Bearer abc" and req["path"] == "/contacts?email=a%40b.co"
    assert json.loads(req["body"]) == {"count": 3, "note": "n=3"}  # a lone placeholder keeps its type


def test_http_tool_reports_service_errors(tmp_path, home, settings, api_url):
    write_tool(tmp_path, "bad", f"description: x\nhttp: {{url: '{api_url}/fail'}}")
    with pytest.raises(T.ToolError, match="403.*bad key"):
        T.run_tool(T.load_tool(tmp_path / "bad"), {}, settings)


# ---------------------------------------------------------------------------- service, packs, agents
def test_service_runs_and_logs_tools(home, settings):
    svc = AgentService(settings, source="mcp")
    names = [t["name"] for t in svc.list_tools()["tools"]]
    assert names == BUILTIN
    assert "blog-agent" in next(t for t in svc.list_tools()["tools"] if t["name"] == "fetch-page")["used_by"]
    svc.run_tool("csv-query", {})
    with pytest.raises(ServiceError):
        svc.run_tool("slack-notify", {"text": "hi"})
    runs = svc.tool_runs()
    assert [(r["tool"], r["ok"], r["caller"]) for r in runs] == [("slack-notify", False, "mcp"), ("csv-query", True, "mcp")]
    detail = svc.get_tool("slack-notify")
    assert detail["secrets_set"] == {"SLACK_WEBHOOK_URL": False} and detail["needs_confirm"]
    assert len(detail["recent_runs"]) == 1


def test_agents_get_their_tools_with_usage(settings):
    svc = AgentService(settings)
    blog = svc.get_agent("blog-agent")
    assert [t["name"] for t in blog["tools"]] == ["fetch-page", "search-workspace", "slack-notify"]
    assert all(t["usage"] for t in blog["tools"])
    run = svc.start_run("offer-agent", "t", "b")
    assert {t["name"] for t in run["tools"]} == {"fetch-page", "search-workspace", "csv-query"}
    assert svc.list_tools("daily-check-in")["tools"][0]["name"] == "search-workspace"


def test_every_tool_an_agent_lists_exists(settings):
    svc = AgentService(settings)
    tools = svc.tools()
    for agent in svc.agents().values():
        for name in agent.tools:
            assert name in tools, f"{agent.name} lists unknown tool {name}"


def test_validate_and_install_tool_into_a_pack(tmp_path, home, settings):
    svc = AgentService(settings)
    svc.new_pack(str(tmp_path / "acme-agents"), "acme-agents")
    files = {"TOOL.md": "---\nname: acme-hello\ndescription: Says hello\ncommand: ['{python}', 'tool.py']\n"
                        "inputs:\n  who: {type: string, required: true}\n---\n\nReturns a greeting.\n",
             "tool.py": "from keel.toolkit import run\n\ndef main(who):\n    return {'hello': who}\n\nrun(main)\n"}
    assert svc.validate_tool("acme-hello", files)["ok"]
    assert not svc.validate_tool("acme-hello", {"tool.py": "x", "../evil.py": "x"})["ok"]
    r = svc.install_tool("acme-agents", "acme-hello", files)
    assert Path(r["path"]) == (tmp_path / "acme-agents" / "tools" / "acme-hello").resolve()
    assert svc.tools()["acme-hello"].source == "acme-agents"
    assert svc.run_tool("acme-hello", {"who": "Ana"})["output"] == {"hello": "Ana"}
    assert svc.list_packs()["packs"][0]["tools"] == ["acme-hello"]
    with pytest.raises(ServiceError, match="already exists"):
        svc.install_tool("local", "acme-hello", files)


def test_a_pack_can_hold_only_tools(tmp_path, settings):
    from keel import packs

    pack = tmp_path / "tools-only"
    write_tool(pack / "tools", "tools-only-ping", "description: x\ncommand: [x]")
    (pack / "agent-pack.yaml").write_text("name: tools-only\n")
    packs.add_pack(settings.packs_dir, str(pack))
    svc = AgentService(settings)
    assert svc.tools()["tools-only-ping"].source == "tools-only"


def test_validate_agent_warns_about_unknown_tools(settings):
    files = {"SKILL.md": "---\nname: x-agent\ndescription: d\nagent:\n  stages: [one]\n  tools: [fetch-page, nope-tool]\n---\nBody\n",
             "stages/01-one.md": "---\nname: one\ntitle: One\n---\nDo it.\n"}
    warnings = AgentService(settings).validate_agent("x-agent", files)["warnings"]
    assert any("nope-tool" in w for w in warnings) and not any("fetch-page" in w for w in warnings)


# ---------------------------------------------------------------------------- CLI, web, app
def test_cli_scaffolds_tools_that_pass_checks(tmp_path, home, settings, capsys):
    from keel import cli

    settings.tools_dir = tmp_path / "mytools"
    for args in (["acme-one"], ["acme-two", "--http"]):
        path = cli.new_tool(settings, args[0], http="--http" in args)
        assert T.check_tool(path) == [], args


def test_web_api_tools_run_and_secrets(home, settings):
    from keel.web.server import Api

    api = Api(settings)
    assert [t["name"] for t in api.tools()["tools"]] == BUILTIN
    assert api.tool("fetch-page")["files"] == ["TOOL.md", "tool.py"]
    assert "def main" in api.tool_file("fetch-page", "tool.py")["content"]
    with pytest.raises(Exception):
        api.tool_file("fetch-page", "../csv-query/tool.py")
    assert api.run_tool("csv-query", {}, False)["ok"]
    failed = api.run_tool("slack-notify", {"text": "x"}, False)
    assert failed["ok"] is False and "SLACK_WEBHOOK_URL" in failed["error"]
    assert api.set_secret("SLACK_WEBHOOK_URL", "https://hooks.example/x") == {"secret": "SLACK_WEBHOOK_URL", "set": True}
    assert api.tool("slack-notify")["secrets_set"] == {"SLACK_WEBHOOK_URL": True}
    assert "hooks.example" not in json.dumps(api.tool("slack-notify"))  # values are never sent back


def test_app_binary_runs_python_tools(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("import sys, json\nprint(json.dumps({'args': sys.argv[1:]}))\n")
    out = subprocess.run([sys.executable, "-m", "keel.app", "python", str(script), "x"], capture_output=True, text=True)
    assert json.loads(out.stdout) == {"args": ["x"]}
