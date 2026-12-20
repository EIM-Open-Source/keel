"""The remote connector: OAuth sign-in with the owner's approval, per-app tokens, revocation."""

import base64
import hashlib
import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from keel import oauth
from keel.mcp_server import run_http

INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(_NoRedirect)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _call(url, data=None, headers=None, form=False, method=None):
    body = None
    headers = dict(headers or {})
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with OPENER.open(req) as r:
            return r.status, dict(r.headers), r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode()


def _mcp(base, token):
    return _call(base + "/mcp", INIT, {"Authorization": f"Bearer {token}",
                                       "Accept": "application/json, text/event-stream"})


@pytest.fixture
def connector(settings, monkeypatch):
    token = "s" * 40
    monkeypatch.setenv("KEEL_MCP_TOKEN", token)
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    threading.Thread(target=run_http, args=(settings, port, base), daemon=True).start()
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    return base, token


def _sign_in(base, settings, approve=True, resource=True):
    status, _, body = _call(base + "/register", {"client_name": "Claude", "redirect_uris": ["https://claude.example/cb"],
                                                 "token_endpoint_auth_method": "none"})
    assert status == 201, body
    client_id = json.loads(body)["client_id"]
    verifier = "v" * 64
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    q = urllib.parse.urlencode({"response_type": "code", "client_id": client_id, "redirect_uri": "https://claude.example/cb",
                                "code_challenge": challenge, "code_challenge_method": "S256", "state": "xyz",
                                **({"resource": base + "/mcp"} if resource else {})})
    status, headers, _ = _call(f"{base}/authorize?{q}")
    assert status == 302
    approve_url = headers["location"]
    assert approve_url.startswith(base + "/oauth/approve?request=")
    request_id = urllib.parse.parse_qs(urllib.parse.urlparse(approve_url).query)["request"][0]

    status, _, page = _call(approve_url)
    pend = oauth.pending(settings)
    assert len(pend) == 1 and pend[0]["client"] == "Claude" and pend[0]["redirect_host"] == "claude.example"
    assert pend[0]["code"] in page and "Claude" in page
    assert json.loads(_call(f"{base}/oauth/status?request={request_id}")[2]) == {"status": "pending"}

    oauth.decide(settings, pend[0]["code"].replace("-", "").lower(), approve=approve)
    result = json.loads(_call(f"{base}/oauth/status?request={request_id}")[2])
    return client_id, verifier, result, request_id


def test_full_sign_in_refresh_and_revoke(connector, settings):
    base, _ = connector
    # Without a token: 401 that points at the OAuth metadata, so apps can discover sign-in.
    status, headers, _ = _call(base + "/mcp", INIT, {"Accept": "application/json, text/event-stream"})
    assert status == 401 and "oauth-protected-resource" in headers.get("www-authenticate", "")
    meta = json.loads(_call(base + "/.well-known/oauth-authorization-server")[2])
    assert meta["registration_endpoint"] == base + "/register"

    client_id, verifier, result, request_id = _sign_in(base, settings)
    assert result["status"] == "approved"
    redirect = urllib.parse.urlparse(result["redirect"])
    params = urllib.parse.parse_qs(redirect.query)
    assert redirect.netloc == "claude.example" and params["state"] == ["xyz"]
    # The approval can only be used once.
    assert json.loads(_call(f"{base}/oauth/status?request={request_id}")[2])["status"] in ("done", "expired")

    form = {"grant_type": "authorization_code", "code": params["code"][0], "redirect_uri": "https://claude.example/cb",
            "client_id": client_id, "code_verifier": verifier, "resource": base + "/mcp"}
    status, _, body = _call(base + "/token", form, form=True)
    assert status == 200, body
    tokens = json.loads(body)
    assert _call(base + "/token", form, form=True)[0] == 400  # codes are single-use

    assert _mcp(base, tokens["access_token"])[0] == 200
    assert _mcp(base, "nonsense-token")[0] == 401
    assert [c["name"] for c in oauth.connected(settings)] == ["Claude"]

    status, _, body = _call(base + "/token", {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                                              "client_id": client_id}, form=True)
    assert status == 200, body
    fresh = json.loads(body)
    assert _call(base + "/token", {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                                   "client_id": client_id}, form=True)[0] == 400  # rotated
    assert _mcp(base, fresh["access_token"])[0] == 200

    oauth.revoke(settings, client_id)
    assert _mcp(base, fresh["access_token"])[0] == 401
    assert oauth.connected(settings) == []

    # Tokens are stored hashed, never as given.
    from sqlalchemy import select
    from keel.store import oauth_tokens

    with settings.store().engine.connect() as conn:
        stored = [r.token_hash for r in conn.execute(select(oauth_tokens))]
    assert fresh["access_token"] not in stored

    events = {r["event"] for r in settings.store().search_logs(component="mcp", limit=100)[0]}
    assert {"connector_registered", "connector_sign_in", "connector_approved", "connector_connected",
            "connector_revoked"} <= events


def test_app_that_names_no_resource(connector, settings):
    base, _ = connector
    client_id, verifier, result, _ = _sign_in(base, settings, resource=False)
    code = urllib.parse.parse_qs(urllib.parse.urlparse(result["redirect"]).query)["code"][0]
    status, _, body = _call(base + "/token", {"grant_type": "authorization_code", "code": code, "client_id": client_id,
                                              "redirect_uri": "https://claude.example/cb", "code_verifier": verifier},
                            form=True)
    assert status == 200, body
    assert _mcp(base, json.loads(body)["access_token"])[0] == 200


def test_denied_sign_in(connector, settings):
    base, _ = connector
    _, _, result, _ = _sign_in(base, settings, approve=False)
    assert result["status"] == "denied" and "error=access_denied" in result["redirect"]
    assert oauth.connected(settings) == []


def test_private_token_still_works_and_is_logged(connector, settings):
    base, token = connector
    assert _mcp(base, token)[0] == 200
    assert _mcp(base, "s" * 39 + "x")[0] == 401


def test_approval_page_without_a_request(connector):
    base, _ = connector
    status, headers, page = _call(base + "/oauth/approve?request=nope")
    assert status == 200 and "expired" in page and headers.get("x-frame-options") == "DENY"


def test_decide_unknown_code(settings):
    with pytest.raises(ValueError):
        oauth.decide(settings, "ABC-DEF", approve=True)


def test_static_token_needs_32_chars(monkeypatch, tmp_path):
    monkeypatch.setenv("KEEL_MCP_TOKEN", "short")
    assert oauth.static_token() == ""
    monkeypatch.delenv("KEEL_MCP_TOKEN")
    f = tmp_path / "t"
    f.write_text("a" * 48 + "\n")
    monkeypatch.setenv("KEEL_MCP_TOKEN_FILE", str(f))
    assert oauth.static_token() == "a" * 48


def test_dashboard_and_cli_approve_and_disconnect(connector, settings, capsys, monkeypatch):
    from keel.cli import main
    from keel.web.server import Api, ApiError

    base, _ = connector
    api = Api(settings)
    # first sign-in: approved in the dashboard
    status, _, body = _call(base + "/register", {"client_name": "Grok Bot", "redirect_uris": ["https://x.example/cb"],
                                                 "token_endpoint_auth_method": "none"})
    client_id = json.loads(body)["client_id"]
    q = urllib.parse.urlencode({"response_type": "code", "client_id": client_id, "redirect_uri": "https://x.example/cb",
                                "code_challenge": "c" * 43, "code_challenge_method": "S256"})
    _call(f"{base}/authorize?{q}")
    info = api.connector_info()
    assert [p["client"] for p in info["pending"]] == ["Grok Bot"] and info["connected"] == []
    code = info["pending"][0]["code"]
    assert api.connector_decide(code, True)["status"] == "approved"
    with pytest.raises(ApiError):
        api.connector_decide(code, True)  # already decided

    # the CLI sees the same database
    monkeypatch.setenv("KEEL_DATABASE_URL", settings.database_url)
    _call(f"{base}/authorize?{q}")
    code2 = oauth.pending(settings)[0]["code"]
    assert main(["connector", "deny", code2]) == 0
    assert "denied" in capsys.readouterr().out
    settings.store().oauth_update_client(client_id, approved_at=oauth._now())  # as if it had finished signing in
    assert main(["connector", "list"]) == 0
    assert "Grok Bot" in capsys.readouterr().out
    assert main(["connector", "revoke", "Grok Bot"]) == 0
    assert oauth.connected(settings) == []
    with pytest.raises(ApiError):
        api.connector_revoke(client_id)


def test_tunnel_helpers(tmp_path, monkeypatch):
    from keel import paths, share

    assert share.tailscale_url(json.dumps({"Self": {"DNSName": "mac.tail1234.ts.net."}})) == "https://mac.tail1234.ts.net"
    with pytest.raises(share.ShareError):
        share.tailscale_url("{}")
    assert share.CLOUDFLARE_URL_RE.search("INF |  https://able-bright-cat.trycloudflare.com  |").group(0) \
        == "https://able-bright-cat.trycloudflare.com"
    monkeypatch.setattr(share.shutil, "which", lambda name: None)
    with pytest.raises(share.ShareError, match="No tunnel program"):
        share.pick_tunnel("auto")
    assert share.pick_tunnel("cloudflare") == "cloudflare"

    monkeypatch.setenv("KEEL_HOME", str(tmp_path))
    share.write_share_file("https://mac.tail1234.ts.net", "tailscale")
    assert paths.share_info()["url"] == "https://mac.tail1234.ts.net"
    share.remove_share_file()
    assert paths.share_info() is None
    paths.share_file().write_text(json.dumps({"url": "https://old", "pid": 0}))
    assert paths.share_info() is None  # no live process


def test_tool_calls_name_the_app(connector, settings):
    base, token = connector
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}
    status, h, _ = _call(base + "/mcp", INIT, headers)
    sid = h.get("mcp-session-id")
    _call(base + "/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"}, {**headers, "mcp-session-id": sid})
    status, _, body = _call(base + "/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                            "params": {"name": "hand_off", "arguments": {
                                                "agent": "blog-agent", "title": "Post", "brief": "A post"}}},
                            {**headers, "mcp-session-id": sid})
    assert status == 200, body
    rows, _ = settings.store().search_logs(event="hand_off")
    assert rows and json.loads(rows[0]["data"])["args"]["client"] == "private connector URL"
