"""The remote connector: OAuth for Keel's MCP server over the internet.

Apps such as Claude (custom connectors), ChatGPT and always-on assistants connect to
``https://<public address>/mcp``. They register themselves (dynamic client registration),
then send the owner's browser to /authorize. Keel shows an approval page with a short code;
the owner approves that code in the dashboard (Connect page) or with ``keel connector approve``.
Only then does the app get a token. Every app gets its own tokens, which the owner can revoke.

* Access tokens last a day, refresh tokens 90 days and are rotated on every use.
* Only a SHA-256 of each token is stored (store.py: oauth_* tables).
* The older private token (``KEEL_MCP_TOKEN`` / ``KEEL_MCP_TOKEN_FILE``, the connector URL
  /mcp/<token> on cloud servers) keeps working as client "token-url".
* Nothing here talks to anything but the database, so the dashboard (a separate process)
  approves requests by writing to it.

Spec: docs/remote-connector.md.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

SCOPE = "keel"
ACCESS_TTL = 24 * 3600
REFRESH_TTL = 90 * 24 * 3600
CODE_TTL = 300
REQUEST_TTL = 600
MAX_PENDING = 20
STATIC_CLIENT = "token-url"
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ts(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


def short_code() -> str:
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))
    return f"{raw[:3]}-{raw[3:]}"


def normalize_code(code: str) -> str:
    raw = "".join(c for c in code.upper() if c.isalnum())
    return f"{raw[:3]}-{raw[3:]}" if len(raw) == 6 else code.strip().upper()


def static_token() -> str:
    """The private connector token (cloud servers), if one is configured."""
    value = os.environ.get("KEEL_MCP_TOKEN", "").strip()
    path = os.environ.get("KEEL_MCP_TOKEN_FILE", "").strip()
    if not value and path:
        try:
            value = Path(path).read_text(encoding="utf-8").strip()
        except OSError:
            value = ""
    return value if len(value) >= 32 else ""


class KeelOAuthProvider:
    """OAuthAuthorizationServerProvider backed by Keel's database."""

    def __init__(self, settings, public_url: str):
        self.settings = settings
        self.store = settings.store()
        self.public_url = public_url.rstrip("/")
        self._touched: dict[str, float] = {}

    # ------------------------------------------------------------------ clients
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        row = self.store.oauth_get_client(client_id)
        if not row or row["revoked_at"]:
            return None
        return OAuthClientInformationFull.model_validate_json(row["info"])

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        name = (client_info.client_name or "An app")[:200]
        self.store.oauth_save_client(client_info.client_id, name, client_info.model_dump_json())
        self.settings.log.info("mcp", "connector_registered", f"{name} registered to connect", caller="oauth",
                               data={"client_id": client_info.client_id, "client": name,
                                     "redirect_uris": [str(u) for u in client_info.redirect_uris or []]})

    # ------------------------------------------------------------------ authorize: wait for the owner
    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        self.store.oauth_delete_expired()
        if len(self.store.oauth_list_requests()) >= MAX_PENDING:
            from mcp.server.auth.provider import AuthorizeError

            raise AuthorizeError("temporarily_unavailable", "Too many sign-in requests are waiting for approval.")
        request_id = secrets.token_urlsafe(24)
        code = short_code()
        stored = {
            "redirect_uri": str(params.redirect_uri),
            "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
            "state": params.state,
            "code_challenge": params.code_challenge,
            "scopes": params.scopes or [SCOPE],
            "resource": params.resource,
        }
        self.store.oauth_create_request(request_id, code, client.client_id, json.dumps(stored),
                                        _now() + timedelta(seconds=REQUEST_TTL))
        self.settings.log.info("mcp", "connector_sign_in", f"{client.client_name or 'An app'} asked to connect (code {code})",
                               caller="oauth", data={"client_id": client.client_id, "client": client.client_name, "code": code})
        return f"{self.public_url}/oauth/approve?request={request_id}"

    def finish(self, request_id: str) -> dict:
        """Called by the approval page while it waits: {"status": ..., "redirect": url when decided}."""
        req = self.store.oauth_get_request(request_id)
        if not req or (_ts(req["expires_at"]) or 0) < time.time():
            return {"status": "expired"}
        params = json.loads(req["params"])
        if req["status"] == "denied":
            self.store.oauth_set_request_status(request_id, "done", only_from="denied")
            return {"status": "denied", "redirect": construct_redirect_uri(
                params["redirect_uri"], error="access_denied", error_description="The owner did not approve this app.",
                state=params.get("state"))}
        if req["status"] != "approved" or not self.store.oauth_set_request_status(request_id, "done", only_from="approved"):
            return {"status": req["status"] if req["status"] != "approved" else "done"}
        code = secrets.token_urlsafe(32)
        self.store.oauth_put_token(_hash(code), "code", req["client_id"], json.dumps({**params, "subject": "owner"}),
                                   _now() + timedelta(seconds=CODE_TTL))
        return {"status": "approved", "redirect": construct_redirect_uri(params["redirect_uri"], code=code,
                                                                        state=params.get("state"))}

    # ------------------------------------------------------------------ codes and tokens
    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str):
        row = self.store.oauth_get_token(_hash(authorization_code), "code")
        if not row or row["client_id"] != client.client_id:
            return None
        d = json.loads(row["data"])
        return AuthorizationCode(code=authorization_code, scopes=d["scopes"], expires_at=_ts(row["expires_at"]),
                                 client_id=row["client_id"], code_challenge=d["code_challenge"],
                                 redirect_uri=d["redirect_uri"],
                                 redirect_uri_provided_explicitly=d["redirect_uri_provided_explicitly"],
                                 resource=d.get("resource"), subject=d.get("subject"))

    def _issue(self, client_id: str, scopes: list[str], resource: str | None) -> OAuthToken:
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(40)
        # Keel issues tokens only for its own MCP endpoint; apps that don't name a resource get that.
        data = json.dumps({"scopes": scopes, "resource": resource or f"{self.public_url}/mcp"})
        self.store.oauth_put_token(_hash(access), "access", client_id, data, _now() + timedelta(seconds=ACCESS_TTL))
        self.store.oauth_put_token(_hash(refresh), "refresh", client_id, data, _now() + timedelta(seconds=REFRESH_TTL))
        return OAuthToken(access_token=access, expires_in=ACCESS_TTL, scope=" ".join(scopes), refresh_token=refresh)

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code) -> OAuthToken:
        if not self.store.oauth_delete_token(_hash(authorization_code.code)):  # one use only
            raise TokenError("invalid_grant", "authorization code already used")
        self.store.oauth_update_client(client.client_id, approved_at=_now())
        self.settings.log.info("mcp", "connector_connected", f"{client.client_name or client.client_id} connected",
                               caller="oauth", data={"client_id": client.client_id, "client": client.client_name})
        return self._issue(client.client_id, authorization_code.scopes, authorization_code.resource)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str):
        row = self.store.oauth_get_token(_hash(refresh_token), "refresh")
        if not row or row["client_id"] != client.client_id:
            return None
        d = json.loads(row["data"])
        exp = _ts(row["expires_at"])
        return RefreshToken(token=refresh_token, client_id=row["client_id"], scopes=d["scopes"],
                            expires_at=int(exp) if exp else None, resource=d.get("resource"), subject="owner")

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token, scopes: list[str]) -> OAuthToken:
        if not self.store.oauth_delete_token(_hash(refresh_token.token)):
            raise TokenError("invalid_grant", "refresh token already used")
        return self._issue(client.client_id, scopes or refresh_token.scopes, refresh_token.resource)

    async def load_access_token(self, token: str) -> AccessToken | None:
        fixed = static_token()
        if fixed and secrets.compare_digest(token, fixed):
            return AccessToken(token=token, client_id=STATIC_CLIENT, scopes=[SCOPE], subject="owner",
                               resource=f"{self.public_url}/mcp")
        row = self.store.oauth_get_token(_hash(token), "access")
        if not row:
            return None
        if time.time() - self._touched.get(row["client_id"], 0) > 300:  # last-used, at most every 5 minutes
            self._touched[row["client_id"]] = time.time()
            self.store.oauth_update_client(row["client_id"], last_used_at=_now())
        d = json.loads(row["data"])
        exp = _ts(row["expires_at"])
        return AccessToken(token=token, client_id=row["client_id"], scopes=d["scopes"],
                           expires_at=int(exp) if exp else None, resource=d.get("resource"), subject="owner")

    async def revoke_token(self, token) -> None:
        self.store.oauth_delete_token(_hash(token.token))


# ---------------------------------------------------------------------- owner actions (dashboard, CLI)
def pending(settings) -> list[dict]:
    return [{"id": r["id"], "code": r["code"], "client": r["name"], "client_id": r["client_id"],
             "redirect_host": _host(json.loads(r["params"])["redirect_uri"]), "created_at": r["created_at"],
             "expires_at": r["expires_at"]} for r in settings.store().oauth_list_requests()]


def connected(settings) -> list[dict]:
    return [{"client_id": c["client_id"], "name": c["name"], "approved_at": c["approved_at"],
             "last_used_at": c["last_used_at"],
             "redirect_hosts": sorted({_host(str(u)) for u in json.loads(c["info"]).get("redirect_uris") or []})}
            for c in settings.store().oauth_list_clients()]


def _host(url: str) -> str:
    from urllib.parse import urlparse

    return urlparse(url).netloc or url


def _find(settings, code_or_id: str) -> dict:
    code = normalize_code(code_or_id)
    for r in settings.store().oauth_list_requests():
        if r["code"] == code or r["id"] == code_or_id:
            return r
    raise ValueError(f"No sign-in request {code_or_id!r} is waiting (they expire after {REQUEST_TTL // 60} minutes).")


def decide(settings, code_or_id: str, approve: bool, caller: str = "ui") -> dict:
    req = _find(settings, code_or_id)
    status = "approved" if approve else "denied"
    if not settings.store().oauth_set_request_status(req["id"], status, only_from="pending"):
        raise ValueError("That request was already decided.")
    settings.log.info("mcp", f"connector_{status}", f"{req['name']} {status} (code {req['code']})", caller=caller,
                      data={"client_id": req["client_id"], "client": req["name"], "code": req["code"]})
    return {"code": req["code"], "client": req["name"], "status": status}


def revoke(settings, client_id: str, caller: str = "ui") -> dict:
    client = settings.store().oauth_get_client(client_id)
    if not client or not settings.store().oauth_revoke_client(client_id):
        raise ValueError(f"No connected app {client_id!r}.")
    settings.log.info("mcp", "connector_revoked", f"{client['name']} disconnected", caller=caller,
                      data={"client_id": client_id, "client": client["name"]})
    return {"revoked": client_id, "name": client["name"]}


def client_name(settings, client_id: str) -> str:
    if client_id == STATIC_CLIENT:
        return "private connector URL"
    row = settings.store().oauth_get_client(client_id)
    return row["name"] if row else client_id


# ---------------------------------------------------------------------- the approval page
def approval_page(app_name: str, request: dict | None, client: str, redirect_host: str) -> str:
    esc = html.escape
    if not request:
        body = "<h1>This sign-in link has expired</h1><p>Go back to the app and connect again.</p>"
    else:
        body = f"""
<h1>Connect {esc(client)} to {esc(app_name)}?</h1>
<p>{esc(client)} wants to use your {esc(app_name)} agents, runs, memory and tools. After approving,
you'll be sent back to <strong>{esc(redirect_host)}</strong>.</p>
<p class="code">{esc(request['code'])}</p>
<p>To approve, open your {esc(app_name)} dashboard → <strong>Connect</strong> and approve the request with this
code, or run <code>keel connector approve {esc(request['code'])}</code> where {esc(app_name)} runs.</p>
<p class="muted" id="status">Waiting for approval…</p>
<p class="muted small">Didn't start this? Ignore it, or deny it in the dashboard. It expires in {REQUEST_TTL // 60} minutes.</p>
<script>
const id = {json.dumps(request['id'])};
async function poll() {{
  try {{
    const r = await fetch("/oauth/status?request=" + encodeURIComponent(id), {{cache: "no-store"}});
    const s = await r.json();
    if (s.redirect) {{ document.getElementById("status").textContent = s.status === "approved" ? "Approved — returning…" : "Denied."; location.href = s.redirect; return; }}
    if (s.status === "expired" || s.status === "done") {{ document.getElementById("status").textContent = "This request is no longer waiting. Connect again from the app."; return; }}
  }} catch (e) {{}}
  setTimeout(poll, 2000);
}}
poll();
</script>"""
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Connect to {esc(app_name)}</title>
<style>body{{font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;max-width:560px;margin:48px auto;padding:0 20px;color:#1f1e1b;background:#f6f5f1}}
.code{{font:700 34px ui-monospace,Menlo,monospace;letter-spacing:4px;background:#fff;border:1px solid #e4e1d9;border-radius:10px;padding:14px;text-align:center}}
.muted{{color:#6b6862}}.small{{font-size:13px}}code{{background:#fff;padding:1px 5px;border-radius:4px}}</style></head>
<body>{body}</body></html>"""


def register_routes(server, provider: KeelOAuthProvider) -> None:
    """The approval page and its status check (public: they reveal nothing without the request id)."""
    from starlette.responses import HTMLResponse, JSONResponse

    from .extensions import app_name

    @server.custom_route("/oauth/approve", methods=["GET"])
    async def approve_page(request):
        rid = request.query_params.get("request", "")
        req = provider.store.oauth_get_request(rid) if rid else None
        if req and (req["status"] == "done" or (_ts(req["expires_at"]) or 0) < time.time()):
            req = None  # used or expired: show "expired"; pending/approved/denied: the page finishes it
        client, host = "", ""
        if req:
            row = provider.store.oauth_get_client(req["client_id"])
            client = row["name"] if row else "An app"
            host = _host(json.loads(req["params"])["redirect_uri"])
        return HTMLResponse(approval_page(app_name(), req, client, host),
                            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                                     "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; "
                                                                "style-src 'unsafe-inline'; connect-src 'self'"})

    @server.custom_route("/oauth/status", methods=["GET"])
    async def status(request):
        rid = request.query_params.get("request", "")
        return JSONResponse(provider.finish(rid) if rid else {"status": "expired"}, headers={"Cache-Control": "no-store"})
