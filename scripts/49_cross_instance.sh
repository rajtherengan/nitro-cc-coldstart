#!/usr/bin/env bash
# Targeted replication on another instance family (review: cross-instance
# validation). Run on an instance launched with aws/launch_extra_instance.sh.
#
#   ./scripts/49_cross_instance.sh build   # images + allocator (~20 min)
#   ./scripts/49_cross_instance.sh boot    # sweeps A-D, no KMS (~30 min)
#   (laptop) ./aws/allow_pcr0s.sh <PCR0s printed by `build`, plus any others still in use>
#   ./scripts/49_cross_instance.sh kms     # E: Python vs slim time to first secret (~10 min)
#   ./scripts/49_cross_instance.sh fit     # model on this instance + archive
#
#   A  size sweep        app_pad0/128/256/512 (175, 303, 431, 687 MiB), 3 GiB
#   B  memory sweep      app_pad256 at 1, 2, 4, 8 GiB
#   C  granularity       app_slim_nokms at 1024, 1280, 2048, 2560 MiB
#   D  slim boot         app_slim_nokms, app_slim, app_pad0 at 1 and 3 GiB
#   E  key release       app (3 GiB) vs app_slim (1 GiB) and both at 1 GiB, KMS, 20 launches
# The model is fitted on A + B and tested on C + D, as on the m5.2xlarge.
set -euo pipefail
cd "$(dirname "$0")/.."

TOKEN=$(curl -s -X PUT http://169.254.169.254/latest/api/token \
    -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' || true)
ITYPE=$(curl -s -H "X-aws-ec2-metadata-token: $TOKEN" \
    http://169.254.169.254/latest/meta-data/instance-type || echo unknown)
LOG=bench/cross_${ITYPE}_runs.txt

latest() { ls -t bench/phases_*.csv | head -1; }
run() {  # $1 = label, rest = env assignments for 46
    local label=$1; shift
    env "$@" ./scripts/46_coldstart_phases.sh
    echo "$label $(latest)" >> "$LOG"
}

case "${1:-}" in
build)
    sudo tee /etc/nitro_enclaves/allocator.yaml >/dev/null <<'YAML'
---
memory_mib: 8192
cpu_count: 2
YAML
    sudo systemctl restart nitro-enclaves-allocator.service || {
        echo "allocator restart failed: sudo reboot, reconnect, then rerun 'build'"; exit 1; }
    mkdir -p enclave/bin
    if [ ! -x enclave/bin/kmstool_enclave_cli ]; then
        [ -d ~/aws-nitro-enclaves-sdk-c ] || git clone --depth 1 \
            https://github.com/aws/aws-nitro-enclaves-sdk-c ~/aws-nitro-enclaves-sdk-c
        (cd ~/aws-nitro-enclaves-sdk-c/bin/kmstool-enclave-cli && ./build.sh)
        cp ~/aws-nitro-enclaves-sdk-c/bin/kmstool-enclave-cli/{kmstool_enclave_cli,libnsm.so} enclave/bin/
    fi
    pip3 install --user matplotlib numpy >/dev/null 2>&1 || true
    ./scripts/10_build_enclave.sh
    SIZES="0 128 256 512" ./scripts/45_build_padded.sh
    ./scripts/47_build_slim.sh
    ls kms/wrapped_key.b64 >/dev/null 2>&1 || ./scripts/05_make_data_key.sh
    echo
    echo "Instance $ITYPE. Approve these on the laptop before 'kms':"
    echo "  app.eif       $(jq -r .Measurements.PCR0 enclave/measurements.json)"
    echo "  app_slim.eif  $(jq -r .Measurements.PCR0 enclave/measurements_slim.json)"
    ;;
boot)
    : > "$LOG"
    run A SIZES="0 128 256 512" MEMORY=3072
    run B SIZES="256" MEMORY="1024,2048,4096,8192"
    run C SIZES="" EXTRA_EIFS=enclave/app_slim_nokms.eif MEMORY="1024,1280,2048,2560"
    run D SIZES="0" EXTRA_EIFS=enclave/app_slim_nokms.eif,enclave/app_slim.eif MEMORY="1024,3072"
    cat "$LOG"
    ;;
kms)
    sudo systemctl enable --now nitro-enclaves-vsock-proxy.service
    run E SIZES="" EXTRA_EIFS=enclave/app.eif,enclave/app_slim.eif MEMORY="1024,3072" \
        KMS=1 TRIALS=20
    ;;
fit)
    A=$(awk '$1=="A"{print $2}' "$LOG"); B=$(awk '$1=="B"{print $2}' "$LOG")
    C=$(awk '$1=="C"{print $2}' "$LOG"); D=$(awk '$1=="D"{print $2}' "$LOG")
    python3 bench/fit_model.py --fit "$A,$B" --heldout "$C,$D" --out "bench/model_fit_$ITYPE"
    tar czf "bench/cross_$ITYPE.tgz" "$LOG" "bench/model_fit_$ITYPE" \
        $(awk '{print $2}' "$LOG" | sed 's/\.csv$//' | xargs -I{} sh -c 'ls {}*' 2>/dev/null)
    echo "archive: bench/cross_$ITYPE.tgz"
    ;;
*)
    sed -n '2,18p' "$0"; exit 1 ;;
esac
