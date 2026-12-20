#!/usr/bin/env bash
# Install (or update) Business Agents on an Ubuntu 22.04 / 24.04 server.
#
#   sudo DOMAIN=agents.example.com ACME_EMAIL=you@example.com bash deploy/install.sh
#
# Safe to run again: it updates the code and keeps your data, password and token.
# The cloud launchers (aws.sh, gcp.sh, digitalocean.sh) run it for you on first boot.
#
# What you get:
#   https://<DOMAIN>/          the dashboard (user "admin", generated password)
#   https://<DOMAIN>/mcp       MCP for Claude / Codex / Cursor (bearer token)
#   https://<DOMAIN>/mcp/<token>  the same, for tools that only take a URL
# Without DOMAIN it uses <public-ip>.sslip.io, a free DNS name that points at the server.
#
# Variables (all optional): DOMAIN, ACME_EMAIL, REPO_URL, BRANCH
set -euo pipefail

REPO_URL=${REPO_URL:-https://github.com/EIM-Open-Source/business-agents.git}
BRANCH=${BRANCH:-main}
DOMAIN=${DOMAIN:-}
ACME_EMAIL=${ACME_EMAIL:-}
APP_USER=business-agents
APP_DIR=/opt/business-agents
DATA_DIR=/var/lib/business-agents
CONF_DIR=/etc/business-agents

log() { printf '\n==> %s\n' "$*"; }
[[ $EUID -eq 0 ]] || { echo "Run as root (sudo)." >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive

log "Installing system packages"
apt-get update -q
apt-get install -y -q git curl ca-certificates gnupg sqlite3 openssl unattended-upgrades debian-keyring debian-archive-keyring apt-transport-https
if ! command -v caddy >/dev/null; then
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q
  apt-get install -y -q caddy
fi
PY=python3
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  apt-get install -y -q python3.11 python3.11-venv   # Ubuntu 22.04
  PY=python3.11
else
  apt-get install -y -q python3-venv
fi

log "Getting the code ($BRANCH)"
if [[ -d $APP_DIR/.git ]]; then
  git -C "$APP_DIR" fetch -q origin "$BRANCH"
  git -C "$APP_DIR" checkout -q "$BRANCH"
  git -C "$APP_DIR" reset -q --hard "origin/$BRANCH"
else
  git clone -q --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi
[[ -x $APP_DIR/.venv/bin/python ]] || $PY -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip
"$APP_DIR/.venv/bin/pip" install -q -e "$APP_DIR"

log "Service account and data folder"
id "$APP_USER" >/dev/null 2>&1 || useradd --system --home-dir "$DATA_DIR" --shell /usr/sbin/nologin "$APP_USER"
mkdir -p "$DATA_DIR" "$DATA_DIR/backups" "$DATA_DIR/.ssh" "$CONF_DIR"
chown -R "$APP_USER:$APP_USER" "$DATA_DIR"
chmod 750 "$DATA_DIR"
chmod 700 "$DATA_DIR/.ssh"   # for a deploy key to private agent packs (deploy/README.md)

if [[ -z $DOMAIN && -f $CONF_DIR/domain ]]; then DOMAIN=$(cat "$CONF_DIR/domain"); fi
if [[ -z $DOMAIN ]]; then
  IP=$(curl -fsS --max-time 10 https://checkip.amazonaws.com || curl -fsS --max-time 10 https://ifconfig.me)
  DOMAIN="${IP//./-}.sslip.io"
fi
echo "$DOMAIN" > "$CONF_DIR/domain"
[[ -n $ACME_EMAIL ]] && echo "$ACME_EMAIL" > "$CONF_DIR/acme-email"
[[ -z $ACME_EMAIL && -f $CONF_DIR/acme-email ]] && ACME_EMAIL=$(cat "$CONF_DIR/acme-email")

log "Secrets (kept if they already exist)"
umask 077
[[ -s $CONF_DIR/mcp-token ]] || openssl rand -hex 24 > "$CONF_DIR/mcp-token"
[[ -s $CONF_DIR/dashboard-password ]] || openssl rand -base64 18 | tr -d '/+=' > "$CONF_DIR/dashboard-password"
TOKEN=$(cat "$CONF_DIR/mcp-token")
PASSWORD=$(cat "$CONF_DIR/dashboard-password")
umask 022

cat > "$CONF_DIR/env" <<ENV
BUSINESS_AGENTS_APP_MODE=1
BUSINESS_AGENTS_HOME=$DATA_DIR
BUSINESS_AGENTS_RESOURCES=$APP_DIR
BUSINESS_AGENTS_PUBLIC_URL=https://$DOMAIN
BUSINESS_AGENTS_MCP_TOKEN=$TOKEN
ENV
chown root:"$APP_USER" "$CONF_DIR/env"
chmod 640 "$CONF_DIR/env"

log "Seeding agents into $DATA_DIR (your edits are never overwritten)"
# shellcheck disable=SC2046  # values have no spaces
runuser -u "$APP_USER" -- env $(grep -v "^#" "$CONF_DIR/env" | xargs) \
  "$APP_DIR/.venv/bin/python" -c "from business_agents import paths; print('\n'.join(paths.seed_home()) or 'up to date')"

log "systemd services"
for svc in ui mcp; do
  if [[ $svc == ui ]]; then CMD="ui --no-browser --port 8765"; DESC="dashboard"; else CMD="mcp --http --port 8766"; DESC="MCP server"; fi
  cat > "/etc/systemd/system/business-agents-$svc.service" <<UNIT
[Unit]
Description=Business Agents $DESC
After=network-online.target
Wants=network-online.target

[Service]
User=$APP_USER
Group=$APP_USER
EnvironmentFile=$CONF_DIR/env
WorkingDirectory=$DATA_DIR
ExecStart=$APP_DIR/.venv/bin/business-agents $CMD
Restart=on-failure
RestartSec=3
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$DATA_DIR
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT
done
systemctl daemon-reload
systemctl enable -q business-agents-ui business-agents-mcp
systemctl restart business-agents-ui business-agents-mcp

log "Caddy (HTTPS + password + token)"
HASH=$(caddy hash-password --plaintext "$PASSWORD")
bash "$APP_DIR/deploy/render-caddyfile.sh" "$DOMAIN" "$TOKEN" "$HASH" "$ACME_EMAIL" > /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
systemctl enable -q caddy
systemctl reload caddy 2>/dev/null || systemctl restart caddy

log "Helper commands and daily backups"
for helper in update backup rotate-token credentials set-domain; do
  install -m 755 "$APP_DIR/deploy/helpers/$helper.sh" "/usr/local/bin/business-agents-$helper"
done
ln -sf /usr/local/bin/business-agents-backup /etc/cron.daily/business-agents-backup

cat > "$CONF_DIR/credentials.txt" <<CREDS
Business Agents — https://$DOMAIN

Dashboard:      https://$DOMAIN/
  user:         admin
  password:     $PASSWORD

MCP (Claude Code, Codex, Cursor):  https://$DOMAIN/mcp
  header:       Authorization: Bearer $TOKEN

Private connector URL (Claude / ChatGPT custom connectors — keep it secret):
  https://$DOMAIN/mcp/$TOKEN

Show again:     sudo business-agents-credentials
New token:      sudo business-agents-rotate-token
Update:         sudo business-agents-update
CREDS
chmod 600 "$CONF_DIR/credentials.txt"

log "Done"
cat "$CONF_DIR/credentials.txt"
echo
echo "HTTPS certificates can take a minute on first start. If https://$DOMAIN doesn't load,"
echo "check that ports 80 and 443 are open and DNS points here: journalctl -u caddy -n 50"
