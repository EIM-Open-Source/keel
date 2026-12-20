"""Cloud deployment: the scripts in deploy/ and the dashboard's server mode."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from keel.web.server import Api, ApiError

REPO = Path(__file__).resolve().parents[1]
DEPLOY = REPO / "deploy"
SCRIPTS = sorted(DEPLOY.glob("*.sh")) + sorted((DEPLOY / "helpers").glob("*.sh"))
TOKEN = "a" * 48


def bash(*args, env=None, **kw):
    return subprocess.run(["bash", *args], capture_output=True, text=True, cwd=REPO,
                          env={**os.environ, **(env or {})}, **kw)


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_scripts_parse(script):
    assert bash("-n", str(script)).returncode == 0


def test_shellcheck_clean():
    if not shutil.which("shellcheck"):
        pytest.skip("shellcheck not installed")
    r = subprocess.run(["shellcheck", "-S", "warning", *map(str, SCRIPTS)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def test_installer_installs_every_helper():
    helpers = {p.stem for p in (DEPLOY / "helpers").glob("*.sh")}
    listed = set(re.search(r"for helper in ([\w -]+); do", (DEPLOY / "install.sh").read_text()).group(1).split())
    assert helpers == listed


def render(site="agents.example.com", token=TOKEN, email=""):
    return bash(str(DEPLOY / "render-caddyfile.sh"), site, token, "$2a$14$hash", email)


def test_caddyfile_protects_dashboard_and_mcp():
    r = render(email="me@example.com")
    assert r.returncode == 0, r.stderr
    cf = r.stdout
    assert "email me@example.com" in cf and cf.count("agents.example.com {") == 1
    assert f"path /mcp/{TOKEN} /mcp/{TOKEN}/*" in cf
    assert "basic_auth" in cf and "admin $2a$14$hash" in cf
    assert "respond 404" in cf  # other /.well-known: no password prompt
    # MCP and OAuth go to Keel's MCP server, which checks every token itself (tests/test_remote_connector.py)
    assert re.search(r"@mcp path /mcp /mcp/\* /authorize /token /register /revoke /oauth/\*", cf)
    assert f'header_up Authorization "Bearer {TOKEN}"' in cf
    # everything else asks for the dashboard password
    assert re.search(r"handle \{\s+basic_auth", cf)
    if shutil.which("caddy"):
        f = DEPLOY.parent / ".pytest-Caddyfile"
        try:
            version = subprocess.run(["caddy", "version"], capture_output=True, text=True).stdout
            if re.match(r"v?2\.[0-7]\.", version):  # basic_auth was called basicauth before Caddy 2.8
                cf = cf.replace("basic_auth", "basicauth")
            f.write_text(cf.replace("agents.example.com", "http://localhost:18080"))
            assert subprocess.run(["caddy", "validate", "--config", str(f), "--adapter", "caddyfile"],
                                  capture_output=True).returncode == 0
        finally:
            f.unlink(missing_ok=True)


@pytest.mark.parametrize("token", ["short", "has space" * 8, "x" * 31, "a/b" * 20])
def test_caddyfile_rejects_weak_tokens(token):
    assert render(token=token).returncode != 0


def test_first_boot_script_is_valid_and_quotes_settings(tmp_path):
    env = {"DRY_RUN": "1", "DOMAIN": "x.example.com", "ACME_EMAIL": "a b@example.com", "BRANCH": "main"}
    r = bash("-c", "source deploy/common.sh; user_data", env=env)
    assert r.returncode == 0, r.stderr
    script = tmp_path / "ud.sh"
    script.write_text(r.stdout)
    assert bash("-n", str(script)).returncode == 0
    assert "ACME_EMAIL=a\\ b@example.com" in r.stdout
    assert "deploy/install.sh" in r.stdout and "echo done >" in r.stdout
    assert "[ -f /etc/keel/credentials.txt ] && exit 0" in r.stdout  # only installs once


@pytest.mark.parametrize("cloud,expect", [
    ("aws", ["aws ec2 run-instances", "authorize-security-group-ingress", "--port 443", "allocate-address"]),
    ("gcp", ["compute instances create", "ubuntu-2404-lts-amd64", "tcp:80\\,tcp:443", "addresses create"]),
    ("digitalocean", ["doctl compute droplet create", "ubuntu-24-04-x64", "firewall create"]),
])
def test_dry_run_up_and_down(cloud, expect, tmp_path):
    env = {"DRY_RUN": "1", "SSH_PUBLIC_KEY": str(tmp_path / "k.pub"), "GCP_PROJECT": "demo", "AWS_REGION": "us-east-1"}
    up = bash(f"deploy/{cloud}.sh", "up", env=env)
    assert up.returncode == 0, up.stderr
    for piece in expect:
        assert piece in up.stderr, piece
    down = bash(f"deploy/{cloud}.sh", "down", env=env)
    assert down.returncode == 0, down.stderr
    assert "delete" in down.stderr or "terminate" in down.stderr
    assert bash(f"deploy/{cloud}.sh", env=env).returncode == 1  # usage


# ---- server mode in the dashboard ---------------------------------------------------

@pytest.fixture
def server_api(tmp_path, settings, monkeypatch):
    shutil.copytree(REPO / "skills", tmp_path / "skills")
    settings.skills_dir = tmp_path / "skills"
    monkeypatch.setenv("KEEL_PUBLIC_URL", "https://agents.example.com/")
    monkeypatch.setenv("KEEL_MCP_TOKEN", TOKEN)
    return Api(settings)


def test_server_info_gives_connection_details(server_api):
    info = server_api.server_info()
    assert info["public_url"] == "https://agents.example.com"
    assert info["mcp_url"] == "https://agents.example.com/mcp"
    assert info["connector_url"] == f"https://agents.example.com/mcp/{TOKEN}"
    assert info["mcp_token"] == TOKEN


@pytest.mark.parametrize("call", [
    lambda a: a.connect_claude(),
    lambda a: a.restart_claude(),
    lambda a: a.save_skill_zip("blog-agent"),
    lambda a: a.open_in_browser("https://claude.ai"),
])
def test_server_refuses_actions_meant_for_a_laptop(server_api, call):
    with pytest.raises(ApiError) as err:
        call(server_api)
    assert err.value.status == 403


def test_open_dashboard_tool_returns_public_url(monkeypatch, settings):
    monkeypatch.setenv("KEEL_PUBLIC_URL", "https://agents.example.com")
    from keel import paths

    assert paths.server_mode() and paths.open_url("https://agents.example.com") is False
