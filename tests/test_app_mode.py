"""App mode: per-user data folder, seeding, the setup/connect APIs, and the .mcpb build."""

import json
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

from business_agents import desktop, paths
from business_agents.config import Settings
from business_agents.web.server import Api, ApiError, start_server

REPO = Path(__file__).resolve().parents[1]
N_AGENTS = sum("\nagent:" in p.read_text() for p in (REPO / "skills").glob("*/SKILL.md"))


@pytest.fixture
def app_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("BUSINESS_AGENTS_APP_MODE", "1")
    monkeypatch.setenv("BUSINESS_AGENTS_HOME", str(home))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))
    for var in ("BUSINESS_AGENTS_SKILLS_DIR", "BUSINESS_AGENTS_CONTEXT_DIR", "BUSINESS_AGENTS_DATABASE_URL", "BUSINESS_AGENTS_RUNS_DIR"):
        monkeypatch.delenv(var, raising=False)
    return home


def test_seed_home_copies_defaults_once(app_home):
    added = paths.seed_home()
    assert "skills/blog-agent" in added and "context/business-profile.md" in added
    profile = app_home / "context" / "business-profile.md"
    assert "Copy this file" not in profile.read_text()
    profile.write_text("# Mine\n- Name: Acme\n")
    (app_home / "skills" / "blog-agent" / "SKILL.md").write_text("edited")
    assert paths.seed_home() == []  # user edits are never overwritten
    assert profile.read_text().startswith("# Mine")
    assert (app_home / "skills" / "blog-agent" / "SKILL.md").read_text() == "edited"


def test_settings_follow_app_home(app_home):
    s = Settings()
    assert s.skills_dir == app_home / "skills"
    assert s.database_url == f"sqlite:///{app_home / 'data' / 'business-agents.db'}"
    assert s.runs_dir == app_home / "exports"


def test_setup_profile_and_connect(app_home):
    paths.seed_home()
    api = Api(Settings())
    status = api.setup_status()
    assert status["app_mode"] and not status["profile_filled"] and not status["claude_connected"]
    assert status["agents"] == N_AGENTS

    api.write_profile(api.read_profile()["content"].replace("- Name:", "- Name: Acme Bookkeeping", 1))
    assert api.setup_status()["profile_filled"]
    with pytest.raises(ApiError):
        api.write_profile("  ")

    result = api.connect_claude()
    config = json.loads(Path(result["config_path"]).read_text())
    assert config["mcpServers"]["business-agents"]["args"] == ["-m", "business_agents.mcp_server"]
    assert api.setup_status()["claude_connected"]


def test_frozen_entry_points_at_app(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "/Applications/Business Agents.app/Contents/MacOS/Business Agents")
    assert desktop.server_entry() == {"command": sys.executable, "args": ["mcp"]}


def test_extension_detected(app_home):
    folder = desktop.config_path().parent / "Claude Extensions" / "local.mcpb.eim.business-agents"
    folder.mkdir(parents=True)
    assert desktop.extension_installed()
    assert Api(Settings()).connect_claude()["note"]  # doesn't add a duplicate server


def test_open_in_browser_only_allows_local_or_claude(settings, monkeypatch):
    opened = []
    monkeypatch.setattr(paths, "open_url", lambda url: opened.append(url) or True)
    api = Api(settings)
    api.open_in_browser("http://localhost:8765/#/runs")
    api.open_in_browser("https://claude.ai/download")
    with pytest.raises(ApiError):
        api.open_in_browser("https://example.com/")
    with pytest.raises(ApiError):
        api.open_in_browser("file:///etc/passwd")
    assert opened == ["http://localhost:8765/#/runs", "https://claude.ai/download"]


def test_start_server_is_quiet_and_falls_back_to_free_port(settings, capsys):
    first, url1 = start_server(settings, port=0)
    port = first.server_address[1]
    second, url2 = start_server(settings, port=port)  # taken -> picks another
    try:
        assert url1 != url2
        assert json.load(urllib.request.urlopen(url2 + "/api/setup"))["agents"] == N_AGENTS
        assert capsys.readouterr().out == ""
    finally:
        first.shutdown()
        second.shutdown()


def test_mcpb_stage(tmp_path):
    subprocess.run([sys.executable, str(REPO / "packaging" / "build_mcpb.py"), "--stage-only", "--build-dir", str(tmp_path / "ext")],
                   check=True, capture_output=True)
    ext = tmp_path / "ext"
    manifest = json.loads((ext / "manifest.json").read_text())
    assert manifest["server"]["type"] == "uv" and manifest["server"]["entry_point"] == "src/server.py"
    assert (ext / "src" / "server.py").exists() and (ext / "src" / "business_agents" / "mcp_server.py").exists()
    assert (ext / "resources" / "skills" / "blog-agent" / "SKILL.md").exists()
    assert "mcp>=" in (ext / "pyproject.toml").read_text()
    # The manifest's tool list must match what the server really offers.
    from business_agents.mcp_server import build_server
    import asyncio

    real = {t.name for t in asyncio.run(build_server(Settings()).list_tools())}
    assert {t["name"] for t in manifest["tools"]} == real
