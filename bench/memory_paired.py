#!/usr/bin/env python3
"""
Paired effect of enclave memory on steady-state performance.

    python3 bench/memory_paired.py bench/steady_20261130_0018.csv [--low 1024 --high 3072]

For every image and request size, pairs the run at --high MiB with the run at
--low MiB of the same image in the same round, and reports the mean of the
differences (high minus low) with a 95% t-interval, for p50, p99 and
throughput, plus the difference relative to the low-memory mean. An interval
that is narrow and contains zero bounds the effect; overlap of the two
per-configuration intervals alone does not.
"""
from __future__ import annotations

import argparse
import csv
import math
import statistics as st
from collections import defaultdict

# two-sided 95% t quantiles by degrees of freedom
T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365,
       8: 2.306, 9: 2.262, 10: 2.228, 11: 2.201, 12: 2.179, 14: 2.145, 19: 2.093,
       29: 2.045}


def t95(df: int) -> float:
    if df in T95:
        return T95[df]
    keys = sorted(T95)
    return T95[max(k for k in keys if k <= df)] if df > 1 else T95[1]


def ci(xs):
    m = st.mean(xs)
    if len(xs) < 2:
        return m, float("nan"), float("nan")
    h = t95(len(xs) - 1) * st.stdev(xs) / math.sqrt(len(xs))
    return m, m - h, m + h


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--low", type=int, default=1024)
    ap.add_argument("--high", type=int, default=3072)
    args = ap.parse_args()

    runs = defaultdict(dict)  # (config, records) -> {(round, mem): row}
    for r in csv.DictReader(open(args.csv)):
        # runs before 30 Nov 03:00 named the column "image"; later ones "config"
        key = (r.get("config") or r.get("image"), int(r["records"]))
        runs[key][(int(r["round"]), int(r["memory_mib"]))] = r

    print(f"# Memory effect: {args.high} MiB minus {args.low} MiB, paired by round\n")
    print("| image | records | n | p50 ms | p99 ms | req/s |")
    print("|---|---|---|---|---|---|")
    for (cfg, rec) in sorted(runs):
        d = runs[(cfg, rec)]
        rounds = sorted({rd for rd, _ in d})
        pairs = [(d[(rd, args.low)], d[(rd, args.high)]) for rd in rounds
                 if (rd, args.low) in d and (rd, args.high) in d]
        if not pairs:
            continue
        cells = []
        for col, fmt in (("p50_ms", "{:+.3f}"), ("p99_ms", "{:+.2f}"), ("rps", "{:+.0f}")):
            diffs = [float(hi[col]) - float(lo[col]) for lo, hi in pairs]
            base = st.mean(float(lo[col]) for lo, _ in pairs)
            m, l, h = ci(diffs)
            cells.append(f"{fmt.format(m)} [{fmt.format(l)}, {fmt.format(h)}] "
                         f"({100 * m / base:+.1f}%)")
        print(f"| {cfg} | {rec} | {len(pairs)} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
