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
