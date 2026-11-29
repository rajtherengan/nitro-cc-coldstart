#!/usr/bin/env python3
"""
Repeated, randomized steady-state comparison of the Python and slim enclaves,
including total time from launch to the N-th completed request.

    export DATA_KEY_B64=$(cat kms/plaintext_key.b64)
    python3 bench/steady_paired.py \
        --images enclave/app.eif,enclave/app_slim.eif --memory 1024,3072 \
        --rounds 10

For each round, every (image, memory) configuration runs once, in a seeded
random order. Each run:
  1. launches the enclave (t0 = just before nitro-cli run-enclave) and opens
     --concurrency vsock connections; the first unwraps the data key via KMS
     (both servers keep the key for all connections);
  2. BATCH: sends --batch requests of --batch-records records across the
     connections and records every completion time relative to t0, so
     T_total(N) = time from launch to the N-th completed request is measured,
     not inferred;
  3. LATENCY: for each size in --sizes, --warmup then --requests requests over
     the same connections: client p50/p99, throughput, server service time and
     the per-stage times the servers report (stages_us);
  4. terminates the enclave.
Every reply is checked: a request that does not return ok=true marks the run
failed.

Talks to the enclave directly over vsock (no HTTP gateway), so the numbers
are enclave + transport only.

Outputs bench/steady_<stamp>.csv (one row per run x size), _batch.csv (T(N) at
checkpoints per run), and _summary.md: per-configuration means with 95%
confidence intervals over runs, paired slim-minus-Python differences at equal
memory, and the break-even request count from the measured T(N) curves.
"""

from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import json
import math
import os
import random
import socket
import statistics as st
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.protocol import recv_frame, send_frame  # noqa: E402
from common.workload import seal, synthetic_records  # noqa: E402
from parent.gateway import instance_credentials  # noqa: E402

STAGES = ["frame_decode_us", "b64_us", "decrypt_us", "records_decode_us", "aggregate_us"]
CHECKPOINTS = [1, 10, 100, 500, 1000, 2000, 5000, 10000, 20000]
T95 = {1: 12.71, 2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57, 6: 2.45, 7: 2.36, 8: 2.31,
       9: 2.26, 10: 2.23, 11: 2.20, 12: 2.18, 13: 2.16, 14: 2.14, 15: 2.13,
       19: 2.09, 24: 2.06, 29: 2.05}


def t95(df: int) -> float:
    if df <= 0:
        return float("nan")
    keys = sorted(k for k in T95 if k <= df)
    return T95[keys[-1]] if df < 30 else 1.96


def ci(vals):
    v = [x for x in vals if x is not None and not math.isnan(x)]
    if not v:
        return (float("nan"),) * 3
    m = st.fmean(v)
    if len(v) < 2:
        return m, float("nan"), float("nan")
    h = t95(len(v) - 1) * st.stdev(v) / math.sqrt(len(v))
    return m, m - h, m + h


def pct(v, q):
    v = sorted(v)
    k = (len(v) - 1) * q / 100
    f = int(k)
    c = min(f + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


def connect(cid, port=5005, timeout=120.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        s = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
        try:
            s.settimeout(30)
            s.connect((cid, port))
            return s
        except OSError:
            s.close()
            time.sleep(0.01)
    raise TimeoutError("no vsock connection")


def drive(conns, frame: dict, n: int, t0: float, completions: list | None,
          lat: list, svc: list, stages: list, errors: list):
    """Send n requests spread over the connections, one thread per connection."""
    per = [n // len(conns) + (1 if i < n % len(conns) else 0) for i in range(len(conns))]
    lock = threading.Lock()

    def worker(sock, k):
        my_lat, my_c, my_s, my_st = [], [], [], []
        for _ in range(k):
            a = time.monotonic()
            send_frame(sock, frame)
            r = recv_frame(sock)
            b = time.monotonic()
            if not r.get("ok"):
                with lock:
                    errors.append(str(r)[:200])
                continue
            my_lat.append((b - a) * 1000)
            my_c.append(b - t0)
            my_s.append(r.get("service_us", 0) / 1000)
            if "stages_us" in r:
                my_st.append(r["stages_us"])
        with lock:
            lat.extend(my_lat)
            svc.extend(my_s)
            stages.extend(my_st)
            if completions is not None:
                completions.extend(my_c)

    ths = [threading.Thread(target=worker, args=(c, k)) for c, k in zip(conns, per) if k]
    w0 = time.monotonic()
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    return time.monotonic() - w0


def one_run(args, eif, mem, key, wrapped, frames, batch_frame):
    subprocess.run(["nitro-cli", "terminate-enclave", "--all"], capture_output=True)
    time.sleep(args.settle)
    t0 = time.monotonic()
    r = subprocess.run(["nitro-cli", "run-enclave", "--eif-path", eif, "--cpu-count",
                        str(args.cpus), "--memory", str(mem), "--enclave-cid",
                        str(args.cid)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("launch failed: " + (r.stdout + r.stderr)[-300:])
    conns = [connect(args.cid)]
    send_frame(conns[0], {"op": "init", "wrapped_key": wrapped,
                          "creds": instance_credentials()})
    ir = recv_frame(conns[0])
    if not ir.get("ok"):
        raise RuntimeError(f"init failed: {str(ir)[:300]}")
    t_key = time.monotonic() - t0
    conns += [connect(args.cid) for _ in range(args.concurrency - 1)]

    out = {"t_key": t_key, "sizes": {}}
    errors: list = []
    comp: list = []
    lat, svc, stg = [], [], []
    drive(conns, batch_frame, args.batch, t0, comp, lat, svc, stg, errors)
    comp.sort()
    out["batch"] = {n: comp[n - 1] for n in CHECKPOINTS if n <= len(comp)}
    half = comp[len(comp) // 2:]
    out["batch_rps"] = (len(half) - 1) / (half[-1] - half[0]) if len(half) > 1 else float("nan")

    for size, frame in frames.items():
        drive(conns, frame, args.warmup, t0, None, [], [], [], errors)
        lat, svc, stg = [], [], []
        wall = drive(conns, frame, args.requests, t0, None, lat, svc, stg, errors)
        row = {"p50": pct(lat, 50), "p99": pct(lat, 99), "mean": st.fmean(lat),
               "rps": len(lat) / wall, "svc_p50": pct(svc, 50)}
        for k in STAGES:
            vals = [s[k] for s in stg if k in s]
            row[k] = pct(vals, 50) if vals else float("nan")
        out["sizes"][size] = row
    for c in conns:
        c.close()
    subprocess.run(["nitro-cli", "terminate-enclave", "--all"], capture_output=True)
    if errors:
        raise RuntimeError(f"{len(errors)} failed requests, e.g. {errors[0]}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--images", default="enclave/app.eif,enclave/app_slim.eif")
    ap.add_argument("--memory", default="1024,3072")
    ap.add_argument("--rounds", type=int, default=10)
    ap.add_argument("--sizes", default="1,10,100,1000")
    ap.add_argument("--requests", type=int, default=1000)
    ap.add_argument("--warmup", type=int, default=100)
    ap.add_argument("--batch", type=int, default=10000)
    ap.add_argument("--batch-records", type=int, default=1000)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--cpus", type=int, default=2)
    ap.add_argument("--cid", type=int, default=16)
    ap.add_argument("--settle", type=float, default=2.0)
    ap.add_argument("--seed", type=int, default=20261130)
    ap.add_argument("--wrapped-key-file", default="kms/wrapped_key.b64")
    args = ap.parse_args()

    if not os.environ.get("DATA_KEY_B64"):
        sys.exit("export DATA_KEY_B64=$(cat kms/plaintext_key.b64) first: requests "
                 "must be sealed with the key the enclave unwraps")
    key = base64.b64decode(os.environ["DATA_KEY_B64"])
    wrapped = open(args.wrapped_key_file).read().strip()
    sizes = [int(x) for x in args.sizes.split(",")]
    frames = {s: {"op": "aggregate", "envelope": seal(key, synthetic_records(s))} for s in sizes}
    batch_frame = {"op": "aggregate",
                   "envelope": seal(key, synthetic_records(args.batch_records))}
    configs = [(e, int(m)) for e in args.images.split(",") for m in args.memory.split(",")]
    rng = random.Random(args.seed)

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    base = f"bench/steady_{stamp}"
    fields = ["round", "order", "image", "memory_mib", "records", "t_key_s", "p50_ms",
              "p99_ms", "mean_ms", "rps", "svc_p50_ms"] + STAGES
    bfields = ["round", "image", "memory_mib", "t_key_s", "batch_rps"] + \
        [f"T_{n}_s" for n in CHECKPOINTS]
    results = []
    print(f"{len(configs)} configs x {args.rounds} rounds -> {base}.csv", flush=True)
    with open(base + ".csv", "w", newline="") as f1, open(base + "_batch.csv", "w", newline="") as f2:
        w1 = csv.DictWriter(f1, fieldnames=fields)
        w2 = csv.DictWriter(f2, fieldnames=bfields)
        w1.writeheader()
        w2.writeheader()
        for rnd in range(1, args.rounds + 1):
            order = configs[:]
            rng.shuffle(order)
            for pos, (eif, mem) in enumerate(order, 1):
                label = os.path.basename(eif).rsplit(".", 1)[0]
                try:
                    o = one_run(args, eif, mem, key, wrapped, frames, batch_frame)
                except Exception as e:  # noqa: BLE001
                    print(f"  r{rnd:02d} {label} m{mem}  FAILED {e}", flush=True)
                    continue
                results.append((rnd, label, mem, o))
                for s, r in o["sizes"].items():
                    w1.writerow({"round": rnd, "order": pos, "image": label, "memory_mib": mem,
                                 "records": s, "t_key_s": round(o["t_key"], 4),
                                 "p50_ms": round(r["p50"], 4), "p99_ms": round(r["p99"], 4),
                                 "mean_ms": round(r["mean"], 4), "rps": round(r["rps"], 1),
                                 "svc_p50_ms": round(r["svc_p50"], 4),
                                 **{k: round(r[k], 1) for k in STAGES}})
                w2.writerow({"round": rnd, "image": label, "memory_mib": mem,
                             "t_key_s": round(o["t_key"], 4), "batch_rps": round(o["batch_rps"], 1),
                             **{f"T_{n}_s": round(v, 4) for n, v in o["batch"].items()}})
                f1.flush()
                f2.flush()
                big = o["sizes"].get(max(sizes), {})
                print(f"  r{rnd:02d} {label:>9} m{mem}  key {o['t_key']:.2f}s  "
                      f"T({args.batch}) {o['batch'].get(args.batch, float('nan')):.2f}s  "
                      f"{max(sizes)}rec p50 {big.get('p50', float('nan')):.2f}ms", flush=True)
    subprocess.run(["nitro-cli", "terminate-enclave", "--all"], capture_output=True)
    summarize(results, sizes, args, base)


def summarize(results, sizes, args, base):
    by = {}
    for rnd, label, mem, o in results:
        by.setdefault((label, mem), {})[rnd] = o
    L = [f"# Steady state, {len(results)} runs", "",
         f"{args.concurrency} connections; latency: {args.requests} requests per size after "
         f"{args.warmup} warm-up; batch: {args.batch} requests of {args.batch_records} records "
         "timed from launch. Means over runs with 95% t-intervals.", ""]
    L += ["## Per-request latency", "",
          "| config | records | p50 ms | p99 ms | req/s | service p50 ms |", "|---|---|---|---|---|---|"]
    for (label, mem), runs in sorted(by.items()):
        for s in sizes:
            vals = [o["sizes"][s] for o in runs.values() if s in o["sizes"]]
            cells = []
            for k in ("p50", "p99", "rps", "svc_p50"):
                m, lo, hi = ci([v[k] for v in vals])
                cells.append(f"{m:.3f} [{lo:.3f}, {hi:.3f}]" if k != "rps"
                             else f"{m:.0f} [{lo:.0f}, {hi:.0f}]")
            L.append(f"| {label} m{mem} | {s} | " + " | ".join(cells) + " |")
    L += ["", f"## Stage times at {max(sizes)} records (median per run, mean over runs, us)", "",
          "| config | " + " | ".join(k.replace('_us', '') for k in STAGES) + " |",
          "|---|" + "---|" * len(STAGES)]
    for (label, mem), runs in sorted(by.items()):
        cells = []
        for k in STAGES:
            m, lo, hi = ci([o["sizes"][max(sizes)][k] for o in runs.values()])
            cells.append(f"{m:.0f} [{lo:.0f}, {hi:.0f}]")
        L.append(f"| {label} m{mem} | " + " | ".join(cells) + " |")

    labels = sorted({k[0] for k in by})
    mems = sorted({k[1] for k in by})
    if len(labels) == 2:
        py, sl = (labels if "slim" in labels[1] else labels[::-1])
        L += ["", f"## Paired differences ({sl} minus {py}, same memory, same round)", "",
              "| memory | records | p50 ms | p99 ms | req/s |", "|---|---|---|---|---|"]
        for mem in mems:
            a, b = by.get((py, mem), {}), by.get((sl, mem), {})
            rounds = sorted(set(a) & set(b))
            for s in sizes:
                cells = []
                for k in ("p50", "p99", "rps"):
                    m, lo, hi = ci([b[r]["sizes"][s][k] - a[r]["sizes"][s][k] for r in rounds])
                    cells.append(f"{m:+.3f} [{lo:+.3f}, {hi:+.3f}]" if k != "rps"
                                 else f"{m:+.0f} [{lo:+.0f}, {hi:+.0f}]")
                L.append(f"| {mem} | {s} | " + " | ".join(cells) + " |")

        L += ["", f"## Time from launch to the N-th completed {args.batch_records}-record request (s)", "",
              "| config | key | " + " | ".join(f"N={n}" for n in CHECKPOINTS if n <= args.batch) +
              " | batch req/s |", "|---|---|" + "---|" * (len([n for n in CHECKPOINTS if n <= args.batch]) + 1)]
        for (label, mem), runs in sorted(by.items()):
            cells = [f"{ci([o['t_key'] for o in runs.values()])[0]:.2f}"]
            for n in CHECKPOINTS:
                if n <= args.batch:
                    cells.append(f"{ci([o['batch'][n] for o in runs.values() if n in o['batch']])[0]:.2f}")
            cells.append(f"{ci([o['batch_rps'] for o in runs.values()])[0]:.0f}")
            L.append(f"| {label} m{mem} | " + " | ".join(cells) + " |")

        L += ["", "## Break-even", "",
              "Comparing the slim image at the smallest memory with the Python image at the",
              "largest (the start-up comparison in the paper) and at equal memory. N* from",
              "the measured curves where they cross within the batch; otherwise from",
              "N* = (T_py(0) - T_slim(0)) / (1/X_slim - 1/X_py), T(0) = time to key,",
              "X = batch throughput over the second half of the batch.", ""]
        pairs = [((sl, min(mems)), (py, max(mems)))] + [((sl, m), (py, m)) for m in mems]
        for (sk, pk) in pairs:
            if sk not in by or pk not in by:
                continue
            S, P = by[sk], by[pk]
            ts = st.fmean(o["t_key"] for o in S.values())
            tp = st.fmean(o["t_key"] for o in P.values())
            xs = st.fmean(o["batch_rps"] for o in S.values())
            xp = st.fmean(o["batch_rps"] for o in P.values())
            cross = None
            for n in CHECKPOINTS:
                cs = [o["batch"][n] for o in S.values() if n in o["batch"]]
                cp = [o["batch"][n] for o in P.values() if n in o["batch"]]
                if cs and cp and st.fmean(cs) >= st.fmean(cp):
                    cross = n
                    break
            if xs < xp:
                nstar = (tp - ts) / (1 / xs - 1 / xp)
                formula = f"{nstar:,.0f} requests"
            else:
                formula = "never (slim throughput is not lower)"
            L.append(f"- {sk[0]} m{sk[1]} vs {pk[0]} m{pk[1]}: key {ts:.2f} vs {tp:.2f} s; "
                     f"throughput {xs:.0f} vs {xp:.0f} req/s; throughput model N* = {formula}; "
                     f"measured curves cross {'at N <= ' + str(cross) if cross else 'not within the batch'}.")
    open(base + "_summary.md", "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    print(f"\nwrote {base}.csv, {base}_batch.csv, {base}_summary.md")


if __name__ == "__main__":
    main()
