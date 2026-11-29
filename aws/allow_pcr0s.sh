#!/usr/bin/env bash
# Gate the KMS key on a SET of enclave images: kms:Decrypt succeeds only for
# calls whose attestation document carries one of the given PCR0 values.
#
#   ./aws/allow_pcr0s.sh <PCR0> [<PCR0> ...]
#
# Same policy as tighten_key_policy.sh, except that the condition takes a list
# (StringEqualsIgnoreCase with an array matches any of its values). Used by the
# attestation checks, which need the Python image and the slim image approved
# at the same time and a modified slim image NOT approved.
set -euo pipefail

[ $# -ge 1 ] || { echo "usage: allow_pcr0s.sh <PCR0> [<PCR0> ...]"; exit 1; }
for p in "$@"; do
    [[ "$p" =~ ^[0-9a-fA-F]{96}$ ]] || { echo "not a 96-hex-char PCR0 (got ${#p} chars): $p"; exit 1; }
done
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/.stack"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
LIST=$(printf '"%s",' "$@"); LIST="[${LIST%,}]"

POLICY=$(cat <<JSON
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "AdminManagesKeyButCannotUseIt",
      "Effect": "Allow",
      "Principal": { "AWS": "arn:aws:iam::$ACCOUNT:root" },
      "Action": ["kms:Describe*", "kms:List*", "kms:Get*", "kms:Put*",
                 "kms:Update*", "kms:Revoke*", "kms:Disable*", "kms:Enable*",
                 "kms:ScheduleKeyDeletion", "kms:CancelKeyDeletion",
                 "kms:CreateAlias", "kms:DeleteAlias", "kms:TagResource"],
      "Resource": "*"
    },
    {
      "Sid": "ParentEncryptsOnly",
      "Effect": "Allow",
      "Principal": { "AWS": "arn:aws:iam::$ACCOUNT:role/$ROLE" },
      "Action": ["kms:Encrypt", "kms:GenerateDataKey"],
      "Resource": "*"
    },
    {
      "Sid": "DecryptOnlyInsideTheAttestedEnclave",
      "Effect": "Allow",
      "Principal": { "AWS": "arn:aws:iam::$ACCOUNT:role/$ROLE" },
      "Action": "kms:Decrypt",
      "Resource": "*",
      "Condition": {
        "StringEqualsIgnoreCase": {
          "kms:RecipientAttestation:PCR0": $LIST
        }
      }
    }
  ]
}
JSON
)

aws kms put-key-policy --region "$REGION" --key-id "$KEY_ID" \
    --policy-name default --policy "$POLICY"
echo "Key $KEY_ID now gated on $# PCR0 value(s):"
printf '  %s\n' "$@"
