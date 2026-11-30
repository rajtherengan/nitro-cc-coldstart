#!/usr/bin/env bash
# Phase-level cold-start sweep. Run 45_build_padded.sh first.
#
# Defaults reproduce the size sweep of the paper's cold-start figure, now split
# into phases. Override any of:
#   SIZES="0 128 512"  MEMORY="3072,6144"  CPUS="2,4"  TRIALS=10  KMS=1
#
# The allocator must reserve at least max(MEMORY) MiB and max(CPUS) vCPUs:
# edit /etc/nitro_enclaves/allocator.yaml and restart
# nitro-enclaves-allocator.service before a memory or vCPU sweep.
set -euo pipefail
cd "$(dirname "$0")/.."

SIZES=${SIZES-"0 64 128 256 384 512"}
MEMORY=${MEMORY:-3072}
CPUS=${CPUS:-2}
TRIALS=${TRIALS:-10}
STAMP=$(date +%Y%m%d_%H%M)
OUT=bench/phases_${STAMP}.csv

EIFS=""
for N in $SIZES; do EIFS="${EIFS:+$EIFS,}enclave/app_pad${N}.eif"; done
[ -n "${EXTRA_EIFS:-}" ] && EIFS="$EIFS,$EXTRA_EIFS"

{
    echo "date_utc: $(date -u +%FT%TZ)"
    echo "instance_type: $(curl -s -H "X-aws-ec2-metadata-token: $(curl -s -X PUT \
        http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')" \
        http://169.254.169.254/latest/meta-data/instance-type || echo unknown)"
    echo "kernel: $(uname -r)"
    echo "nitro_cli: $(nitro-cli --version 2>/dev/null || echo unknown)"
    echo "allocator:"; sed 's/^/  /' /etc/nitro_enclaves/allocator.yaml
    echo "hugepages:"; grep -i huge /proc/meminfo | sed 's/^/  /'
    echo "cpu_model: $(lscpu | sed -n 's/^Model name: *//p' | head -1)"
    echo "hugepages_1g: $(cat /sys/kernel/mm/hugepages/hugepages-1048576kB/nr_hugepages 2>/dev/null || echo n/a)"
    echo "git_commit: $(git rev-parse --short HEAD 2>/dev/null || echo none)"
    echo "eifs: $EIFS"; echo "memory: $MEMORY"; echo "cpus: $CPUS"; echo "trials: $TRIALS"
} > "bench/phases_${STAMP}.env.txt"

ARGS=(--eif "$EIFS" --memory "$MEMORY" --cpus "$CPUS" --trials "$TRIALS" --out "$OUT")
[ "${KMS:-0}" = "1" ] && ARGS+=(--kms)

python3 bench/coldstart_phases.py "${ARGS[@]}"
python3 bench/analyze_coldstart.py "$OUT"
