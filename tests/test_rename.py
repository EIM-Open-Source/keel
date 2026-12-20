"""The project was called Business Agents before Keel: old installs must keep working."""

import importlib
import json
import platform

import keel
from keel import desktop, paths


def test_old_env_vars_still_work(monkeypatch):
    monkeypatch.setenv("BUSINESS_AGENTS_MODEL", "claude-old")
    monkeypatch.delenv("KEEL_MODEL", raising=False)
    importlib.reload(keel)
    from keel.config import Settings

    assert Settings().model == "claude-old"
    monkeypatch.setenv("KEEL_MODEL", "claude-new")  # the new name wins
    assert Settings().model == "claude-new"


def test_old_data_folder_is_moved(monkeypatch, tmp_path):
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    old = tmp_path / "business-agents"
    (old / "skills" / "mine").mkdir(parents=True)
    assert paths.user_data_dir() == tmp_path / "keel"
    assert (tmp_path / "keel" / "skills" / "mine").is_dir() and not old.exists()
    assert paths.user_data_dir() == tmp_path / "keel"  # and nothing happens the second time


def test_old_database_file_is_moved(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "business-agents.db").write_text("db")
    (tmp_path / "data" / "business-agents.db-wal").write_text("wal")
    assert paths.database_file(tmp_path) == tmp_path / "data" / "keel.db"
    assert (tmp_path / "data" / "keel.db").read_text() == "db"
    assert (tmp_path / "data" / "keel.db-wal").read_text() == "wal"


def test_desktop_install_replaces_old_entry(tmp_path, settings):
    cfg = tmp_path / "claude_desktop_config.json"
    cfg.write_text(json.dumps({"mcpServers": {"business-agents": {"command": "x"}, "other": {"command": "y"}}}))
    assert not desktop.is_installed(cfg)
    desktop.install(settings, cfg)
    servers = json.loads(cfg.read_text())["mcpServers"]
    assert set(servers) == {"keel", "other"}
