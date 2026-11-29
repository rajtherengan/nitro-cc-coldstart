#!/usr/bin/env python3
"""
Analyse a phase-level cold-start CSV from bench/coldstart_phases.py.

    python3 bench/analyze_coldstart.py bench/phases_YYYYMMDD_HHMM.csv

Writes <csv-stem>_analysis/ with:
    summary.md          medians per config and phase, plus the size attribution
    phases_median.csv   median time of every mark, per config
    attribution.csv     per segment: ms per MiB of EIF, share of the total slope
    table_phases.tex    LaTeX table of the attribution
    fig_phases.pdf/png  stacked bars: where the cold start goes, per config

Segments are taken between consecutive marks in the order the marks actually
occur (by median), not in an assumed order, so the analysis does not depend on
guesses about when nitro-cli prints what.
"""

from __future__ import annotations

import csv
import os
import statistics as st
import sys
from collections import defaultdict

MARKS = ["alloc_print", "started_print", "cli_return", "guest_zero",
         "k_unpack", "k_unpack_alt", "k_free_initrd", "k_run_init",
         "proc_start", "py_start", "imports_done", "listen", "accept",
         "first_secret", "first_reply"]

NAMES = {
    "t0": "run-enclave called",
    "alloc_print": "CLI: allocating memory",
    "started_print": "CLI: enclave started",
    "cli_return": "CLI returned",
    "guest_zero": "guest kernel clock starts",
    "k_unpack": "kernel: unpacking initramfs",
    "k_unpack_alt": "kernel: unpacking rootfs",
    "k_free_initrd": "kernel: initramfs done",
    "k_run_init": "kernel: run /init",
    "proc_start": "app process created",
    "py_start": "app.py first line",
    "imports_done": "app imports done",
    "listen": "app listening",
    "accept": "parent connects",
    "first_secret": "KMS key unwrapped",
    "first_reply": "first reply",
}


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def pctl(vals, q):
    """Percentile with linear interpolation (numpy's default)."""
    v = sorted(vals)
    if not v:
        return None
    k = (len(v) - 1) * q / 100
    f = int(k)
    c = min(f + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


SPREAD_METRICS = [("first_reply", "first reply"), ("first_secret", "key unwrapped"),
                  ("accept", "parent connects")]


def linfit(xs, ys):
    n = len(xs)
    if n < 3 or len(set(xs)) < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    sst = sum((y - my) ** 2 for y in ys)
    sse = sum((y - a - b * x) ** 2 for x, y in zip(xs, ys))
    return a, b, (1 - sse / sst) if sst > 0 else 1.0


def main(path: str) -> None:
    rows = [r for r in csv.DictReader(open(path)) if r.get("ok") == "1"]
    if not rows:
        sys.exit("no successful trials in " + path)
    outdir = path.rsplit(".", 1)[0] + "_analysis"
    os.makedirs(outdir, exist_ok=True)

    groups = defaultdict(list)
    for r in rows:
        groups[(r["label"], int(r["memory_mib"]), int(r["cpus"]))].append(r)
    cfgs = sorted(groups, key=lambda k: (float(groups[k][0]["eif_mib"]), k[1], k[2]))

    # median of each mark per config; keep marks present in every config
    med = {}
    for k in cfgs:
        med[k] = {}
        for m in MARKS:
            v = [fnum(r[m]) for r in groups[k] if fnum(r.get(m)) is not None]
            if v:
                med[k][m] = st.median(v)
    present = [m for m in MARKS if all(m in med[k] for k in cfgs)]
    order = sorted(present, key=lambda m: st.median(med[k][m] for k in cfgs))
    segs = list(zip(["t0"] + order[:-1], order))

    # ---- per-config medians
    with open(os.path.join(outdir, "phases_median.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["label", "eif_mib", "memory_mib", "cpus", "n"] + order)
        for k in cfgs:
            w.writerow([k[0], groups[k][0]["eif_mib"], k[1], k[2], len(groups[k])]
                       + [round(med[k][m], 4) for m in order])

    # ---- spread per config: median is not enough for scale-out decisions
    spread = []
    for k in cfgs:
        for col, label in SPREAD_METRICS:
            v = [fnum(r.get(col)) for r in groups[k] if fnum(r.get(col)) is not None]
            if not v:
                continue
            spread.append({
                "label": k[0], "eif_mib": groups[k][0]["eif_mib"], "memory_mib": k[1],
                "cpus": k[2], "metric": col, "n": len(v),
                "p50": pctl(v, 50), "p95": pctl(v, 95),
                "iqr": pctl(v, 75) - pctl(v, 25), "min": min(v), "max": max(v),
            })
    with open(os.path.join(outdir, "spread.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(spread[0].keys()))
        w.writeheader()
        for r in spread:
            w.writerow({kk: (round(vv, 4) if isinstance(vv, float) else vv)
                        for kk, vv in r.items()})
    with open(os.path.join(outdir, "table_spread.tex"), "w") as f:
        f.write("\\begin{tabular}{@{}lrrrrrr@{}}\n\\toprule\n"
                "Config & $n$ & p50 (s) & p95 (s) & IQR (ms) & min (s) & max (s) \\\\\n"
                "\\midrule\n")
        for r in spread:
            if r["metric"] not in ("first_reply", "first_secret"):
                continue
            name = f"{r['label']} m{r['memory_mib']} c{r['cpus']} ({r['metric']})"
            name = name.replace("_", "\\_")
            f.write(f"{name} & {r['n']} & {r['p50']:.3f} & {r['p95']:.3f} & "
                    f"{r['iqr']*1000:.0f} & {r['min']:.3f} & {r['max']:.3f} \\\\\n")
        f.write("\\bottomrule\n\\end{tabular}\n")

    # ---- size attribution: fit each mark vs EIF MiB over all trials that
    # share memory/cpus with the most common setting
    base = max({(k[1], k[2]) for k in cfgs},
               key=lambda mc: sum(1 for k in cfgs if (k[1], k[2]) == mc))
    sweep = [r for k in cfgs if (k[1], k[2]) == base for r in groups[k]]
    fits = {}
    for m in order:
        pts = [(float(r["eif_mib"]), fnum(r[m])) for r in sweep
               if fnum(r.get(m)) is not None]
        f = linfit([p[0] for p in pts], [p[1] for p in pts])
        if f:
            fits[m] = f
    attribution = []
    total_slope = fits[order[-1]][1] if order and order[-1] in fits else None
    for a, b in segs:
        if b not in fits or (a != "t0" and a not in fits):
            continue
        ia, sa = (0.0, 0.0) if a == "t0" else fits[a][:2]
        ib, sb = fits[b][:2]
        attribution.append({
            "segment": f"{NAMES[a]} -> {NAMES[b]}",
            "fixed_ms": (ib - ia) * 1000,
            "ms_per_mib": (sb - sa) * 1000,
            "share_of_slope": (sb - sa) / total_slope if total_slope else None,
        })
    with open(os.path.join(outdir, "attribution.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["segment", "fixed_ms", "ms_per_mib",
                                          "share_of_slope"])
        w.writeheader()
        for a in attribution:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v)
                        for k, v in a.items()})

    # ---- LaTeX
    with open(os.path.join(outdir, "table_phases.tex"), "w") as f:
        f.write("\\begin{tabular}{lrrr}\n\\hline\n"
                "Segment & Fixed (ms) & ms/MiB & Share of slope \\\\\n\\hline\n")
        for a in attribution:
            share = f"{a['share_of_slope']*100:.1f}\\%" if a["share_of_slope"] is not None else "--"
            seg = a["segment"].replace("->", r"$\to$").replace("_", r"\_")
            f.write(f"{seg} & "
                    f"{a['fixed_ms']:.0f} & {a['ms_per_mib']:.2f} & {share} \\\\\n")
        f.write("\\hline\n\\end{tabular}\n")

    # ---- markdown summary
    lines = [f"# Phase-level cold start: `{os.path.basename(path)}`", "",
             f"{len(rows)} successful trials, {len(cfgs)} configs. "
             "Times are medians in seconds since `nitro-cli run-enclave` was called.", ""]
    hdr = ["config", "EIF MiB", "n"] + [NAMES[m] for m in order]
    lines += ["| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
    for k in cfgs:
        lines.append("| " + " | ".join(
            [f"{k[0]} m{k[1]} c{k[2]}", groups[k][0]["eif_mib"], str(len(groups[k]))]
            + [f"{med[k][m]:.3f}" for m in order]) + " |")
    lines += ["", f"## Where the size-dependent cost goes "
                  f"(memory {base[0]} MiB, {base[1]} vCPUs)", "",
              "| segment | fixed ms | ms per MiB | share of slope |", "|---|---|---|---|"]
    for a in attribution:
        share = f"{a['share_of_slope']*100:.1f}%" if a["share_of_slope"] is not None else "–"
        lines.append(f"| {a['segment']} | {a['fixed_ms']:.0f} | "
                     f"{a['ms_per_mib']:.2f} | {share} |")
    lines += ["", "## Spread across launches", "",
              "| config | metric | n | p50 s | p95 s | IQR ms | min s | max s |",
              "|---|---|---|---|---|---|---|---|"]
    for r in spread:
        lines.append(f"| {r['label']} m{r['memory_mib']} c{r['cpus']} | {r['metric']} | "
                     f"{r['n']} | {r['p50']:.3f} | {r['p95']:.3f} | {r['iqr']*1000:.0f} | "
                     f"{r['min']:.3f} | {r['max']:.3f} |")
    if order and order[-1] in fits:
        a0, b0, r2 = fits[order[-1]]
        lines += ["", f"End to end: {a0:.3f} s + {b0*1000:.2f} ms/MiB "
                      f"(R² = {r2:.4f}), i.e. about {1/b0:.0f} MiB/s of EIF."]
    missing = [m for m in MARKS if m not in present]
    if missing:
        lines += ["", "Marks not available in every config (not segmented): "
                  + ", ".join(missing)]
    open(os.path.join(outdir, "summary.md"), "w").write("\n".join(lines) + "\n")

    # ---- figure
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib missing: skipped figure")
    else:
        fig, ax = plt.subplots(figsize=(9, max(3.2, 0.45 * len(cfgs) + 1.6)))
        cmap = plt.get_cmap("tab20")
        ylabels = [f"{k[0]} ({groups[k][0]['eif_mib']} MiB)"
                   + ("" if (k[1], k[2]) == base else f" m{k[1]} c{k[2]}")
                   for k in cfgs]
        for i, (a, b) in enumerate(segs):
            left = [0.0 if a == "t0" else med[k][a] for k in cfgs]
            width = [med[k][b] - l for k, l in zip(cfgs, left)]
            ax.barh(range(len(cfgs)), width, left=left, color=cmap(i % 20),
                    label=NAMES[b], height=0.7)
        ax.set_yticks(range(len(cfgs)))
        ax.set_yticklabels(ylabels, fontsize=8)
        ax.set_xlabel("seconds since run-enclave")
        ax.legend(fontsize=7, loc="upper left", bbox_to_anchor=(1.01, 1.0),
                  title="phase ends at", title_fontsize=7, frameon=False)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        fig.tight_layout()
        for ext in ("pdf", "png"):
            fig.savefig(os.path.join(outdir, f"fig_phases.{ext}"), dpi=200)

    print(open(os.path.join(outdir, "summary.md")).read())
    print(f"wrote {outdir}/")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
