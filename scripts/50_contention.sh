#!/usr/bin/env bash
# Does CPU contention cause the slim server's latency tail? (review: vary
# concurrency and vCPUs to test the explanation directly.)
#
#   export DATA_KEY_B64=$(cat kms/plaintext_key.b64)
#   ./scripts/50_contention.sh setup     # allocator to 6 vCPUs (needs a restart of the service)
#   ./scripts/50_contention.sh run       # 5 client counts x 3 vCPU counts, both images (~1.5-2 h)
#   ./scripts/50_contention.sh pack      # bench/contention_<type>.tgz
#
# Grid: clients 1, 2, 4, 8, 16 x enclave vCPUs 2, 4, 6; Python and slim image at
# 1 GiB; 1000-record requests; 10 randomised rounds per grid point. The slim
# server also reports Go scheduling latency and GC pauses for each run.
# If the tail is CPU contention, slim p99 and scheduling latency should fall
# when clients <= vCPUs and when vCPUs grow at fixed clients; GC pauses should
# stay flat.
#
# Override with CLIENTS="1 8" CPUS="2 6" ROUNDS=5 SIZES="1,1000".
set -euo pipefail
cd "$(dirname "$0")/.."

CLIENTS=${CLIENTS:-1 2 4 8 16}
CPUS=${CPUS:-2 4 6}
ROUNDS=${ROUNDS:-10}
SIZES=${SIZES:-1000}
TOKEN=$(curl -s -X PUT http://169.254.169.254/latest/api/token \
    -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' || true)
ITYPE=$(curl -s -H "X-aws-ec2-metadata-token: $TOKEN" \
    http://169.254.169.254/latest/meta-data/instance-type || echo unknown)
LOG=bench/contention_${ITYPE}_runs.txt
MAXCPU=$(echo $CPUS | tr ' ' '\n' | sort -n | tail -1)

case "${1:-}" in
setup)
    sudo tee /etc/nitro_enclaves/allocator.yaml >/dev/null <<YAML
---
memory_mib: 8192
cpu_count: $MAXCPU
YAML
    sudo systemctl restart nitro-enclaves-allocator.service || {
        echo "allocator restart failed: the instance may not have $MAXCPU spare vCPUs"
        echo "(an 8-vCPU instance has 6; try CPUS=\"2 4\"), or sudo reboot and retry"; exit 1; }
    echo "allocator: $MAXCPU vCPUs, 8192 MiB"
    ;;
run)
    : "${DATA_KEY_B64:?export DATA_KEY_B64=\$(cat kms/plaintext_key.b64) first}"
    sudo systemctl enable --now nitro-enclaves-vsock-proxy.service
    : > "$LOG"
    for c in $CPUS; do
      for n in $CLIENTS; do
        echo "== vCPUs $c, clients $n"
        python3 bench/steady_paired.py \
            --configs enclave/app.eif:1024,enclave/app_slim.eif:1024 \
            --cpus "$c" --concurrency "$n" --rounds "$ROUNDS" \
            --batch 0 --sizes "$SIZES"
        echo "cpus=$c clients=$n $(ls -t bench/steady_*_summary.md | head -1)" >> "$LOG"
      done
    done
    cat "$LOG"
    ;;
pack)
    files=$(awk '{print $3}' "$LOG" | sed 's/_summary\.md$//' | xargs -I{} sh -c 'ls {}*')
    tar czf "bench/contention_$ITYPE.tgz" "$LOG" $files
    echo "archive: bench/contention_$ITYPE.tgz"
    ;;
*)
    sed -n '2,18p' "$0"; exit 1 ;;
esac
