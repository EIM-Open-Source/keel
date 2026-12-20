# Run Keel on your own cloud server

One command creates a small virtual machine on **AWS**, **Google Cloud** or **DigitalOcean**,
installs Keel on it and prints how to connect. You get:

- **The dashboard** at `https://<your-server>/`, behind a password (user `admin`).
- **The MCP server** at `https://<your-server>/mcp`, a remote connector: apps sign in with your
  approval (OAuth), or use a secret token. Claude (web, desktop and phone), Claude Code, Codex,
  Cursor, ChatGPT and always-on assistants can all use the same agents, runs, board and memory.
  See [docs/remote-connector.md](../docs/remote-connector.md).
- **HTTPS** set up for you. With no domain of your own, the address is `<ip>.sslip.io`, a free
  name that points at your server's IP.
- Daily backups on the server, and commands to update it, change the token and show the
  credentials.

The server doesn't need an Anthropic API key: the AI runs in the Claude (or other) app you
connect. Your agents, runs and memory stay on your server.

## 1. Pick a cloud and sign in to its command-line tool

| Cloud | Server | About | Tool | Sign in |
|---|---|---|---|---|
| DigitalOcean (simplest) | Droplet `s-1vcpu-2gb` | $12/month | [doctl](https://docs.digitalocean.com/reference/doctl/how-to/install/) | `doctl auth init` |
| Google Cloud | VM `e2-small` | ~$13/month | [gcloud](https://cloud.google.com/sdk/docs/install) | `gcloud auth login` then `gcloud config set project <id>` |
| AWS | EC2 `t3.small` | ~$15/month + IP | [aws](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) | `aws configure` or `aws sso login` |

Prices are rough, for a server running all month; check your cloud's pricing page.
You also need an SSH key (`ls ~/.ssh/*.pub`; if there's none, run `ssh-keygen -t ed25519`).

## 2. Create the server

From this repository (works on macOS and Linux; on Windows use WSL):

```bash
make deploy-do      # DigitalOcean
make deploy-gcp     # Google Cloud
make deploy-aws     # AWS
```

or run the scripts directly, e.g. `bash deploy/digitalocean.sh up`. It takes about five
minutes and ends by printing:

```
Dashboard:      https://203-0-113-10.sslip.io/
  user:         admin
  password:     ...
MCP (Claude Code, Codex, Cursor):  https://203-0-113-10.sslip.io/mcp
  header:       Authorization: Bearer ...
Private connector URL (Claude / ChatGPT custom connectors — keep it secret):
  https://203-0-113-10.sslip.io/mcp/...
```

Want to see what it will do first? `DRY_RUN=1 make deploy-do` prints the cloud commands and
changes nothing.

**Settings** (environment variables, all optional):

| Variable | Default | What |
|---|---|---|
| `DOMAIN` | `<ip>.sslip.io` | your own name, e.g. `agents.example.com` (see below) |
| `ACME_EMAIL` | — | email for HTTPS certificate expiry notices |
| `NAME` | `keel` | server name; use different names for several servers |
| `BRANCH`, `REPO_URL` | `main`, this repo | install a branch or your fork |
| `SSH_PUBLIC_KEY` | first key in `~/.ssh` | which key can log in |
| `DO_REGION`, `DO_SIZE`, `DO_BACKUPS=1` | `nyc3`, `s-1vcpu-2gb` | DigitalOcean |
| `GCP_PROJECT`, `GCP_ZONE`, `MACHINE_TYPE` | gcloud's project, `us-central1-a`, `e2-small` | Google Cloud |
| `AWS_REGION`, `INSTANCE_TYPE`, `SSH_CIDR` | CLI's region, `t3.small`, `0.0.0.0/0` | AWS (`SSH_CIDR=<your-ip>/32` limits SSH to you) |

## 3. Connect your AI tools

Open the dashboard, sign in, and go to **Connect**: it shows the exact steps and snippets for
Claude, Claude Code, Codex, Cursor and ChatGPT with your server's address and token filled in.
The short version:

- **Claude (web, desktop, phone), ChatGPT and other assistants:** add a custom connector with
  `https://<server>/mcp`. The app opens a sign-in page with a code; approve the same code on the
  dashboard's **Connect** page (or `sudo -u keel keel connector approve <code>` on the server).
  Apps that can't sign in can use the private connector URL with the token in it.
- **Claude Code:** `claude mcp add --transport http keel https://<server>/mcp --header "Authorization: Bearer <token>"`
- **Codex** (`~/.codex/config.toml`): `url = "https://<server>/mcp"` and
  `bearer_token_env_var = "KEEL_TOKEN"`.

## Day to day

```bash
make deploy-do CMD=credentials   # show the password, token and URLs again
make deploy-do CMD=update        # update to the latest code (backs up first; keeps your data)
make deploy-do CMD=ssh           # a shell on the server
make deploy-do CMD=info          # its address
make deploy-do CMD=down          # delete the server AND its data (asks you to type the name)
```

(Use `deploy-gcp` / `deploy-aws` for the other clouds.) On the server itself:

| Command | What |
|---|---|
| `sudo keel-credentials` | show the connection details |
| `sudo keel-update` | back up, pull the latest code, restart |
| `sudo keel-rotate-token` | new MCP token; the old one stops working (reconnect your tools) |
| `sudo keel-set-domain agents.example.com you@example.com` | switch to your own domain |
| `sudo keel-backup` | back up the database, files and logs now (also runs daily; 14 days kept) |
| `journalctl -u keel-ui -u keel-mcp -u caddy -f` | logs |

## Your own domain

1. Create a DNS **A record** for e.g. `agents.example.com` pointing at the server's IP
   (`make deploy-do CMD=info`).
2. Wait until `dig +short agents.example.com` shows that IP.
3. Run `sudo keel-set-domain agents.example.com you@example.com` on the server (or
   set `DOMAIN=` when you create it). HTTPS certificates are renewed automatically.

## Tools on the server

Tools run on the server, so they work the same from every connected app. API keys for tools
(e.g. `SLACK_WEBHOOK_URL`) go in the dashboard: **Tools → the tool → Secrets**. They're saved in
`/var/lib/keel/secrets.env`, readable only by the service. To give `csv-query` a spreadsheet,
copy the CSV into the files folder:

```bash
scp customers.csv <user>@<server>:/tmp/ && ssh <user>@<server> \
  'sudo install -o keel -g keel -m 640 /tmp/customers.csv /var/lib/keel/files/'
```

New built-in tools arrive with `keel-update`; your own and your packs' tools are never
overwritten.

## Logs on the server

Everything the agents, tools and servers do is in the system log: open **Logs** in the dashboard,
ask Claude to `search_logs`, or on the server:

```bash
sudo -u keel bash -c 'set -a; . /etc/keel/env; /opt/keel/.venv/bin/keel logs search --level error --since 24h'
```

Lines are also written as daily files in `/var/lib/keel/logs/`, one folder per agent and tool
(plus `orchestrator/`, `handoffs/`, `memory/`, `packs/`, `system/` and `errors/`). They are
kept 90 days, then moved into monthly archives in `/var/lib/keel/logs/archive/<folder>/`
(kept a year). The daily `keel-backup` also writes a zip of all logs
to `/var/lib/keel/backups`. To change how long logs are kept, add for example
`KEEL_LOG_RETENTION_DAYS=30`, `KEEL_LOG_FOLDER_RETENTION=errors=365` and
`KEEL_LOG_ARCHIVE_DAYS=730` to `/etc/keel/env` and
`sudo systemctl restart keel-ui keel-mcp`. The services' own start-up messages are in
`journalctl -u keel-ui -u keel-mcp`.

## Private packs (agents and tools) on the server

The server installs packs over git like your laptop does, so a private pack repo needs a key the
server can use. Create a read-only **deploy key** on the server and add it to the pack repo
(GitHub: repo → Settings → Deploy keys):

```bash
sudo -u keel ssh-keygen -t ed25519 -N "" -f /var/lib/keel/.ssh/id_ed25519
sudo cat /var/lib/keel/.ssh/id_ed25519.pub     # paste into Deploy keys
sudo -u keel ssh -o StrictHostKeyChecking=accept-new -T git@github.com   # trust GitHub once
```

Then add the pack from the dashboard (Agents → Agent packs) or ask Claude to `add_pack` with the
`git@github.com:...` URL. Use "allow write access" on the deploy key only if agents built on
the server should be pushed back to the pack (`sync_pack`).

## What's on the server

```
/opt/keel            the code (git checkout + .venv)
/var/lib/keel        your data: skills/, tools/, packs/, context/, data/keel.db, logs/, backups/
/etc/keel            env, mcp-token, dashboard-password, domain, credentials.txt (root only)
/etc/caddy/Caddyfile            HTTPS, password and token checks (generated by deploy/render-caddyfile.sh)
keel-ui.service      dashboard on 127.0.0.1:8765
keel-mcp.service     MCP server on 127.0.0.1:8766
```

Only Caddy listens publicly (ports 80 and 443); the dashboard and MCP server listen on the
server itself. You can install on any Ubuntu 22.04/24.04 server (another cloud, a VPS, a box in
the office) with `sudo DOMAIN=... bash deploy/install.sh` from a clone of this repo.

## Backups and moving servers

The daily backup is on the same disk, so it protects against mistakes but not against losing the
server. For that, also turn on your cloud's snapshots (DigitalOcean: `DO_BACKUPS=1` or Droplet
→ Backups; Google Cloud: a snapshot schedule on the disk; AWS: Data Lifecycle Manager), or copy
the backups off: `scp -r <user>@<server>:/var/lib/keel/backups .` (as root).

To move to a new server, copy `/var/lib/keel` across (with the services stopped),
then run `sudo keel-update`.

## Security notes

- Anyone with the token can read and change your agents, runs and memory. Treat it (and the
  connector URL, which contains it) like a password, and rotate it if it leaks. Prefer signing in
  (OAuth): each app gets its own access, listed on the Connect page, which you can disconnect alone.
- The dashboard password and token are generated on the server, stored in `/etc/keel`
  (readable only by root), and never sent anywhere but your terminal.
- Actions that only make sense on a laptop (editing Claude Desktop's config, opening a browser,
  saving to Downloads) are turned off on a server.
- Ubuntu installs security updates automatically (unattended-upgrades). Run
  `sudo keel-update` now and then for Keel itself.
- Every app you approve acts as you: Keel has no per-person accounts or permissions yet. See
  [docs/roadmap.md](../docs/roadmap.md).

## If something goes wrong

- **The script stops at "Waiting for the server"**: `make deploy-do CMD=ssh`, then
  `sudo tail -50 /var/log/keel-install.log`.
- **The browser says the site can't be reached / certificate error**: certificates can take a
  minute on first start. Check ports 80 and 443 are open and DNS points at the server;
  `journalctl -u caddy -n 50` says why.
- **Claude can't connect**: open `https://<server>/.well-known/oauth-authorization-server` in a
  browser; JSON means sign-in is reachable. The sign-in page waits until you approve its code on
  the Connect page; requests expire after 10 minutes. For the token URL, open
  `https://<server>/mcp/<token>`: "Not Acceptable" or similar means it is reachable, 401 a wrong token.
  `sudo keel-update` brings an older server's routing up to date.
- **Start over** on the same server: `sudo bash /opt/keel/deploy/install.sh` is safe
  to re-run and keeps your data, password and token.
