#!/usr/bin/env python3
"""
Phase-level cold-start measurement for Nitro Enclaves.

40_measure_boot.sh reports one number: run-enclave -> first vsock accept. This
script splits that number into phases, using three clocks that need no debug
mode (so PCRs stay real and KMS still works):

  host   CLOCK_MONOTONIC on the parent: t0 = just before `nitro-cli run-enclave`
  cli    timestamped stdout lines of nitro-cli ("Start allocating memory...",
         "Started enclave ...") and the moment it returns (it returns after the
         enclave's init sends its heartbeat on vsock port 9000)
  guest  CLOCK_BOOTTIME inside the enclave, reported by the `boot_info` op in
         enclave/app.py, plus kernel log (/dev/kmsg) markers

The guest clock is mapped onto the host clock with round trips:
    guest_zero_host = midpoint(send, recv) - guest_now
The guest reads its clock between receiving a probe and replying, so the error
is at most half that probe's round trip, whatever the processing time.
--sync-probes probes are sent after the timed path and the shortest is used:
sync_rtt_ms records it, sync_rtt_max_ms the longest.

Phases written per trial (seconds since t0):
    alloc_print     nitro-cli prints "Start allocating memory"
    started_print   nitro-cli prints "Started enclave"
    cli_return      nitro-cli exits
    guest_zero      guest kernel clock starts      <- end of host-side launch
    k_unpack        kernel starts unpacking the initramfs (if logged)
    k_free_initrd   kernel finished with the initramfs (if logged)
    k_run_init      kernel hands over to /init
    proc_start      app.py process created (10 ms resolution)
    py_start        first line of app.py runs
    imports_done    app imports finished (cryptography etc.)
    listen          app listening on vsock
    accept          parent's first successful connect
    first_secret    attested KMS unwrap finished (--kms only)
    first_reply     first application reply (ping after init with --kms;
                    otherwise the boot_info reply)

Example (on the parent instance, enclave not running):
    python3 bench/coldstart_phases.py \
        --eif enclave/app.eif,enclave/app_pad256.eif \
        --memory 3072 --cpus 2 --trials 10

Sweeps run every config once per round, in a seeded random order, so slow
drift on the host cannot masquerade as a config effect.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import random
import re
import socket
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.protocol import recv_frame, send_frame  # noqa: E402

NE_LOG = "/var/log/nitro_enclaves/nitro_enclaves.log"
PORT = int(os.environ.get("ENCLAVE_PORT", "5005"))
LOG_RE = re.compile(r"\[(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)Z\]")

MARKER_COLS = {
    "Unpacking initramfs": "k_unpack",
    "Trying to unpack rootfs": "k_unpack_alt",
    "Freeing initrd memory": "k_free_initrd",
    "Run /init": "k_run_init",
}

COLUMNS = [
    "round", "order", "trial", "label", "eif", "eif_bytes", "eif_mib",
    "memory_mib", "cpus", "ok", "error",
    "alloc_print", "started_print", "cli_return", "guest_zero",
    "k_unpack", "k_unpack_alt", "k_free_initrd", "k_run_init",
    "proc_start", "py_start", "imports_done", "listen", "accept",
    "first_secret", "first_reply", "kms_unwrap_ms", "sync_rtt_ms",
    "sync_rtt_max_ms", "sync_probes", "kmsg_count",
]


def now() -> float:
    return time.monotonic()


# --------------------------------------------------------------------------- #
# launching
# --------------------------------------------------------------------------- #
def terminate_all(local_proc=None) -> None:
    if local_proc is not None:
        local_proc.terminate()
        local_proc.wait(timeout=10)
        return
    subprocess.run(["nitro-cli", "terminate-enclave", "--all"],
                   capture_output=True, timeout=60)


def launch(args, eif: str, memory: int, cpus: int, t0: float, marks: dict):
    """Start the enclave; timestamp nitro-cli's progress lines as they appear.
    Returns (process, stdout_lines). In --local mode, runs app.py directly."""
    if args.local:
        env = dict(os.environ, DEV_MODE="1", TRANSPORT="tcp",
                   ENCLAVE_PORT=str(PORT))
        cmd = args.local_cmd.split() if args.local_cmd else \
            [sys.executable, "enclave/app.py"]
        proc = subprocess.Popen(
            cmd, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        marks["cli_return"] = now() - t0
        return proc, []

    cmd = ["nitro-cli", "run-enclave", "--eif-path", eif,
           "--cpu-count", str(cpus), "--memory", str(memory),
           "--enclave-cid", str(args.cid)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, bufsize=1)
    lines = []
    for line in proc.stdout:
        t = now() - t0
        lines.append((round(t, 6), line.rstrip()))
        if "Start allocating memory" in line and "alloc_print" not in marks:
            marks["alloc_print"] = t
        if line.startswith("Started enclave") and "started_print" not in marks:
            marks["started_print"] = t
    rc = proc.wait()
    marks["cli_return"] = now() - t0
    if rc != 0:
        raise RuntimeError("nitro-cli failed: " +
                           " | ".join(l for _, l in lines[-5:]))
    return None, lines


def connect(args, timeout: float) -> socket.socket:
    if args.local:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(("127.0.0.1", PORT))
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    else:
        s = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((args.cid, PORT))
    return s


def poll_accept(args, t0: float, deadline: float, out: dict) -> None:
    """Runs alongside nitro-cli, so `accept` is not bounded below by when the
    CLI happens to return.

    The connect timeout must be short. A vsock connect issued before the
    enclave's CID exists does not fail fast: it blocks for the full timeout.
    With the earlier 1.0 s timeout the first attempt (made at t0) blocked until
    t0 + 1.0 s, so every enclave that listened sooner was recorded at ~1.005 s.
    Once the CID exists, a connect to a port nobody listens on fails at once,
    so a short timeout costs nothing."""
    while now() < deadline:
        try:
            s = connect(args, timeout=args.connect_timeout)
        except OSError:
            time.sleep(args.poll_ms / 1000)
            continue
        out["accept"] = now() - t0
        s.settimeout(args.io_timeout)   # the short connect timeout must not
        out["sock"] = s                 # carry over to KMS calls on this socket
        return


# --------------------------------------------------------------------------- #
# one trial
# --------------------------------------------------------------------------- #
def read_new_log(offset: int) -> list[str]:
    try:
        with open(NE_LOG, errors="replace") as f:
            f.seek(offset)
            return f.read().splitlines()
    except OSError:
        return []


def log_size() -> int:
    try:
        return os.path.getsize(NE_LOG)
    except OSError:
        return 0


def instance_credentials() -> dict:
    from parent.gateway import instance_credentials as creds
    return creds()


def run_trial(args, eif: str, memory: int, cpus: int, want_kmsg: bool):
    marks: dict = {}
    side: dict = {}
    local_proc = None
    if not args.local:
        terminate_all()
    time.sleep(args.settle)

    log_off = log_size()
    wall0 = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    t0 = now()
    acc: dict = {}
    poller = threading.Thread(target=poll_accept,
                              args=(args, t0, t0 + args.timeout, acc),
                              daemon=True)
    poller.start()
    try:
        local_proc, cli_lines = launch(args, eif, memory, cpus, t0, marks)
        side["cli_stdout"] = cli_lines
        poller.join(timeout=max(0.0, t0 + args.timeout - now()))
        if "sock" not in acc:
            raise TimeoutError(f"no vsock accept within {args.timeout}s")
        marks["accept"] = acc["accept"]
        sock = acc["sock"]

        # First boot_info: the first reply, and the guest's boot marks.
        ts = now()
        send_frame(sock, {"op": "boot_info", "full_kmsg": want_kmsg})
        bi = recv_frame(sock)
        tr = now()
        probes = [(tr - ts, ts, tr, bi["now_s"])]
        marks["kmsg_count"] = bi.get("kmsg_count")
        if want_kmsg:
            side["kmsg"] = bi.get("kmsg")
        marks["first_reply"] = tr - t0

        if args.kms:
            with open(args.wrapped_key_file) as f:
                wrapped = f.read().strip()
            creds = instance_credentials()
            send_frame(sock, {"op": "init", "wrapped_key": wrapped,
                              "creds": creds})
            r = recv_frame(sock)
            if not r.get("ok"):
                raise RuntimeError(f"init failed: {r}")
            marks["first_secret"] = now() - t0
            marks["kms_unwrap_ms"] = r.get("kms_unwrap_ms")
            send_frame(sock, {"op": "ping"})
            recv_frame(sock)
            marks["first_reply"] = now() - t0

        # Clock alignment, done after the timed path so it adds nothing to it.
        # The guest reads its clock between receiving a probe and replying, so
        # each probe bounds the offset to half its round trip, whatever the
        # processing time; keep the tightest probe.
        for _ in range(max(0, args.sync_probes - 1)):
            a = now()
            send_frame(sock, {"op": "boot_info"})
            b = recv_frame(sock)
            c = now()
            probes.append((c - a, a, c, b["now_s"]))
        rtt, a, c, g = min(probes)
        gz = (a + c) / 2 - g - t0
        marks["guest_zero"] = gz
        marks["sync_rtt_ms"] = rtt * 1000
        marks["sync_rtt_max_ms"] = max(p[0] for p in probes) * 1000
        marks["sync_probes"] = len(probes)
        for key in ("proc_start_s", "py_start_s", "imports_done_s", "listen_s"):
            if bi.get(key) is not None:
                marks[key[:-2]] = gz + bi[key]
        for text, col in MARKER_COLS.items():
            if text in bi.get("kmsg_markers", {}):
                marks[col] = gz + bi["kmsg_markers"][text]
        sock.close()
        marks["ok"] = 1
    except Exception as e:  # keep the sweep going; record the failure
        marks["ok"] = 0
        marks["error"] = f"{type(e).__name__}: {e}"[:300]
    finally:
        # nitro-cli's own log, re-based onto t0 (ms resolution, wall clock).
        rel = []
        for line in read_new_log(log_off):
            m = LOG_RE.search(line)
            if m:
                t = dt.datetime.fromisoformat(m.group(1))
                rel.append((round((t - wall0).total_seconds(), 3), line))
        side["ne_log"] = rel
        if local_proc is not None:
            terminate_all(local_proc)
    return marks, side


# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--eif", default="enclave/app.eif",
                    help="comma-separated EIF paths")
    ap.add_argument("--memory", default="3072", help="comma-separated MiB")
    ap.add_argument("--cpus", default="2", help="comma-separated vCPU counts")
    ap.add_argument("--trials", type=int, default=10)
    ap.add_argument("--cid", type=int, default=16)
    ap.add_argument("--settle", type=float, default=2.0,
                    help="seconds idle between terminate and next launch")
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--poll-ms", type=float, default=2.0)
    ap.add_argument("--io-timeout", type=float, default=30.0,
                    help="timeout of requests on the connected socket (s)")
    ap.add_argument("--connect-timeout", type=float, default=0.05,
                    help="timeout of each connect attempt while polling (s); "
                         "see poll_accept")
    ap.add_argument("--sync-probes", type=int, default=5,
                    help="boot_info round trips for clock alignment, sent after "
                         "the timed path; the shortest is used")
    ap.add_argument("--seed", type=int, default=20261126)
    ap.add_argument("--kms", action="store_true",
                    help="also time attested KMS unwrap (needs PCR0 in key policy)")
    ap.add_argument("--wrapped-key-file", default="kms/wrapped_key.b64")
    ap.add_argument("--local", action="store_true",
                    help="laptop smoke test: run app.py over TCP, no nitro-cli")
    ap.add_argument("--local-cmd", default=None,
                    help="with --local: server to launch instead of app.py "
                         "(e.g. a locally built enclave/slim binary)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    eifs = [e for e in args.eif.split(",") if e]
    configs = [(e, int(m), int(c))
               for e in eifs
               for m in args.memory.split(",")
               for c in args.cpus.split(",")]
    for e, _, _ in configs:
        if not args.local and not os.path.exists(e):
            sys.exit(f"missing EIF: {e}")

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    out = args.out or f"bench/phases_{stamp}.csv"
    side_path = out.rsplit(".", 1)[0] + ".jsonl"
    rng = random.Random(args.seed)
    seen_kmsg: set = set()

    print(f"{len(configs)} configs x {args.trials} rounds -> {out}")
    with open(out, "w", newline="") as fcsv, open(side_path, "w") as fside:
        w = csv.DictWriter(fcsv, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        for rnd in range(1, args.trials + 1):
            order = configs[:]
            rng.shuffle(order)
            for pos, (eif, mem, cpus) in enumerate(order, 1):
                key = (eif, mem, cpus)
                want_kmsg = key not in seen_kmsg
                marks, side = run_trial(args, eif, mem, cpus, want_kmsg)
                if marks.get("ok") and want_kmsg:
                    seen_kmsg.add(key)
                size = os.path.getsize(eif) if os.path.exists(eif) else 0
                row = {
                    "round": rnd, "order": pos, "trial": rnd,
                    "label": os.path.basename(eif).rsplit(".", 1)[0],
                    "eif": eif, "eif_bytes": size,
                    "eif_mib": round(size / 2**20, 1),
                    "memory_mib": mem, "cpus": cpus,
                }
                row.update({k: (round(v, 6) if isinstance(v, float) else v)
                            for k, v in marks.items()})
                w.writerow(row)
                fcsv.flush()
                fside.write(json.dumps({**row, **side}) + "\n")
                fside.flush()
                status = (f"accept {marks['accept']:.3f}s  guest_zero "
                          f"{marks['guest_zero']:.3f}s") if marks.get("ok") \
                    else f"FAILED {marks.get('error')}"
                print(f"  r{rnd:02d} {row['label']:>14} mem={mem} cpu={cpus}  {status}",
                      flush=True)
    if not args.local:
        terminate_all()
    print(f"done. rows: {out}\n      raw logs + kmsg: {side_path}")


if __name__ == "__main__":
    main()
