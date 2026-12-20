import json

from keel import desktop


def test_install_adds_server_and_keeps_others(settings, tmp_path):
    config = tmp_path / "claude_desktop_config.json"
    config.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}))
    path, backup = desktop.install(settings, config)
    data = json.loads(path.read_text())
    assert data["theme"] == "dark" and "other" in data["mcpServers"]
    entry = data["mcpServers"]["keel"]
    assert entry["args"] == ["-m", "keel.mcp_server"]
    assert entry["env"]["KEEL_DATABASE_URL"] == settings.database_url
    assert backup.exists() and "keel" not in backup.read_text()
    assert desktop.is_installed(config)


def test_install_creates_missing_config(settings, tmp_path):
    config = tmp_path / "Claude" / "claude_desktop_config.json"
    path, backup = desktop.install(settings, config)
    assert backup is None and desktop.is_installed(path)
