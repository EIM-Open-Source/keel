#!/usr/bin/env bash
# Shared helpers for aws.sh, gcp.sh and digitalocean.sh. Not run directly.
set -euo pipefail

NAME=${NAME:-business-agents}
REPO_URL=${REPO_URL:-https://github.com/EIM-Open-Source/business-agents.git}
BRANCH=${BRANCH:-main}
DOMAIN=${DOMAIN:-}
ACME_EMAIL=${ACME_EMAIL:-}
SSH_PUBLIC_KEY=${SSH_PUBLIC_KEY:-}
DRY_RUN=${DRY_RUN:-0}

say() { printf '\033[1m==> %s\033[0m\n' "$*" >&2; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

# run <cmd...>: run a cloud command, or just print it with DRY_RUN=1.
run() {
  if [[ $DRY_RUN == 1 ]]; then
    printf '+ %s\n' "$(printf '%q ' "$@")" >&2
  else
    "$@"
  fi
}

need() {
  [[ $DRY_RUN == 1 ]] && return 0
  command -v "$1" >/dev/null || die "$1 is not installed. $2"
}

# The SSH public key to put on the server (first one found in ~/.ssh unless SSH_PUBLIC_KEY is set).
ssh_public_key_file() {
  if [[ -n $SSH_PUBLIC_KEY ]]; then echo "$SSH_PUBLIC_KEY"; return; fi
  for f in ~/.ssh/id_ed25519.pub ~/.ssh/id_ecdsa.pub ~/.ssh/id_rsa.pub; do
    [[ -f $f ]] && { echo "$f"; return; }
  done
  [[ $DRY_RUN == 1 ]] && { echo "$HOME/.ssh/id_ed25519.pub"; return; }
  die "No SSH key found. Create one with: ssh-keygen -t ed25519   (or set SSH_PUBLIC_KEY=path/to/key.pub)"
}

# First-boot script for the VM: download and run install.sh with our settings.
user_data() {
  cat <<SCRIPT
#!/bin/bash
# Business Agents first boot. Log: /var/log/business-agents-install.log
exec > >(tee -a /var/log/business-agents-install.log) 2>&1
STATUS=/var/log/business-agents-install.status
# Some clouds run this on every boot: install once, then use business-agents-update.
[ -f /etc/business-agents/credentials.txt ] && exit 0
echo installing > \$STATUS
trap 'echo failed > '\$STATUS ERR
set -euo pipefail
apt-get update -q && apt-get install -y -q git
rm -rf /tmp/business-agents-src
git clone -q --depth 1 --branch $(printf '%q' "$BRANCH") $(printf '%q' "$REPO_URL") /tmp/business-agents-src
REPO_URL=$(printf '%q' "$REPO_URL") BRANCH=$(printf '%q' "$BRANCH") DOMAIN=$(printf '%q' "$DOMAIN") ACME_EMAIL=$(printf '%q' "$ACME_EMAIL") \\
  bash /tmp/business-agents-src/deploy/install.sh
echo done > \$STATUS
SCRIPT
}

user_data_file() {
  local f
  f=$(mktemp "${TMPDIR:-/tmp}/business-agents-user-data.XXXXXX")
  user_data > "$f"
  echo "$f"
}

# Wait for the install to finish on a fresh VM, then show the credentials.
#   finish <ssh-target> [ssh options...]
finish() {
  local target=$1; shift
  if [[ $DRY_RUN == 1 ]]; then
    say "(dry run) would wait for the install over ssh $target and print the credentials"
    return
  fi
  say "Waiting for the server to install Business Agents (usually 3-6 minutes)..."

  for _ in $(seq 1 90); do
    local status
    status=$(ssh "$@" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=5 -o BatchMode=yes "$target" \
         'cat /var/log/business-agents-install.status 2>/dev/null' 2>/dev/null || true)
    if [[ $status == "done" ]]; then
      echo
      ssh "$@" -o BatchMode=yes "$target" 'sudo cat /etc/business-agents/credentials.txt'
      echo
      say "Credentials are saved on the server. Show them again with: $0 credentials"
      return
    fi
    if [[ $status == failed ]]; then
      die "The install failed. See the log: ssh $target sudo tail -50 /var/log/business-agents-install.log"
    fi
    printf '.' >&2
    sleep 10
  done
  echo >&2
  die "Still installing after 15 minutes. Check: ssh $target sudo tail -f /var/log/business-agents-install.log"
}

usage() {
  cat >&2 <<USAGE
Usage: $0 <command>

  up           Create the server and install Business Agents (takes ~5 minutes)
  credentials  Show the dashboard password, MCP token and connector URL
  ssh          Open a shell on the server
  update       Update the server to the latest code
  info         Show the server's address
  down         Delete the server (and its data!)

Settings (environment variables): NAME=$NAME DOMAIN=${DOMAIN:-<ip>.sslip.io} ACME_EMAIL
  BRANCH=$BRANCH REPO_URL SSH_PUBLIC_KEY DRY_RUN=1 (print the commands, change nothing)
USAGE
  exit 1
}
