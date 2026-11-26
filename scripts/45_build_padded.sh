#!/usr/bin/env bash
# Build EIFs that differ only in size, for the phase-level cold-start sweep.
#   SIZES="0 64 128 256 512" PAD_SRC=urandom ./scripts/45_build_padded.sh
# Writes enclave/app_pad<N>[_zero].eif and enclave/measurements_pad<N>.json.
# Every padded image has its own PCR0: KMS runs (--kms) need those PCR0s in the
# key policy, or run --kms on app.eif only.
set -euo pipefail
cd "$(dirname "$0")/.."

SIZES=${SIZES:-"0 64 128 256 384 512"}
PAD_SRC=${PAD_SRC:-urandom}
SUFFIX=""
[ "$PAD_SRC" = "zero" ] && SUFFIX="_zero"

docker build -t cc-enclave:latest -f enclave/Dockerfile .

for N in $SIZES; do
    TAG="cc-enclave:pad${N}${SUFFIX}"
    docker build -t "$TAG" -f enclave/Dockerfile.pad \
        --build-arg PAD_MIB="$N" --build-arg PAD_SRC="$PAD_SRC" enclave
    nitro-cli build-enclave --docker-uri "$TAG" \
        --output-file "enclave/app_pad${N}${SUFFIX}.eif" \
        > "enclave/measurements_pad${N}${SUFFIX}.json"
    printf '%-28s %s\n' "app_pad${N}${SUFFIX}.eif" \
        "$(du -h "enclave/app_pad${N}${SUFFIX}.eif" | cut -f1)"
done
