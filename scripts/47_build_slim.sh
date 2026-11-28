#!/usr/bin/env bash
# Build the slim enclave images for the cold-start reduction experiment.
#   ./scripts/47_build_slim.sh
# Writes:
#   enclave/app_slim.eif         static Go server + kmstool (attested KMS works)
#   enclave/app_slim_nokms.eif   static Go server only (lower bound on image size)
#   enclave/measurements_slim*.json
# app_slim.eif has its own PCR0: KMS runs need it in the key policy
# (./aws/tighten_key_policy.sh <PCR0>, run on your laptop).
set -euo pipefail
cd "$(dirname "$0")/.."

build() {  # $1 = WITH_KMS, $2 = suffix
    docker build -t "cc-enclave:slim$2" -f enclave/Dockerfile.slim \
        --build-arg WITH_KMS="$1" .
    nitro-cli build-enclave --docker-uri "cc-enclave:slim$2" \
        --output-file "enclave/app_slim$2.eif" > "enclave/measurements_slim$2.json"
}

build 0 _nokms
build 1 ""

echo
printf '%-24s %8s   %s\n' image size PCR0
for s in _nokms "" ; do
    f="enclave/app_slim$s.eif"
    printf '%-24s %8s   %s\n' "$(basename "$f")" \
        "$(du -h "$f" | cut -f1)" \
        "$(jq -r .Measurements.PCR0 "enclave/measurements_slim$s.json")"
done
[ -f enclave/app.eif ] && printf '%-24s %8s   (current image, for comparison)\n' \
    app.eif "$(du -h enclave/app.eif | cut -f1)"
