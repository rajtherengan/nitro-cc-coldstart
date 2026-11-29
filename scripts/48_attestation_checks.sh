#!/usr/bin/env bash
# Attestation allow/deny checks for the paper (review concern 6).
#
#   ./scripts/48_attestation_checks.sh build   # on the instance
#   (on the laptop) ./aws/allow_pcr0s.sh <app PCR0> <slim PCR0>   # printed by `build`
#   ./scripts/48_attestation_checks.sh run     # on the instance
#
# Expected:  app.eif RELEASED, app_slim.eif RELEASED,
#            app_slim_mod.eif DENIED (one extra file, so a different PCR0),
#            parent without attestation DENIED.
set -euo pipefail
cd "$(dirname "$0")/.."

case "${1:-}" in
build)
    [ -f enclave/app.eif ] && [ -f enclave/app_slim.eif ] || {
        echo "build app.eif (10_build_enclave.sh) and app_slim.eif (47_build_slim.sh) first"; exit 1; }
    # The modified image: identical to app_slim plus one inert file.
    CTX=$(mktemp -d)
    echo "modified $(date -u +%FT%TZ)" > "$CTX/MODIFIED"
    printf 'FROM cc-enclave:slim\nCOPY MODIFIED /app/MODIFIED\n' > "$CTX/Dockerfile"
    docker build -t cc-enclave:slim_mod "$CTX"
    rm -rf "$CTX"
    nitro-cli build-enclave --docker-uri cc-enclave:slim_mod \
        --output-file enclave/app_slim_mod.eif > enclave/measurements_slim_mod.json
    APP=$(jq -r .Measurements.PCR0 enclave/measurements.json)
    SLIM=$(jq -r .Measurements.PCR0 enclave/measurements_slim.json)
    MOD=$(jq -r .Measurements.PCR0 enclave/measurements_slim_mod.json)
    echo
    echo "PCR0 app.eif          $APP"
    echo "PCR0 app_slim.eif     $SLIM"
    echo "PCR0 app_slim_mod.eif $MOD   (must NOT be approved)"
    echo
    echo "On your laptop, approve exactly the first two:"
    echo "  ./aws/allow_pcr0s.sh $APP $SLIM"
    echo "Then here:  ./scripts/48_attestation_checks.sh run"
    ;;
run)
    sudo systemctl enable --now nitro-enclaves-vsock-proxy.service
    python3 bench/attest_checks.py \
        --allow enclave/app.eif,enclave/app_slim.eif \
        --deny enclave/app_slim_mod.eif \
        --parent-check
    ;;
*)
    sed -n '2,12p' "$0"; exit 1 ;;
esac
