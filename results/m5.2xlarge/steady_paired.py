#!/usr/bin/env python3
"""
Repeated, randomized steady-state comparison of the Python and slim enclaves.

    export DATA_KEY_B64=$(cat kms/plaintext_key.b64)

    # enclave + vsock (the measurement boundary used for stage analysis)
    python3 bench/steady_paired.py --images enclave/app.eif,enclave/app_slim.eif \
        --memory 1024,3072 --rounds 10

    # break-even beyond the predicted crossover (batch only, two configs)
    python3 bench/steady_paired.py --configs enclave/app.eif:3072,enclave/app_slim.eif:1024 \
        --rounds 10 --batch 50000 --sizes ""

    # is the slim server's tail GC? (GOGC set at run time, no rebuild)
    python3 bench/steady_paired.py --configs enclave/app_slim.eif:1024 \
        --gogc 100,400,off --rounds 10 --batch 0 --sizes 1000

    # end-to-end through the parent's HTTP gateway (application boundary)
    python3 bench/steady_paired.py --transport gateway --memory 1024 --rounds 10 --batch 0

Each run launches the enclave (t0 = just before nitro-cli run-enclave) and:
  * vsock transport: opens --concurrency vsock connections; the first unwraps
    the data key via KMS (both servers keep it for all connections).
    gateway transport: starts parent/gateway.py (its pool unwraps the key) and
    sends HTTP requests to it, one connection per request as bench/latency.py.
  * BATCH (--batch N > 0): N requests of --batch-records records; every
    completion time is recorded relative to t0, so T(N) is measured.
  * LATENCY: per size in --sizes, --warmup then --requests requests: client
    p50/p99, throughput, server service time, per-stage times; for the slim
    server also Go runtime metrics over the measured window (GC pauses,
    allocations per request, GC CPU share, scheduling latency).
  * terminates the enclave (and the gateway).
Rounds run every configuration once in a seeded random order. A request that
does not return ok=true marks the run failed.

Writes bench/steady_<stamp>.csv (run x size), _batch.csv (T(N) per run),
_runtime.csv (Go metrics per run x size) and _summary.md with 95% t-intervals
over runs, paired differences between images at equal round, and the
break-even: per round from that round's own time-to-key and throughput, and
from the measured T(N) curves.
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
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.protocol import recv_frame, send_frame  # noqa: E402
from common.workload import seal, synthetic_records  # noqa: E402
from parent.gateway import instance_credentials  # noqa: E402

STAGES = ["frame_decode_us", "b64_us", "decrypt_us", "records_decode_us", "aggregate_us"]
CHECKPOINTS = [1, 10, 100, 500, 1000, 2000, 5000, 10000, 12000, 15000, 20000, 30000,
               50000, 100000]
RT_COLS = ["gc_cycles", "gc_pause_count", "gc_pause_p99_ms", "gc_pause_max_ms",
           "sched_lat_p99_ms", "sched_lat_max_ms", "alloc_bytes_per_req",
           "alloc_objects_per_req", "gc_cpu_fraction", "busy_fraction"]
T95 = {1: 12.71, 2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57, 6: 2.45, 7: 2.36, 8: 2.31,
       9: 2.26, 10: 2.23, 11: 2.20, 12: 2.18, 13: 2.16, 14: 2.14, 15: 2.13,
       19: 2.09, 24: 2.06, 29: 2.05}


# ----------------------------------------------------------------- stats ---
def t95(df: int) -> float:
    if df <= 0:
        return float("nan")
    if df >= 30:
        return 1.96
    return T95[max(k for k in T95 if k <= df)]


def ci(vals):
    v = [x for x in vals if x is not None and not (isinstance(x, float) and math.isnan(x))]
    if not v:
        return (float("nan"),) * 3
    m = st.fmean(v)
    if len(v) < 2:
        return m, float("nan"), float("nan")
    h = t95(len(v) - 1) * st.stdev(v) / math.sqrt(len(v))
    return m, m - h, m + h


def fmt(c, d=3, sign=False):
    m, lo, hi = c
    if math.isnan(m):
        return "--"
    f = f"{{:{'+' if sign else ''}.{d}f}}"
    if math.isnan(lo):
        return f.format(m)
    return f"{f.format(m)} [{f.format(lo)}, {f.format(hi)}]"


def pct(v, q):
    v = sorted(v)
    if not v:
        return float("nan")
    k = (len(v) - 1) * q / 100
    f = int(k)
    c = min(f + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


# ------------------------------------------------------------- transport ---
def connect(cid, port=5005, timeout=120.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        s = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
        try:
            s.settimeout(60)
            s.connect((cid, port))
            return s
        except OSError:
            s.close()
            time.sleep(0.01)
    raise TimeoutError("no vsock connection")


def call_vsock(sock, frame):
    send_frame(sock, frame)
    return recv_frame(sock)


def call_http(url, body: bytes):
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def drive(senders, n: int, t0: float, completions: list | None,
          lat: list, svc: list, stages: list, errors: list):
    """n requests over len(senders) worker threads; each sender() -> reply."""
    per = [n // len(senders) + (1 if i < n % len(senders) else 0) for i in range(len(senders))]
    lock = threading.Lock()

    def worker(send, k):
        my = ([], [], [], [])
        for _ in range(k):
            a = time.monotonic()
            try:
                r = send()
            except Exception as e:  # noqa: BLE001
                r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
            b = time.monotonic()
            if not r.get("ok"):
                with lock:
                    errors.append(str(r)[:200])
                continue
            my[0].append((b - a) * 1000)
            my[1].append(b - t0)
            my[2].append(r.get("service_us", 0) / 1000)
            if "stages_us" in r:
                my[3].append(r["stages_us"])
        with lock:
            lat.extend(my[0])
            svc.extend(my[2])
            stages.extend(my[3])
            if completions is not None:
                completions.extend(my[1])

    ths = [threading.Thread(target=worker, args=(s, k)) for s, k in zip(senders, per) if k]
    w0 = time.monotonic()
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    return time.monotonic() - w0


# ---------------------------------------------------------------- one run ---
def rt_flat(r: dict) -> dict:
    gp, sl = r.get("gc_pauses") or {}, r.get("sched_latency") or {}
    return {"gc_cycles": r.get("gc_cycles"), "gc_pause_count": gp.get("count"),
            "gc_pause_p99_ms": gp.get("p99_ms"), "gc_pause_max_ms": gp.get("max_ms"),
            "sched_lat_p99_ms": sl.get("p99_ms"), "sched_lat_max_ms": sl.get("max_ms"),
            "alloc_bytes_per_req": r.get("alloc_bytes_per_req"),
            "alloc_objects_per_req": r.get("alloc_objects_per_req"),
            "gc_cpu_fraction": r.get("gc_cpu_fraction"), "busy_fraction": r.get("busy_fraction")}


def one_run(args, cfg, frames, batch_frame, wrapped):
    eif, mem, gogc = cfg
    slim = "slim" in os.path.basename(eif)
    subprocess.run(["nitro-cli", "terminate-enclave", "--all"], capture_output=True)
    time.sleep(args.settle)
    gw = None
    t0 = time.monotonic()
    r = subprocess.run(["nitro-cli", "run-enclave", "--eif-path", eif, "--cpu-count",
                        str(args.cpus), "--memory", str(mem), "--enclave-cid",
                        str(args.cid)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("launch failed: " + (r.stdout + r.stderr)[-300:])
    ctl = None
    conns = []
    try:
        if args.transport == "vsock":
            ctl = connect(args.cid)
            ir = call_vsock(ctl, {"op": "init", "wrapped_key": wrapped,
                                  "creds": instance_credentials()})
            if not ir.get("ok"):
                raise RuntimeError(f"init failed: {str(ir)[:300]}")
            t_key = time.monotonic() - t0
            conns = [ctl] + [connect(args.cid) for _ in range(args.concurrency - 1)]

            def senders_for(frame):
                return [(lambda c=c: call_vsock(c, frame)) for c in conns]
        else:
            # The gateway exits if the enclave is not listening yet: wait for it.
            connect(args.cid).close()
            env = dict(os.environ, TRANSPORT="vsock", ENCLAVE_CID=str(args.cid),
                       WRAPPED_DATA_KEY=wrapped, GATEWAY_PORT=str(args.gateway_port))
            url = f"http://127.0.0.1:{args.gateway_port}/"
            for attempt in (1, 2):
                gw = subprocess.Popen([sys.executable, "parent/gateway.py"], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                deadline = time.monotonic() + 180
                ready = False
                while time.monotonic() < deadline and gw.poll() is None:
                    try:
                        with urllib.request.urlopen(url, timeout=2) as resp:
                            if json.loads(resp.read()).get("ok"):
                                ready = True
                                break
                    except Exception:  # noqa: BLE001
                        pass
                    time.sleep(0.05)
                if ready:
                    break
                gw.terminate()
                gw.wait(timeout=10)
                time.sleep(1)
            if not ready:
                raise RuntimeError("gateway did not become ready (2 attempts)")
            t_key = time.monotonic() - t0  # includes the gateway's pool initialisation
            if slim:  # control channel for set_gc / runtime metrics
                ctl = connect(args.cid)

            def senders_for(frame):
                body = json.dumps(frame).encode()
                return [(lambda: call_http(url, body)) for _ in range(args.concurrency)]

        if slim and ctl is not None and gogc is not None:
            req = {"op": "set_gc", "gogc": -1 if gogc == "off" else int(gogc)}
            if gogc == "off":
                req["mem_limit_mib"] = int(mem * args.off_limit_frac)
            if not call_vsock(ctl, req).get("ok"):
                raise RuntimeError("set_gc failed")

        out = {"t_key": t_key, "sizes": {}, "batch": {}, "batch_rps": float("nan")}
        errors: list = []
        if args.batch > 0:
            comp: list = []
            drive(senders_for(batch_frame), args.batch, t0, comp, [], [], [], errors)
            comp.sort()
            out["batch"] = {n: comp[n - 1] for n in CHECKPOINTS if n <= len(comp)}
            half = comp[len(comp) // 2:]
            if len(half) > 1:
                out["batch_rps"] = (len(half) - 1) / (half[-1] - half[0])

        for size, frame in frames.items():
            snd = senders_for(frame)
            drive(snd, args.warmup, t0, None, [], [], [], errors)
            if slim and ctl is not None:
                call_vsock(ctl, {"op": "rt_reset"})
            lat, svc, stg = [], [], []
            wall = drive(snd, args.requests, t0, None, lat, svc, stg, errors)
            row = {"p50": pct(lat, 50), "p99": pct(lat, 99), "mean": st.fmean(lat) if lat else float("nan"),
                   "rps": len(lat) / wall if wall else float("nan"), "svc_p50": pct(svc, 50)}
            for k in STAGES:
                vals = [s[k] for s in stg if k in s]
                row[k] = pct(vals, 50) if vals else float("nan")
            if slim and ctl is not None:
                rt = call_vsock(ctl, {"op": "rt_stats"})
                row["rt"] = rt_flat(rt) if rt.get("ok") else {}
            out["sizes"][size] = row
        if errors:
            raise RuntimeError(f"{len(errors)} failed requests, e.g. {errors[0]}")
        return out
    finally:
        for c in conns or ([ctl] if ctl else []):
            try:
                c.close()
            except OSError:
                pass
        if gw is not None:
            gw.terminate()
            gw.wait(timeout=10)
        subprocess.run(["nitro-cli", "terminate-enclave", "--all"], capture_output=True)


# ------------------------------------------------------------------- main ---
def cfg_label(cfg):
    eif, mem, gogc = cfg
    base = os.path.basename(eif).rsplit(".", 1)[0]
    return base + (f"[gogc={gogc}]" if gogc is not None else "")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--images", default="enclave/app.eif,enclave/app_slim.eif")
    ap.add_argument("--memory", default="1024,3072")
    ap.add_argument("--configs", default="",
                    help="explicit eif:memory list, overrides --images/--memory")
    ap.add_argument("--gogc", default="",
                    help="slim only: comma list of GOGC values or 'off' (e.g. 100,400,off)")
    ap.add_argument("--off-limit-frac", type=float, default=0.6,
                    help="with gogc=off: soft memory limit as a fraction of enclave memory")
    ap.add_argument("--transport", choices=["vsock", "gateway"], default="vsock")
    ap.add_argument("--gateway-port", type=int, default=8080)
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
    sizes = [int(x) for x in args.sizes.split(",") if x]
    frames = {s: {"op": "aggregate", "envelope": seal(key, synthetic_records(s))} for s in sizes}
    batch_frame = {"op": "aggregate", "envelope": seal(key, synthetic_records(args.batch_records))}

    if args.configs:
        pairs = [(c.rsplit(":", 1)[0], int(c.rsplit(":", 1)[1])) for c in args.configs.split(",")]
    else:
        pairs = [(e, int(m)) for e in args.images.split(",") for m in args.memory.split(",")]
    gogcs = [g for g in args.gogc.split(",") if g]
    configs = []
    for e, m in pairs:
        if "slim" in os.path.basename(e) and gogcs:
            configs += [(e, m, g) for g in gogcs]
        else:
            configs.append((e, m, None))
    rng = random.Random(args.seed)

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    base = f"bench/steady_{stamp}"
    meta = {"transport": args.transport, "concurrency": args.concurrency,
            "requests": args.requests, "warmup": args.warmup, "batch": args.batch,
            "batch_records": args.batch_records, "rounds": args.rounds,
            "configs": [cfg_label(c) + f" m{c[1]}" for c in configs]}
    json.dump(meta, open(base + "_meta.json", "w"), indent=1)
    fields = ["round", "order", "config", "memory_mib", "records", "t_key_s", "p50_ms",
              "p99_ms", "mean_ms", "rps", "svc_p50_ms"] + STAGES
    bfields = ["round", "config", "memory_mib", "t_key_s", "batch_rps"] + \
        [f"T_{n}_s" for n in CHECKPOINTS]
    rfields = ["round", "config", "memory_mib", "records"] + RT_COLS
    results = []
    print(f"{len(configs)} configs x {args.rounds} rounds, transport={args.transport} -> {base}*",
          flush=True)
    with open(base + ".csv", "w", newline="") as f1, \
            open(base + "_batch.csv", "w", newline="") as f2, \
            open(base + "_runtime.csv", "w", newline="") as f3:
        w1 = csv.DictWriter(f1, fieldnames=fields)
        w2 = csv.DictWriter(f2, fieldnames=bfields)
        w3 = csv.DictWriter(f3, fieldnames=rfields)
        for w in (w1, w2, w3):
            w.writeheader()
        for rnd in range(1, args.rounds + 1):
            order = configs[:]
            rng.shuffle(order)
            for pos, cfg in enumerate(order, 1):
                lab = cfg_label(cfg)
                try:
                    o = one_run(args, cfg, frames, batch_frame, wrapped)
                except Exception as e:  # noqa: BLE001
                    print(f"  r{rnd:02d} {lab} m{cfg[1]}  FAILED {e}", flush=True)
                    continue
                results.append((rnd, lab, cfg[1], o))
                for s, r in o["sizes"].items():
                    w1.writerow({"round": rnd, "order": pos, "config": lab, "memory_mib": cfg[1],
                                 "records": s, "t_key_s": round(o["t_key"], 4),
                                 "p50_ms": round(r["p50"], 4), "p99_ms": round(r["p99"], 4),
                                 "mean_ms": round(r["mean"], 4), "rps": round(r["rps"], 1),
                                 "svc_p50_ms": round(r["svc_p50"], 4),
                                 **{k: round(r[k], 1) for k in STAGES if not math.isnan(r[k])}})
                    if r.get("rt"):
                        w3.writerow({"round": rnd, "config": lab, "memory_mib": cfg[1],
                                     "records": s, **r["rt"]})
                if o["batch"]:
                    w2.writerow({"round": rnd, "config": lab, "memory_mib": cfg[1],
                                 "t_key_s": round(o["t_key"], 4), "batch_rps": round(o["batch_rps"], 1),
                                 **{f"T_{n}_s": round(v, 4) for n, v in o["batch"].items()}})
                for f in (f1, f2, f3):
                    f.flush()
                msg = f"  r{rnd:02d} {lab:>22} m{cfg[1]}  ready {o['t_key']:.2f}s"
                if o["batch"]:
                    msg += f"  T({args.batch}) {o['batch'].get(args.batch, float('nan')):.2f}s"
                if sizes:
                    big = o["sizes"][max(sizes)]
                    msg += f"  {max(sizes)}rec p50 {big['p50']:.2f} p99 {big['p99']:.1f}ms"
                print(msg, flush=True)
    subprocess.run(["nitro-cli", "terminate-enclave", "--all"], capture_output=True)
    summarize(results, sizes, args, base)


# --------------------------------------------------------------- summary ---
def summarize(results, sizes, args, base):
    by = {}
    for rnd, lab, mem, o in results:
        by.setdefault((lab, mem), {})[rnd] = o
    keys = sorted(by)
    L = [f"# Steady state, {len(results)} runs ({args.transport})", "",
         f"Boundary: {'enclave + vsock transport' if args.transport == 'vsock' else 'end to end through the parent HTTP gateway'}; "
         f"{args.concurrency} clients. Latency: {args.requests} requests per size after {args.warmup} "
         f"warm-up. Batch: {args.batch} requests of {args.batch_records} records timed from launch. "
         "Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped"
         + (" (vsock)" if args.transport == "vsock" else " and the gateway pool initialised") + ".", ""]

    if sizes:
        L += ["## Per-request latency", "",
              "| config | records | p50 ms | p99 ms | req/s | service p50 ms |",
              "|---|---|---|---|---|---|"]
        for k in keys:
            for s in sizes:
                v = [o["sizes"][s] for o in by[k].values() if s in o["sizes"]]
                L.append(f"| {k[0]} m{k[1]} | {s} | {fmt(ci([x['p50'] for x in v]))} | "
                         f"{fmt(ci([x['p99'] for x in v]), 2)} | {fmt(ci([x['rps'] for x in v]), 0)} | "
                         f"{fmt(ci([x['svc_p50'] for x in v]))} |")
        s = max(sizes)
        L += ["", f"## Stage times at {s} records (us)", "",
              "| config | " + " | ".join(x.replace("_us", "") for x in STAGES) + " |",
              "|---|" + "---|" * len(STAGES)]
        for k in keys:
            L.append(f"| {k[0]} m{k[1]} | " + " | ".join(
                fmt(ci([o["sizes"][s][x] for o in by[k].values()]), 0) for x in STAGES) + " |")
        rtk = [k for k in keys if any(o["sizes"][s].get("rt") for o in by[k].values())]
        if rtk:
            L += ["", f"## Go runtime over the measured window at {s} records", "",
                  "| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | "
                  "sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
            for k in rtk:
                rts = [o["sizes"][s]["rt"] for o in by[k].values() if o["sizes"][s].get("rt")]

                def col(n, d=2, scale=1.0):
                    return fmt(ci([(x.get(n) or 0) * scale if x.get(n) is not None else None
                                   for x in rts]), d)
                L.append(f"| {k[0]} m{k[1]} | {col('gc_cycles', 0)} | {col('gc_pause_p99_ms')} | "
                         f"{col('gc_pause_max_ms')} | {col('sched_lat_p99_ms')} | "
                         f"{col('sched_lat_max_ms')} | {col('alloc_bytes_per_req', 0, 1/1024)} | "
                         f"{col('alloc_objects_per_req', 0)} | {col('gc_cpu_fraction', 3)} | "
                         f"{col('busy_fraction', 3)} |")
            L.append("")
            L.append("CPU shares come from the Go runtime's estimates, which update at GC "
                     "cycles; with GC off they are not meaningful.")

    py = [k for k in keys if "slim" not in k[0]]
    sl = [k for k in keys if "slim" in k[0]]
    if sizes and py and sl and any(p[1] == s_[1] for p in py for s_ in sl):
        L += ["", "## Paired differences (slim minus Python, same round, same memory)", "",
              "| slim config | memory | records | p50 ms | p99 ms | req/s |",
              "|---|---|---|---|---|---|"]
        for sk in sl:
            pk = next((p for p in py if p[1] == sk[1]), None)
            if not pk:
                continue
            rounds = sorted(set(by[sk]) & set(by[pk]))
            for s in sizes:
                cells = [fmt(ci([by[sk][r]["sizes"][s][m] - by[pk][r]["sizes"][s][m]
                                 for r in rounds]), d, True)
                         for m, d in (("p50", 3), ("p99", 2), ("rps", 0))]
                L.append(f"| {sk[0]} | {sk[1]} | {s} | " + " | ".join(cells) + " |")

    bk = [k for k in keys if any(o["batch"] for o in by[k].values())]
    if bk:
        cps = [n for n in CHECKPOINTS if n <= args.batch]
        L += ["", f"## Time from launch to the N-th completed {args.batch_records}-record request (s)", "",
              "| config | ready | " + " | ".join(f"N={n:,}" for n in cps) + " | batch req/s |",
              "|---|---|" + "---|" * (len(cps) + 1)]
        for k in bk:
            runs = [o for o in by[k].values() if o["batch"]]
            L.append(f"| {k[0]} m{k[1]} | {fmt(ci([o['t_key'] for o in runs]), 2)} | " +
                     " | ".join(fmt(ci([o['batch'][n] for o in runs if n in o['batch']]), 2)
                                for n in cps) +
                     f" | {fmt(ci([o['batch_rps'] for o in runs]), 0)} |")

        pairs = []
        bpy = [k for k in bk if "slim" not in k[0]]
        bsl = [k for k in bk if "slim" in k[0]]
        if bpy and bsl:
            pairs.append((min(bsl, key=lambda k: k[1]), max(bpy, key=lambda k: k[1])))
            for s_ in bsl:
                p_ = next((p for p in bpy if p[1] == s_[1]), None)
                if p_ and (s_, p_) not in pairs:
                    pairs.append((s_, p_))
        for sk, pk in pairs:
            rounds = sorted(r for r in set(by[sk]) & set(by[pk]) if by[sk][r]["batch"] and by[pk][r]["batch"])
            L += ["", f"### {sk[0]} m{sk[1]} vs {pk[0]} m{pk[1]} ({len(rounds)} paired rounds)", "",
                  "| N | T slim - T Python, s (95% CI) | rounds where slim finished first |",
                  "|---|---|---|"]
            for n in cps:
                d = [by[sk][r]["batch"][n] - by[pk][r]["batch"][n] for r in rounds
                     if n in by[sk][r]["batch"] and n in by[pk][r]["batch"]]
                if d:
                    L.append(f"| {n:,} | {fmt(ci(d), 2, True)} | {sum(x < 0 for x in d)}/{len(d)} |")
            ns = []
            for r in rounds:
                a, b = by[sk][r], by[pk][r]
                if a["batch_rps"] < b["batch_rps"]:
                    ns.append((b["t_key"] - a["t_key"]) / (1 / a["batch_rps"] - 1 / b["batch_rps"]))
            if ns:
                L.append("")
                L.append(f"Break-even from each round's own ready time and batch throughput: "
                         f"N* = {fmt(ci(ns), 0)} requests (mean of {len(ns)} rounds, 95% CI). "
                         "Measured crossing: the first N in the table above where slim minus Python "
                         "becomes positive.")
    open(base + "_summary.md", "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    print(f"\nwrote {base}.csv, _batch.csv, _runtime.csv, _meta.json, _summary.md")


if __name__ == "__main__":
    main()
