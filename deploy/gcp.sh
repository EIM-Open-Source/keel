#!/usr/bin/env bash
# Business Agents on a Google Cloud Compute Engine VM (Ubuntu 24.04, e2-small ≈ $13/month).
#
#   bash deploy/gcp.sh up          # needs gcloud, logged in (gcloud auth login) with a project set
#   bash deploy/gcp.sh credentials
#   bash deploy/gcp.sh down
#
# Extra settings: GCP_PROJECT (default: gcloud's project), GCP_ZONE=us-central1-a,
# MACHINE_TYPE=e2-small, DISK_GB=20.
source "$(dirname "$0")/common.sh"

GCP_PROJECT=${GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}
GCP_ZONE=${GCP_ZONE:-us-central1-a}
GCP_REGION=${GCP_ZONE%-*}
MACHINE_TYPE=${MACHINE_TYPE:-e2-small}
DISK_GB=${DISK_GB:-20}
G=(gcloud --quiet --project "${GCP_PROJECT:-PROJECT}")

public_ip() {
  [[ $DRY_RUN == 1 ]] && { echo 203.0.113.10; return; }
  "${G[@]}" compute instances describe "$NAME" --zone "$GCP_ZONE" --format 'value(networkInterfaces[0].accessConfigs[0].natIP)'
}

user() { whoami; }

up() {
  need gcloud "Install it: https://cloud.google.com/sdk/docs/install"
  [[ -n $GCP_PROJECT || $DRY_RUN == 1 ]] || die "No project. Run: gcloud config set project <your-project-id>   (or set GCP_PROJECT)"
  local key_file; key_file=$(ssh_public_key_file)

  say "Project ${GCP_PROJECT:-PROJECT}: turning on Compute Engine (first time only)"
  run "${G[@]}" services enable compute.googleapis.com

  say "Firewall: allow HTTP and HTTPS to servers tagged $NAME"
  if [[ $DRY_RUN == 1 ]] || ! "${G[@]}" compute firewall-rules describe "$NAME-web" >/dev/null 2>&1; then
    run "${G[@]}" compute firewall-rules create "$NAME-web" --allow tcp:80,tcp:443 --target-tags "$NAME" \
      --description "Business Agents dashboard and MCP"
  fi

  say "Reserving a fixed public IP"
  if [[ $DRY_RUN == 1 ]] || ! "${G[@]}" compute addresses describe "$NAME" --region "$GCP_REGION" >/dev/null 2>&1; then
    run "${G[@]}" compute addresses create "$NAME" --region "$GCP_REGION"
  fi
  local ip=203.0.113.10
  [[ $DRY_RUN == 1 ]] || ip=$("${G[@]}" compute addresses describe "$NAME" --region "$GCP_REGION" --format 'value(address)')

  say "Creating the server ($MACHINE_TYPE in $GCP_ZONE)"
  local ud; ud=$(user_data_file)
  local keys; keys=$(mktemp)
  [[ $DRY_RUN == 1 ]] || printf '%s:%s\n' "$(user)" "$(cat "${key_file/#\~/$HOME}")" > "$keys"
  run "${G[@]}" compute instances create "$NAME" --zone "$GCP_ZONE" --machine-type "$MACHINE_TYPE" \
    --image-family ubuntu-2404-lts-amd64 --image-project ubuntu-os-cloud \
    --boot-disk-size "${DISK_GB}GB" --boot-disk-type pd-balanced \
    --address "$ip" --tags "$NAME" --shielded-secure-boot \
    --metadata-from-file "startup-script=$ud,ssh-keys=$keys"
  rm -f "$ud" "$keys"
  say "Server is up at $ip"
  finish "$(user)@$ip"
}

down() {
  need gcloud ""
  if [[ $DRY_RUN != 1 ]]; then
    read -r -p "Delete $NAME and ALL its data? Type the name to confirm: " ok
    [[ $ok == "$NAME" ]] || die "Cancelled."
  fi
  run "${G[@]}" compute instances delete "$NAME" --zone "$GCP_ZONE"
  run "${G[@]}" compute addresses delete "$NAME" --region "$GCP_REGION" || true
  run "${G[@]}" compute firewall-rules delete "$NAME-web" || true
  say "Deleted."
}

case ${1:-} in
  up) up ;;
  down) down ;;
  info) echo "$NAME $(public_ip) ($GCP_ZONE, project $GCP_PROJECT)" ;;
  ssh) exec ssh "$(user)@$(public_ip)" ;;
  credentials) ssh "$(user)@$(public_ip)" sudo business-agents-credentials ;;
  update) ssh "$(user)@$(public_ip)" sudo business-agents-update ;;
  *) usage ;;
esac
