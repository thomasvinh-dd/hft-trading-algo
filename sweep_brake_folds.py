"""Sweep the drawdown-brake parameters on the 5 walk-forward folds.

Why
---
The brake is the only knob that improves the WORST fold, and its
current setting (trigger 15% / reset 8% / scale 0.5) was never tuned
against the fixed engine — it was inherited from the concurrent
session's first pass, before the sector-cap fix.

The sector fix changed the book's size (it can now hold 10 positions
instead of 3), so the brake's thresholds were calibrated against a
different strategy than the one that will run.

This sweeps the three brake knobs over the SAME five folds used
everywhere else in this investigation, so the numbers are comparable
with validate_fixed.py.

Selection is on the OUT-OF-SAMPLE folds only, and the score is
risk-adjusted, because the drawdown is the binding constraint for a
22M-VND account:

    score = mean(return) - 1.0 * mean(|max_drawdown|)

A candidate that merely wins one fold is not interesting.

Usage
-----
    python3 sweep_brake_folds.py --out vietnam_algo/data/backtests/brake_sweep.json
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from dataclasses import replace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import vietnam_algo.libs.backtest as bt  # noqa: E402

DATA = REPO_ROOT / "vietnam_algo" / "data"
ENV = REPO_ROOT / "vietnam_algo" / "env" / ".env.vietnam-algo-best-ca-fixed-delay6"

FOLDS = [
    ("fold 1", "2020-01-01", "2021-12-31"),
    ("fold 2", "2021-01-01", "2022-12-31"),
    ("fold 3", "2022-01-01", "2023-12-31"),
    ("fold 4", "2023-01-01", "2024-12-31"),
    ("fold 5", "2024-01-01", "2026-10-28"),
]

# The brake grid. The trigger is the drawdown at which the brake
# engages; the reset is the (smaller) drawdown at which it releases —
# the gap between them is the hysteresis that stops it oscillating;
# the scale is the exposure multiplier while it is engaged.
#
# The grid is deliberately small: each candidate costs ~15 min (five
# folds), so 60 candidates is a 15-hour sweep. These are the settings
# that matter:
#
#   * trigger 0    — the brake OFF (the baseline every other row is
#                    measured against);
#   * trigger 8/12/15/20 — early, medium and late engagement;
#   * reset < trigger — the hysteresis; a reset equal to the trigger
#                    would make the brake oscillate;
#   * scale 0      — stop out entirely (the most defensive setting);
#   * scale 0.25/0.5 — halve or quarter the exposure.
TRIGGERS = [0.0, 8.0, 12.0, 15.0, 20.0]
RESETS = [4.0, 8.0]
SCALES = [0.0, 0.5]


def env_config():
    from research.walk_forward_momentum import config_from_env_file

    return config_from_env_file(ENV)


def run_fold(cfg, start, end):
    r = bt.run_momentum_rotation(data_dir=DATA, config=cfg,
                                 start_date=start, end_date=end)
    m = r.metrics
    return {
        "ret": float(m.get("totalReturnPercent", 0.0)),
        "dd": abs(float(m.get("maxDrawdownPercent", 0.0))),
        "trades": int(m.get("tradeCount", 0)),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DATA / "backtests" / "brake_sweep.json"))
    ap.add_argument("--quick", action="store_true",
                    help="only the two worst folds (much faster)")
    ap.add_argument("--shard", default="0/1",
                    help="run only part of the grid: i/n (0-based index)")
    args = ap.parse_args()

    base = env_config()
    folds = FOLDS
    if args.quick:
        folds = [f for f in FOLDS if f[0] in ("fold 3", "fold 5")]

    # Sharding: the grid is expensive, so it can be split across
    # machines. Every candidate is independent, so a shard produces the
    # same answer as the whole grid for the candidates it covers.
    shard_i, shard_n = (int(x) for x in args.shard.split("/"))
    if shard_n > 1:
        all_candidates = [
            (t, r, s)
            for t in TRIGGERS for r in RESETS for s in SCALES
            if not t or r < t
        ]
        selected = [c for i, c in enumerate(all_candidates) if i % shard_n == shard_i]
        print("  shard      : %d/%d (%d of %d candidates)"
              % (shard_i, shard_n, len(selected), len(all_candidates)))
    else:
        selected = None

    print("=== the drawdown-brake sweep ===")
    print("  folds      : %s" % ", ".join(f[0] for f in folds))
    print("  score      : mean(return) - 1.0 * mean(|max drawdown|)")
    print("  candidates : %d" % (len(TRIGGERS) * len(RESETS) * len(SCALES)))
    print()

    results = []
    done = 0
    total = len(TRIGGERS) * len(RESETS) * len(SCALES)
    for trigger in TRIGGERS:
        for reset in RESETS:
            if trigger and reset >= trigger:
                # The reset must be SMALLER than the trigger, otherwise
                # the brake can never release (or releases instantly).
                continue
            for scale in SCALES:
                if selected is not None and (trigger, reset, scale) not in selected:
                    continue
                cfg = replace(
                    base,
                    drawdownBrakeTriggerPercent=trigger,
                    drawdownBrakeResetPercent=reset,
                    drawdownBrakeScaleMultiplier=scale,
                    drawdownBrakeStopOut=(scale == 0.0),
                )
                t0 = time.time()
                per_fold = []
                for name, vs, ve in folds:
                    m = run_fold(cfg, vs, ve)
                    m["fold"] = name
                    per_fold.append(m)
                rets = [m["ret"] for m in per_fold]
                dds = [m["dd"] for m in per_fold]
                score = (statistics.mean(rets) if rets else 0.0) \
                    - 1.0 * (statistics.mean(dds) if dds else 0.0)
                entry = {
                    "trigger": trigger, "reset": reset, "scale": scale,
                    "median": statistics.median(rets) if rets else 0.0,
                    "mean": statistics.mean(rets) if rets else 0.0,
                    "worst": min(rets) if rets else 0.0,
                    "best": max(rets) if rets else 0.0,
                    "mean_dd": statistics.mean(dds) if dds else 0.0,
                    "worst_dd": max(dds) if dds else 0.0,
                    "positive_folds": sum(1 for r in rets if r > 0),
                    "folds": len(rets),
                    "score": score,
                    "per_fold": per_fold,
                }
                results.append(entry)
                done += 1
                print("  trigger=%5.1f reset=%5.1f scale=%4.2f | "
                      "median=%7.2f%% mean=%7.2f%% worst=%7.2f%% "
                      "meanDD=%5.1f%% worstDD=%5.1f%% %d/%d  score=%7.2f  (%.0fs)"
                      % (trigger, reset, scale, entry["median"], entry["mean"],
                         entry["worst"], entry["mean_dd"], entry["worst_dd"],
                         entry["positive_folds"], entry["folds"], score,
                         time.time() - t0))
                sys.stdout.flush()

    print()
    print("=" * 96)
    print("  the candidates by score (risk-adjusted, out-of-sample only)")
    print("=" * 96)
    ranked = sorted(results, key=lambda e: e["score"], reverse=True)
    print("  %-8s %-8s %-7s %9s %9s %9s %9s %8s" % (
        "trigger", "reset", "scale", "median", "mean", "worst", "meanDD", "score"))
    for e in ranked:
        print("  %-8.1f %-8.1f %-7.2f %8.2f%% %8.2f%% %8.2f%% %8.1f%% %8.2f" % (
            e["trigger"], e["reset"], e["scale"], e["median"], e["mean"],
            e["worst"], e["mean_dd"], e["score"]))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "folds": [{"name": n, "test": [vs, ve]} for n, vs, ve in folds],
        "results": results,
        "ranked": [{k: e[k] for k in ("trigger", "reset", "scale", "score",
                                       "median", "mean", "worst", "mean_dd",
                                       "worst_dd", "positive_folds")}
                  for e in ranked],
    }, ensure_ascii=False, indent=2, default=str))
    print()
    print("  wrote %s" % out)


if __name__ == "__main__":
    main()
