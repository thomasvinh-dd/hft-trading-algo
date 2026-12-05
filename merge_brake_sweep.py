#!/usr/bin/env python3
"""Aggregate the brake-sweep shards into one ranked table."""
import json
import sys
from pathlib import Path

DATA = Path("vietnam_algo/data/backtests")
LOCAL = DATA
VPS = DATA

rows = {}
for d in (LOCAL, VPS):
    for f in sorted(d.glob("brake_sw*.json")):
        try:
            payload = json.loads(f.read_text())
        except Exception:
            continue
        for e in payload.get("results", []):
            key = (e["trigger"], e["reset"], e["scale"])
            rows[key] = e

print("=== the drawdown-brake sweep: %d candidates ===" % len(rows))
print()
print("  %-8s %-7s %-7s %9s %9s %9s %8s %9s %7s" % (
    "trigger", "reset", "scale", "median", "mean", "worst", "meanDD", "worstDD", "score"))
print("  " + "-" * 84)

ranked = sorted(rows.items(), key=lambda kv: kv[1]["score"], reverse=True)
for (t, r, s), e in ranked:
    print("  %-8.1f %-7.1f %-7.2f %8.2f%% %8.2f%% %8.2f%% %7.1f%% %8.1f%% %7.2f" % (
        t, r, s, e["median"], e["mean"], e["worst"], e["mean_dd"],
        e["worst_dd"], e["score"]))

if rows:
    base = rows.get((0.0, 4.0, 0.0)) or rows.get((0.0, 8.0, 0.5))
    if base:
        print()
        print("  the brake-OFF baseline: median %+.2f%%  mean %+.2f%%  worst %+.2f%%  "
              "meanDD %.1f%%  worstDD %.1f%%" % (
                  base["median"], base["mean"], base["worst"],
                  base["mean_dd"], base["worst_dd"]))
    best = ranked[0][1]
    print("  the BEST by score    : trigger %.0f%% / reset %.0f%% / scale %.2f  ->  "
          "median %+.2f%%  mean %+.2f%%  worst %+.2f%%  meanDD %.1f%%  worstDD %.1f%%" % (
              best["trigger"], best["reset"], best["scale"], best["median"],
              best["mean"], best["worst"], best["mean_dd"], best["worst_dd"]))

    # The per-fold detail for the top few.
    print()
    print("=== the per-fold detail for the top 5 ===")
    folds = sorted({m["fold"] for m in best["per_fold"]})
    print("  %-30s %s" % ("candidate", " ".join("%12s" % f for f in folds)))
    for (t, r, s), e in ranked[:5]:
        cells = []
        for f in folds:
            m = next((x for x in e["per_fold"] if x["fold"] == f), None)
            cells.append("%+6.1f/%4.1f" % (m["ret"], m["dd"]) if m else "-")
        print("  t%-4.0f r%-4.0f s%-4.2f      %s" % (t, r, s, " ".join("%12s" % c for c in cells)))

out = DATA / "brake_sweep_merged.json"
out.write_text(json.dumps({
    "results": [e for _, e in ranked],
    "ranked": [{"trigger": e["trigger"], "reset": e["reset"], "scale": e["scale"],
                "score": e["score"], "median": e["median"], "mean": e["mean"],
                "worst": e["worst"], "mean_dd": e["mean_dd"],
                "worst_dd": e["worst_dd"], "positive_folds": e["positive_folds"]}
               for _, e in ranked],
}, ensure_ascii=False, indent=2, default=str))
print()
print("  wrote %s" % out)
