# Phase-level cold start (follow-up study)

The paper's cold-start result is one line: about **1.78 s + 13.95 ms per MiB of
EIF** (R² = 0.9999 on `coldstart_20260915_0045.csv`), i.e. the enclave becomes
reachable at roughly **72 MiB/s of image**. That rate is far below memory copy
or SHA-384 speed, so most of the size-dependent cost is going somewhere
specific. This harness finds where.

## What gets measured

`bench/coldstart_phases.py` timestamps each trial on three clocks, none of which
need `--debug-mode` (so PCRs are real and KMS still works):

| Source | Marks |
|---|---|
| parent clock | `run-enclave` called, nitro-cli's "Start allocating memory" / "Started enclave" lines, CLI exit, first vsock connect, first reply |
| guest clock (`CLOCK_BOOTTIME`, via the new `boot_info` op) | guest kernel clock start, app process created, first line of `app.py`, imports done, listening |
| guest kernel log (`/dev/kmsg`) | initramfs unpack start/end, `Run /init` (when the kernel logs them) |
| `nitro_enclaves.log` | every nitro-cli log line, re-based to the same t0 (saved to the `.jsonl`) |

The guest clock is mapped onto the parent clock with one vsock round trip
(error under half the RTT, recorded as `sync_rtt_ms`).

Note: `CLOCK_BOOTTIME` starts when the guest kernel's timekeeping starts, so
"guest kernel clock starts" includes everything before it: CLI work, memory
allocation, copying the EIF into enclave memory, measurement into the PCRs,
and early kernel decompression. The `nitro_enclaves.log` lines and the
memory/vCPU sweeps are how to split that block further.

## Runbook

```bash
# 0. allocator must cover the largest memory and vCPU count you sweep
#    (/etc/nitro_enclaves/allocator.yaml, then restart the allocator service)

# 1. images that differ only in size (incompressible padding)
SIZES="0 64 128 256 384 512" ./scripts/45_build_padded.sh
#    same sizes, compressible padding: tests whether anything decompresses
SIZES="256 512" PAD_SRC=zero ./scripts/45_build_padded.sh

# 2. size sweep, 10 rounds, config order randomised per round
./scripts/46_coldstart_phases.sh
#    add the zero-padded images to the same run so they share the host state
EXTRA_EIFS=enclave/app_pad256_zero.eif,enclave/app_pad512_zero.eif ./scripts/46_coldstart_phases.sh

# 3. memory and vCPU sweeps at a fixed image
SIZES="256" MEMORY="2048,4096,8192" CPUS="2" ./scripts/46_coldstart_phases.sh
SIZES="256" MEMORY="4096" CPUS="2,4,6" ./scripts/46_coldstart_phases.sh

# 4. time-to-first-secret (unpadded image; its PCR0 must be in the key policy)
SIZES="" EXTRA_EIFS=enclave/app.eif KMS=1 ./scripts/46_coldstart_phases.sh

# re-analyse any run
python3 bench/analyze_coldstart.py bench/phases_YYYYMMDD_HHMM.csv
```

Changing `app.py` (the `boot_info` op) changes PCR0, so rebuild and update the
KMS key policy before step 4.

Outputs per run: `phases_*.csv` (one row per trial), `phases_*.jsonl` (raw CLI
output, nitro-cli log, full kernel log for the first trial of each config),
`phases_*.env.txt`, and `phases_*_analysis/` with `summary.md`,
`attribution.csv`, `table_phases.tex` and `fig_phases.pdf`.

## Questions each run answers

1. **Where does the ~14 ms/MiB go?** `attribution.csv` splits the slope across
   segments: host-side launch (before the guest clock starts) vs kernel
   unpacking the initramfs vs everything after `/init`.
2. **Does content matter or only size?** Compare `app_pad512` and
   `app_pad512_zero`. Equal times mean the cost is copying and measuring bytes;
   a gap means compression or decompression is on the path.
3. **Does enclave memory size cost time?** The memory sweep isolates allocation
   and zeroing cost from image size.
4. **Do vCPUs help?** If the slope drops with more vCPUs, the size-dependent
   work is parallel inside the guest; if not, it is host-side or serial.
5. **What does a cold start cost before the app can do real work?**
   `first_secret` adds the attested KMS unwrap to the boot phases.

## Next comparison (separate run)

Nitro Sandboxes (announced 9 Nov 2026) launch through the same Nitro Enclaves
driver but take memory from a pool reserved at boot and can either measure a
kernel + initrd at launch or launch a prebuilt image. The same `boot_info`
op and guest-clock method work inside a sandbox guest, so the identical
analysis gives Enclaves vs Sandboxes (confidential) vs Sandboxes (direct) on
the same images.

## Reduction experiment: the slim image

Fitted on 9 configs / 90 trials (size sweep `phases_20261128_1938` + memory
sweep `phases_20261128_2027`), within 33 ms everywhere, R² = 0.99997:

    cold start ≈ 0.475 s + 13.93 ms × EIF (MiB) + 0.453 s × enclave memory (GiB)

vCPU count has no effect, and padding content (zeros vs random) has none either.
So the two levers are bytes in the image and memory given to the enclave.
`enclave/slim/` tests the first: a static Go server with the same protocol
(`boot_info`, `init` via kmstool, `ping`) in a `FROM scratch` image.

```bash
# needs enclave/bin/kmstool_enclave_cli and enclave/bin/libnsm.so (see Dockerfile)
./scripts/47_build_slim.sh          # prints sizes and PCR0s

# A. boot floor vs the current image, same run, three memory sizes
SIZES="0" EXTRA_EIFS=enclave/app_slim_nokms.eif,enclave/app_slim.eif \
  MEMORY="512,1024,3072" ./scripts/46_coldstart_phases.sh

# B. time to first secret with the slim image
#    on the laptop: ./aws/tighten_key_policy.sh <PCR0 of app_slim.eif>
SIZES="" EXTRA_EIFS=enclave/app_slim.eif MEMORY="1024,3072" KMS=1 \
  ./scripts/46_coldstart_phases.sh
#    afterwards, re-tighten to app.eif's PCR0 if you need the Python image again
```

If nitro-cli refuses 512 MiB (minimum depends on the allocator's hugepage
size), drop it and use `MEMORY="1024,2048,3072"`.

Compare B against the Python image's time to first secret at 3072 MiB
(`phases_20261128_2159` / `_2201`: 4.73–4.77 s). Predicted for the slim image:
plug its EIF size into the formula above. Where it lands off the line is a
finding too: it means part of the constant depends on what is in the image.

## Review follow-ups

Each run below answers one reviewer concern. Clock alignment now uses five
probes after the timed path and keeps the tightest (`sync_rtt_ms`,
`sync_rtt_max_ms` in every row), and every analysis now writes `spread.csv`
(p50, p95, IQR, min, max per configuration).

**Concern 2: is memory charged in steps?** Probe around the boundaries with the
two images that bracket the size range:

```bash
SIZES="256" EXTRA_EIFS=enclave/app_slim_nokms.eif \
  MEMORY="768,1024,1280,1536,2048,2560" ./scripts/46_coldstart_phases.sh
```
The allocator must hold at least 2560 MiB. If nitro-cli refuses a size (for
example one that is not a whole number of hugepages), the row records the
refusal, which is itself a finding.

**Concern 3: other instance families.** Provision a second and a third
instance type that support Nitro Enclaves (for example c7i.2xlarge and a
Graviton type such as c7g.2xlarge; check the supported-instances list first),
rebuild every image on that instance, and repeat the size and memory sweeps:

```bash
./scripts/45_build_padded.sh && ./scripts/47_build_slim.sh
./scripts/46_coldstart_phases.sh
SIZES="256" MEMORY="2048,4096,8192" ./scripts/46_coldstart_phases.sh
```

**Concern 4: uncertainty.** After the sweeps, fit with bootstrap intervals and
residuals, testing on the slim runs:

```bash
python3 bench/fit_model.py --fit bench/phases_SIZE.csv,bench/phases_MEMORY.csv \
  --heldout bench/phases_SLIM.csv --out bench/model_fit
```

**Concern 5: same functionality.** The slim server now implements the
aggregation workload (identical outputs to `common/workload.py` on 211 test
requests, including rounding ties). Compare steady-state latency through the
gateway; both images must be approved in the key policy:

```bash
EIF=enclave/app.eif      MEMORY=3072 ./scripts/20_run_enclave.sh   # terminal 1
python3 bench/latency.py --url http://localhost:8080 --label python  # terminal 2
EIF=enclave/app_slim.eif MEMORY=1024 ./scripts/20_run_enclave.sh
python3 bench/latency.py --url http://localhost:8080 --label slim
```
Rebuild `app_slim.eif` first (`./scripts/47_build_slim.sh`): the workload
changes its PCR0.

**Concern 6: attestation allows and denies.**

```bash
./scripts/48_attestation_checks.sh build     # prints the allow_pcr0s.sh command
# laptop: ./aws/allow_pcr0s.sh <app PCR0> <slim PCR0>
./scripts/48_attestation_checks.sh run
```
Expected: `app.eif` and `app_slim.eif` RELEASED, `app_slim_mod.eif` and the
parent DENIED. A check reported as ERROR proves nothing either way; its error
text is in `bench/attest_<stamp>.md`.

## Second review round

**Stage timing.** Both servers now return `stages_us` with every aggregation
reply: `frame_decode` (JSON-decoding the request frame), `b64`, `decrypt`
(AES-GCM), `records_decode` (JSON-decoding the records) and `aggregate`.
Results are unchanged (211-request equivalence test re-run). Both images get
new PCR0 values: rebuild and re-approve them.

**Steady state, repeated and unconfounded.** `bench/steady_paired.py` runs
Python and slim at 1 and 3 GiB, 10 randomized rounds, directly over vsock. Per
run: time to key, a 10,000-request batch timed from launch (T(N) measured),
then p50/p99/throughput/stage times per payload size. The summary gives 95%
intervals over runs, paired slim-minus-Python differences and the break-even
from measured throughput.

```bash
export DATA_KEY_B64=$(cat kms/plaintext_key.b64)
python3 bench/steady_paired.py --images enclave/app.eif,enclave/app_slim.eif \
  --memory 1024,3072 --rounds 10
```

**Key release with more launches.**

```bash
SIZES="" EXTRA_EIFS=enclave/app.eif,enclave/app_slim.eif MEMORY="1024,3072" \
  KMS=1 TRIALS=50 ./scripts/46_coldstart_phases.sh
```

**Second instance family.** `aws/launch_extra_instance.sh <type>` starts an
enclave-enabled instance reusing the stack. On it, rebuild all images and run
the size sweep, the memory-boundary sweep and the slim comparison; terminate
with `--terminate <type>`.

## Third review round

**Go tail latency.** The slim server answers `rt_reset` / `rt_stats` (Go
runtime metrics over a window: GC pause histogram, scheduling latency,
allocations per request, GC CPU share) and `set_gc` (GOGC and soft memory
limit at run time, no rebuild). `steady_paired.py --gogc 100,400,off` runs the
slim server under each setting and reports the metrics next to p99; if p99
does not move when GC is reduced or off, GC is not the cause.

**Break-even beyond the crossover.** `--batch 50000` times every completion up
to 50,000 requests from launch; the summary gives T(N) with 95% intervals at
1k-50k, paired slim-minus-Python differences per round, how many rounds the
slim image finished first, and N* computed per round from that round's own
ready time and throughput.

**Measurement boundaries.** `--transport vsock` (enclave + transport, used for
stage analysis) and `--transport gateway` (end to end through the parent's
HTTP gateway, as in an application). In-enclave processing is `service_us`
and `stages_us` in either mode.

**Cross-instance replication.** On an instance from
`aws/launch_extra_instance.sh`: `scripts/49_cross_instance.sh build | boot |
kms | fit` runs the targeted set (size 175-687 MiB, memory 1-8 GiB,
granularity 1024-2560 MiB, slim vs Python) and fits the model there.
