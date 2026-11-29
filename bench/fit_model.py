#!/usr/bin/env python3
"""
Fit the cold-start cost model with uncertainty, and test it on held-out runs.

    T = c + a * EIF_MiB + b * M_eff_GiB,   M_eff = max(memory_GiB, floor)

    python3 bench/fit_model.py \
        --fit  bench/phases_SIZE.csv,bench/phases_MEMORY.csv \
        --heldout bench/phases_SLIM.csv \
        [--metric first_reply] [--floor 1.0] [--boot 2000] [--out bench/model_fit]

The point fit uses configuration medians (as in the paper). Uncertainty comes
from a bootstrap over launches: each replicate resamples the launches of every
configuration with replacement, recomputes the medians and refits. Reported
intervals are the 2.5th and 97.5th percentiles of 2000 replicates.

Writes <out>/model.md, model.csv, table_model.tex, heldout.csv and
residuals.pdf/png (every launch's residual against the point fit; fitted and
held-out configurations marked differently).
"""

from __future__ import annotations

import argparse
import csv
import os
import statistics as st
import sys
from collections import defaultdict

import numpy as np


def load(paths: str, metric: str):
    """{(label, eif_mib, memory_mib): [values]} over the given CSVs."""
    groups = defaultdict(list)
    for p in [x for x in paths.split(",") if x]:
        for r in csv.DictReader(open(p)):
            if r.get("ok") != "1" or not r.get(metric):
                continue
            key = (r["label"], float(r["eif_mib"]), int(r["memory_mib"]))
            groups[key].append(float(r[metric]))
    return groups


def design(keys, floor):
    return np.array([[1.0, s, max(m / 1024, floor)] for _, s, m in keys])


def fit(keys, y, floor):
    X = design(keys, floor)
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    return coef


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fit", required=True, help="comma-separated CSVs to fit on")
    ap.add_argument("--heldout", default="", help="comma-separated CSVs to test on")
    ap.add_argument("--metric", default="first_reply")
    ap.add_argument("--floor", type=float, default=1.0,
                    help="memory floor in GiB used for M_eff (0 = none)")
    ap.add_argument("--boot", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20261129)
    ap.add_argument("--out", default="bench/model_fit")
    args = ap.parse_args()

    g = load(args.fit, args.metric)
    if len(g) < 3:
        sys.exit("need at least 3 configurations to fit 3 coefficients")
    keys = sorted(g)
    y = np.array([st.median(g[k]) for k in keys])
    coef = fit(keys, y, args.floor)
    pred = design(keys, args.floor) @ coef
    r2 = 1 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum()

    rng = np.random.default_rng(args.seed)
    reps = np.empty((args.boot, 3))
    arrays = [np.array(g[k]) for k in keys]
    for i in range(args.boot):
        yb = np.array([np.median(rng.choice(a, size=len(a), replace=True)) for a in arrays])
        reps[i] = fit(keys, yb, args.floor)
    lo, hi = np.percentile(reps, [2.5, 97.5], axis=0)

    os.makedirs(args.out, exist_ok=True)
    names = [("c", "constant", "s", 1), ("a", "per MiB of EIF", "ms", 1000),
             ("b", "per GiB of memory", "s", 1)]
    with open(os.path.join(args.out, "model.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["coef", "meaning", "unit", "estimate", "ci95_low", "ci95_high"])
        for (sym, meaning, unit, scale), v, l, h in zip(names, coef, lo, hi):
            w.writerow([sym, meaning, unit, round(v * scale, 4), round(l * scale, 4),
                        round(h * scale, 4)])
    with open(os.path.join(args.out, "table_model.tex"), "w") as f:
        f.write("\\begin{tabular}{@{}lrr@{}}\n\\toprule\n"
                "Coefficient & Estimate & 95\\% CI \\\\\n\\midrule\n")
        for (sym, meaning, unit, scale), v, l, h in zip(names, coef, lo, hi):
            f.write(f"{meaning} ({unit}) & {v*scale:.3f} & [{l*scale:.3f}, {h*scale:.3f}] \\\\\n")
        f.write("\\bottomrule\n\\end{tabular}\n")

    # ---- held-out
    hg = load(args.heldout, args.metric) if args.heldout else {}
    held = []
    for k in sorted(hg):
        p = float((design([k], args.floor) @ coef)[0])
        pb = (design([k], args.floor) @ reps.T)[0]
        meas = st.median(hg[k])
        held.append({"label": k[0], "eif_mib": k[1], "memory_mib": k[2], "n": len(hg[k]),
                     "predicted_s": p, "pred_ci95_low": float(np.percentile(pb, 2.5)),
                     "pred_ci95_high": float(np.percentile(pb, 97.5)),
                     "measured_p50_s": meas, "measured_p95_s": float(np.percentile(hg[k], 95)),
                     "error_ms": (meas - p) * 1000})
    if held:
        with open(os.path.join(args.out, "heldout.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(held[0].keys()))
            w.writeheader()
            for h in held:
                w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in h.items()})

    # ---- residual plot: every launch
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(3.5, 2.4))
        for src, marker, col, lab in ((g, "o", "0.25", "fitted configs"),
                                      (hg, "^", "0.6", "held-out configs")):
            xs, rs = [], []
            for k, vals in src.items():
                p = float((design([k], args.floor) @ coef)[0])
                xs += [p] * len(vals)
                rs += [(v - p) * 1000 for v in vals]
            if xs:
                ax.scatter(xs, rs, s=9, marker=marker, facecolors="none",
                           edgecolors=col, linewidths=0.7, label=lab)
        ax.axhline(0, color="0.4", lw=0.6)
        ax.set_xlabel("Predicted cold start (s)", fontsize=8)
        ax.set_ylabel("Measured \u2212 predicted (ms)", fontsize=8)
        ax.tick_params(labelsize=7)
        ax.legend(fontsize=7, frameon=False)
        for s_ in ("top", "right"):
            ax.spines[s_].set_visible(False)
        fig.tight_layout(pad=0.2)
        for ext in ("pdf", "png"):
            fig.savefig(os.path.join(args.out, f"residuals.{ext}"), dpi=200)
    except ImportError:
        print("matplotlib missing: residual plot skipped")

    # ---- summary
    resid_ms = (y - pred) * 1000
    L = [f"# Cold-start model ({args.metric})", "",
         f"Fitted on {len(keys)} configurations, {sum(len(v) for v in g.values())} launches; "
         f"M_eff = max(M, {args.floor}) GiB; {args.boot} bootstrap replicates.", "",
         "| coefficient | estimate | 95% CI |", "|---|---|---|"]
    for (sym, meaning, unit, scale), v, l, h in zip(names, coef, lo, hi):
        L.append(f"| {meaning} ({unit}) | {v*scale:.3f} | [{l*scale:.3f}, {h*scale:.3f}] |")
    L += ["", f"R² on configuration medians = {r2:.5f}; largest in-sample error "
              f"{abs(resid_ms).max():.0f} ms.", ""]
    if held:
        L += ["## Held-out", "", "| config | n | predicted s (95% CI) | measured p50 s | p95 s | error ms |",
              "|---|---|---|---|---|---|"]
        for h in held:
            L.append(f"| {h['label']} {h['eif_mib']} MiB m{h['memory_mib']} | {h['n']} | "
                     f"{h['predicted_s']:.3f} [{h['pred_ci95_low']:.3f}, {h['pred_ci95_high']:.3f}] | "
                     f"{h['measured_p50_s']:.3f} | {h['measured_p95_s']:.3f} | {h['error_ms']:+.0f} |")
    open(os.path.join(args.out, "model.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    print(f"wrote {args.out}/")


if __name__ == "__main__":
    main()
