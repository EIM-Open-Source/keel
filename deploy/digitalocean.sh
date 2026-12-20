#!/usr/bin/env bash
# Business Agents on a DigitalOcean Droplet (Ubuntu 24.04, s-1vcpu-2gb = $12/month).
#
#   bash deploy/digitalocean.sh up       # needs doctl, logged in (doctl auth init)
#   bash deploy/digitalocean.sh credentials
#   bash deploy/digitalocean.sh down
#
# Extra settings: DO_REGION=nyc3, DO_SIZE=s-1vcpu-2gb, DO_BACKUPS=0 (1 = weekly backups, +20%).
source "$(dirname "$0")/common.sh"

DO_REGION=${DO_REGION:-nyc3}
DO_SIZE=${DO_SIZE:-s-1vcpu-2gb}
DO_BACKUPS=${DO_BACKUPS:-0}

droplet_id() {
  [[ $DRY_RUN == 1 ]] && { echo 123456789; return; }
  doctl compute droplet list --tag-name "$NAME" --format ID --no-header | head -1
}

public_ip() {
  [[ $DRY_RUN == 1 ]] && { echo 203.0.113.10; return; }
  doctl compute droplet get "$(droplet_id)" --format PublicIPv4 --no-header
}

up() {
  need doctl "Install it: https://docs.digitalocean.com/reference/doctl/how-to/install/"
  [[ -z $(droplet_id) || $DRY_RUN == 1 ]] || die "A server tagged $NAME already exists. Use: $0 credentials"
  local key_file; key_file=$(ssh_public_key_file)

  say "Adding your SSH key to DigitalOcean"
  local fp=00:00:PLACEHOLDER
  if [[ $DRY_RUN != 1 ]]; then
    fp=$(ssh-keygen -l -E md5 -f "${key_file/#\~/$HOME}" | awk '{print $2}' | sed 's/^MD5://')
    doctl compute ssh-key get "$fp" >/dev/null 2>&1 || doctl compute ssh-key import "$NAME" --public-key-file "${key_file/#\~/$HOME}" >/dev/null
  else
    run doctl compute ssh-key import "$NAME" --public-key-file "$key_file"
  fi

  say "Creating the server ($DO_SIZE in $DO_REGION)"
  local ud; ud=$(user_data_file)
  local extra=()
  [[ $DO_BACKUPS == 1 ]] && extra+=(--enable-backups)
  run doctl compute droplet create "$NAME" --region "$DO_REGION" --size "$DO_SIZE" \
    --image ubuntu-24-04-x64 --ssh-keys "$fp" --tag-name "$NAME" \
    --user-data-file "$ud" --enable-monitoring ${extra[@]+"${extra[@]}"} --wait >/dev/null
  rm -f "$ud"

  say "Firewall: SSH, HTTP, HTTPS"
  if [[ $DRY_RUN == 1 ]] || ! doctl compute firewall list --format Name --no-header | grep -qx "$NAME"; then
    run doctl compute firewall create --name "$NAME" --tag-names "$NAME" \
      --inbound-rules "protocol:tcp,ports:22,address:0.0.0.0/0,address:::/0 protocol:tcp,ports:80,address:0.0.0.0/0,address:::/0 protocol:tcp,ports:443,address:0.0.0.0/0,address:::/0" \
      --outbound-rules "protocol:tcp,ports:all,address:0.0.0.0/0,address:::/0 protocol:udp,ports:all,address:0.0.0.0/0,address:::/0 protocol:icmp,address:0.0.0.0/0,address:::/0" >/dev/null
  fi
  local ip; ip=$(public_ip)
  say "Server is up at $ip"
  finish "root@$ip"
}

down() {
  need doctl ""
  local id; id=$(droplet_id)
  [[ -n $id ]] || die "No server tagged $NAME."
  if [[ $DRY_RUN != 1 ]]; then
    read -r -p "Delete $NAME ($id) and ALL its data? Type the name to confirm: " ok
    [[ $ok == "$NAME" ]] || die "Cancelled."
  fi
  run doctl compute droplet delete "$id" --force
  if [[ $DRY_RUN == 1 ]]; then
    run doctl compute firewall delete FIREWALL_ID --force
  else
    local fw; fw=$(doctl compute firewall list --format ID,Name --no-header | awk -v n="$NAME" '$2==n{print $1}')
    [[ -z $fw ]] || doctl compute firewall delete "$fw" --force
  fi
  say "Deleted. (Your SSH key stays in your DigitalOcean account.)"
}

case ${1:-} in
  up) up ;;
  down) down ;;
  info) echo "$(droplet_id) $(public_ip) ($DO_REGION)" ;;
  ssh) exec ssh "root@$(public_ip)" ;;
  credentials) ssh "root@$(public_ip)" business-agents-credentials ;;
  update) ssh "root@$(public_ip)" business-agents-update ;;
  *) usage ;;
esac
