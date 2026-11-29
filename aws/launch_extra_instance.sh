#!/usr/bin/env bash
# Launch one more enclave-enabled instance of another type, reusing the
# existing stack (KMS key, role/profile, security group, key pair), for the
# cross-instance replication (review: generality across instance families).
#
#   ./aws/launch_extra_instance.sh c7i.2xlarge
#   ./aws/launch_extra_instance.sh m7g.2xlarge      # Graviton (arm64)
#
# Records the instance in aws/.stack.<type>. To remove it:
#   ./aws/launch_extra_instance.sh --terminate c7i.2xlarge
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/.stack"

if [ "${1:-}" = "--terminate" ]; then
    T=${2:?instance type}
    source "$HERE/.stack.$T"
    aws ec2 terminate-instances --region "$REGION" --instance-ids "$EXTRA_INSTANCE" >/dev/null
    aws ec2 wait instance-terminated --region "$REGION" --instance-ids "$EXTRA_INSTANCE"
    mv "$HERE/.stack.$T" "$HERE/.stack.$T.done"
    echo "terminated $EXTRA_INSTANCE ($T)"
    exit 0
fi

TYPE=${1:?usage: launch_extra_instance.sh <instance-type>}
[ -e "$HERE/.stack.$TYPE" ] && { echo "aws/.stack.$TYPE exists: already launched?"; exit 1; }
: "${SG:?SG missing from aws/.stack}" "${PROFILE:?PROFILE missing from aws/.stack}"
KEYPAIR=${KEYPAIR:-$NAME-key}

INFO=$(aws ec2 describe-instance-types --region "$REGION" --instance-types "$TYPE" \
    --query 'InstanceTypes[0].[ProcessorInfo.SupportedArchitectures[0],NitroEnclavesSupport,VCpuInfo.DefaultVCpus]' \
    --output text)
read -r ARCH ENCL VCPU <<<"$INFO"
echo "$TYPE: arch $ARCH, enclaves '$ENCL', $VCPU vCPUs"
if [ "$ENCL" = "unsupported" ]; then
    echo "Nitro Enclaves not supported on $TYPE: pick another type"; exit 1
elif [ "$ENCL" != "supported" ]; then
    echo "warning: enclave support for $TYPE not reported ($ENCL); trying anyway"
fi
case "$ARCH" in
  x86_64) PARAM=al2023-ami-kernel-6.1-x86_64 ;;
  arm64)  PARAM=al2023-ami-kernel-6.1-arm64 ;;
  *) echo "unsupported arch $ARCH"; exit 1 ;;
esac
AMI=$(aws ssm get-parameters --region "$REGION" \
    --names "/aws/service/ami-amazon-linux-latest/$PARAM" \
    --query 'Parameters[0].Value' --output text)

ID=$(aws ec2 run-instances --region "$REGION" \
    --image-id "$AMI" --instance-type "$TYPE" --key-name "$KEYPAIR" \
    --security-group-ids "$SG" --iam-instance-profile "Name=$PROFILE" \
    --enclave-options Enabled=true \
    --block-device-mappings \
        'DeviceName=/dev/xvda,Ebs={VolumeSize=30,VolumeType=gp3,DeleteOnTermination=true}' \
    --user-data "file://$HERE/bootstrap-userdata.sh" \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NAME-$TYPE}]" \
    --query 'Instances[0].InstanceId' --output text)
echo "waiting for $ID ..."
aws ec2 wait instance-running --region "$REGION" --instance-ids "$ID"
IP=$(aws ec2 describe-instances --region "$REGION" --instance-ids "$ID" \
    --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
printf 'EXTRA_INSTANCE=%s\nEXTRA_IP=%s\nEXTRA_TYPE=%s\nEXTRA_ARCH=%s\n' \
    "$ID" "$IP" "$TYPE" "$ARCH" > "$HERE/.stack.$TYPE"

cat <<EOF

$TYPE ($ARCH) running: $ID at $IP. Bootstrap takes ~3 minutes, then:
  rsync -az -e "ssh -i aws/$KEYPAIR.pem -o StrictHostKeyChecking=accept-new" \\
      --exclude aws --exclude '*.pem' --exclude 'enclave/*.eif' --exclude 'enclave/bin/*' \\
      ./ ec2-user@$IP:~/nitro-cc/
  ssh -i aws/$KEYPAIR.pem ec2-user@$IP
Every image must be rebuilt on this instance (new PCR0s: approve them with
allow_pcr0s.sh before any KMS run).
EOF
