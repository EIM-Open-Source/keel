#!/usr/bin/env bash
# Business Agents on an AWS EC2 virtual machine (Ubuntu 24.04, t3.small ≈ $15/month).
#
#   bash deploy/aws.sh up          # needs the aws CLI, logged in (aws configure / aws sso login)
#   bash deploy/aws.sh credentials
#   bash deploy/aws.sh down
#
# Extra settings: AWS_REGION (default: your CLI's region, else us-east-1), INSTANCE_TYPE=t3.small,
# DISK_GB=20, SSH_CIDR=0.0.0.0/0 (who may SSH in; set to your-ip/32 to lock it down).
source "$(dirname "$0")/common.sh"

export AWS_REGION=${AWS_REGION:-$(aws configure get region 2>/dev/null || true)}
AWS_REGION=${AWS_REGION:-us-east-1}
export AWS_PAGER=""
INSTANCE_TYPE=${INSTANCE_TYPE:-t3.small}
DISK_GB=${DISK_GB:-20}
SSH_CIDR=${SSH_CIDR:-0.0.0.0/0}
AMI_PARAM=/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id

instance_id() {
  [[ $DRY_RUN == 1 ]] && { echo i-0123456789abcdef0; return; }
  aws ec2 describe-instances \
    --filters "Name=tag:Name,Values=$NAME" "Name=instance-state-name,Values=pending,running,stopping,stopped" \
    --query 'Reservations[0].Instances[0].InstanceId' --output text | grep -v None || true
}

public_ip() {
  [[ $DRY_RUN == 1 ]] && { echo 203.0.113.10; return; }
  aws ec2 describe-instances --instance-ids "$1" --query 'Reservations[0].Instances[0].PublicIpAddress' --output text
}

target() { echo "ubuntu@$(public_ip "$(instance_id)")"; }

up() {
  need aws "Install it: https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html"
  [[ -z $(instance_id) || $DRY_RUN == 1 ]] || die "A server called $NAME already exists ($(instance_id)). Use: $0 credentials"
  local key_file; key_file=$(ssh_public_key_file)

  say "Region $AWS_REGION: finding the latest Ubuntu 24.04 image"
  local ami=ami-PLACEHOLDER
  [[ $DRY_RUN == 1 ]] || ami=$(aws ssm get-parameter --name "$AMI_PARAM" --query Parameter.Value --output text)

  say "Importing your SSH key as key pair $NAME"
  if [[ $DRY_RUN == 1 ]] || ! aws ec2 describe-key-pairs --key-names "$NAME" >/dev/null 2>&1; then
    run aws ec2 import-key-pair --key-name "$NAME" --public-key-material "fileb://${key_file/#\~/$HOME}" >/dev/null
  fi

  say "Firewall: security group $NAME (SSH, HTTP, HTTPS)"
  local sg=sg-PLACEHOLDER
  if [[ $DRY_RUN != 1 ]]; then
    sg=$(aws ec2 describe-security-groups --filters "Name=group-name,Values=$NAME" --query 'SecurityGroups[0].GroupId' --output text | grep -v None || true)
  fi
  if [[ $DRY_RUN == 1 || -z $sg ]]; then
    [[ $DRY_RUN != 1 ]] || run aws ec2 create-security-group --group-name "$NAME" --description "Business Agents"
    [[ $DRY_RUN == 1 ]] || sg=$(aws ec2 create-security-group --group-name "$NAME" --description "Business Agents" --query GroupId --output text)
    run aws ec2 authorize-security-group-ingress --group-id "$sg" --protocol tcp --port 22 --cidr "$SSH_CIDR" >/dev/null
    run aws ec2 authorize-security-group-ingress --group-id "$sg" --protocol tcp --port 80 --cidr 0.0.0.0/0 >/dev/null
    run aws ec2 authorize-security-group-ingress --group-id "$sg" --protocol tcp --port 443 --cidr 0.0.0.0/0 >/dev/null
  fi

  say "Creating the server ($INSTANCE_TYPE)"
  local ud; ud=$(user_data_file)
  local id=i-0123456789abcdef0
  if [[ $DRY_RUN == 1 ]]; then
    run aws ec2 run-instances --image-id "$ami" --instance-type "$INSTANCE_TYPE" --key-name "$NAME" \
      --security-group-ids "$sg" --user-data "file://$ud" \
      --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=$DISK_GB,VolumeType=gp3}" \
      --metadata-options HttpTokens=required \
      --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NAME}]"
  else
    id=$(aws ec2 run-instances --image-id "$ami" --instance-type "$INSTANCE_TYPE" --key-name "$NAME" \
      --security-group-ids "$sg" --user-data "file://$ud" \
      --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=$DISK_GB,VolumeType=gp3}" \
      --metadata-options HttpTokens=required \
      --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NAME}]" \
      --query 'Instances[0].InstanceId' --output text)
    aws ec2 wait instance-running --instance-ids "$id"
  fi
  rm -f "$ud"

  # A fixed address, so the HTTPS name (<ip>.sslip.io) survives a stop/start.
  say "Attaching a fixed public IP (Elastic IP)"
  if [[ $DRY_RUN == 1 ]]; then
    run aws ec2 allocate-address --domain vpc --tag-specifications "ResourceType=elastic-ip,Tags=[{Key=Name,Value=$NAME}]"
    run aws ec2 associate-address --instance-id "$id" --allocation-id eipalloc-PLACEHOLDER
  else
    local alloc
    alloc=$(aws ec2 allocate-address --domain vpc --tag-specifications "ResourceType=elastic-ip,Tags=[{Key=Name,Value=$NAME}]" --query AllocationId --output text)
    aws ec2 associate-address --instance-id "$id" --allocation-id "$alloc" >/dev/null
  fi
  local ip; ip=$(public_ip "$id")
  say "Server $id is up at $ip"
  finish "ubuntu@$ip"
}

down() {
  need aws ""
  local id; id=$(instance_id)
  [[ -n $id ]] || die "No server called $NAME in $AWS_REGION."
  if [[ $DRY_RUN != 1 ]]; then
    read -r -p "Delete $NAME ($id) and ALL its data? Type the name to confirm: " ok
    [[ $ok == "$NAME" ]] || die "Cancelled."
  fi
  run aws ec2 terminate-instances --instance-ids "$id" >/dev/null
  [[ $DRY_RUN == 1 ]] || aws ec2 wait instance-terminated --instance-ids "$id"
  local alloc=eipalloc-PLACEHOLDER
  [[ $DRY_RUN == 1 ]] || alloc=$(aws ec2 describe-addresses --filters "Name=tag:Name,Values=$NAME" --query 'Addresses[0].AllocationId' --output text | grep -v None || true)
  [[ -z $alloc ]] || run aws ec2 release-address --allocation-id "$alloc"
  run aws ec2 delete-security-group --group-name "$NAME" || true
  run aws ec2 delete-key-pair --key-name "$NAME"
  say "Deleted."
}

case ${1:-} in
  up) up ;;
  down) down ;;
  info) id=$(instance_id); [[ -n $id ]] || die "No server called $NAME."; echo "$id $(public_ip "$id") ($AWS_REGION)" ;;
  ssh) exec ssh "$(target)" ;;
  credentials) ssh "$(target)" sudo business-agents-credentials ;;
  update) ssh "$(target)" sudo business-agents-update ;;
  *) usage ;;
esac
