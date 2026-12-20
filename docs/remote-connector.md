# Remote connector

Keel's MCP server can be reached over the internet as a **remote connector**, so apps that run
in the cloud can use your agents, runs, board, memory and tools:

- Claude's custom connectors (web, desktop and the mobile app)
- ChatGPT and other assistants that accept custom MCP connectors
- always-on assistants that work from connectors, where they let you add your own
- Claude Code, Codex, Cursor and other MCP clients anywhere

Each app signs in with **your approval**: no app gets in until you approve it, each gets its own
access, and you can disconnect any app on its own.

## Where it runs

| Setup | Address | How |
|---|---|---|
| Your own cloud server | `https://<server>/mcp` | always on; see [deploy/README.md](../deploy/README.md) |
| This computer | an HTTPS address from a tunnel | `keel share` (below), while it runs |
| Your own proxy or tunnel | whatever you set up | `keel mcp --http --public-url https://...` behind it |

### This computer: `keel share`

```bash
keel share                      # Tailscale Funnel if installed, otherwise a Cloudflare quick tunnel
keel share --tunnel cloudflare  # no account needed; the address changes every time
keel share --url https://keel.example.com   # your own tunnel that forwards to 127.0.0.1:8766
```

- **Tailscale Funnel** gives a stable `https://<machine>.<tailnet>.ts.net` address. It needs
  [Tailscale](https://tailscale.com/download) signed in on this computer, with Funnel allowed for
  it in the Tailscale admin console.
- **Cloudflare quick tunnels** (`cloudflared`) need no account, but the address changes each
  time, so you add the connector again after a restart. Use it to try things out.

The computer has to be awake and `keel share` running for apps to reach it. For an always-on
setup, use a cloud server.

## Connecting an app

1. Add a custom connector with the URL ending in `/mcp`. In Claude: Settings → Connectors →
   Add custom connector.
2. The app opens a Keel sign-in page with a short code, such as `K7Q-2MX`.
3. Approve that code:
   - on the dashboard's **Connect** page,
   - in the terminal running `keel share`, which asks you,
   - or with `keel connector approve K7Q-2MX`.

   Only approve a code you just saw on a sign-in page you opened yourself.
4. The sign-in page sends you back to the app, which is now connected.

`keel connector list` shows waiting sign-ins and connected apps. `keel connector revoke <name or id>`
disconnects an app; its access stops working at once. The Connect page does the same.

## How it works

Keel is its own OAuth 2.1 authorization server (the MCP authorization spec), built on the MCP
Python SDK:

| Path | What |
|---|---|
| `/.well-known/oauth-protected-resource/mcp` | tells apps where to sign in |
| `/.well-known/oauth-authorization-server` | sign-in endpoints |
| `/register` | dynamic client registration: an app introduces itself |
| `/authorize` | starts a sign-in; redirects to the approval page |
| `/oauth/approve`, `/oauth/status` | the page that waits for your approval |
| `/token`, `/revoke` | tokens (PKCE required) |
| `/mcp` | the MCP endpoint; every request needs a token |

- Access tokens last 24 hours; refresh tokens last 90 days and change on every use.
- Keel stores only a SHA-256 hash of each code and token (`oauth_*` tables in `store.py`).
- Tokens are only accepted for this server's own `/mcp` address.
- Sign-in requests expire after 10 minutes. At most 20 can wait at once.
- The private token (`KEEL_MCP_TOKEN` or `KEEL_MCP_TOKEN_FILE`; on cloud servers, the
  `/mcp/<token>` URL) still works for apps that can't sign in. It is logged as "private connector URL".
- Every MCP call is logged with the app that made it (`data.args.client`). Sign-ins log
  `connector_registered`, `connector_sign_in`, `connector_approved` / `connector_denied`,
  `connector_connected` and `connector_revoked`.
- The approval is written to the database, so the dashboard and CLI can approve sign-ins from a
  different process than the one serving MCP.

## Limits today

- Every approved app acts as you, with access to everything. Per-app permissions (read-only,
  draft-only) are on the [roadmap](roadmap.md).
- Tools marked `external` still rely on the app asking you before passing `confirm=true`.
  An unattended assistant could pass it on its own, so think about that before connecting one.
  A confirmation you tap yourself is on the roadmap.
- Tested end to end with automated tests (registration, approval, PKCE, refresh, revocation,
  routing through Caddy). Check each app's current connector settings; support changes often.
