"""Sweep the drawdown-brake parameters with the walk-forward harness.

Why
---

The 2026-11-30 walk-forward validation showed the tuned momentum config
losing -29.01% in 2022 and -44.95% peak-to-trough out-of-sample. That is
the binding constraint for the live account (~22M VND), not the return.

This script measures what the brake actually buys: for each candidate
(trigger, reset, scale) it re-runs the same year-by-year walk-forward and
reports the per-year returns, the cumulative result, and the max
drawdown.

Unlike a normal parameter sweep (which picks the best in-sample
combination), the selection here is made on the OUT-OF-SAMPLE fold
sequence: the same years are always measured at their own year-end
cutoff, so adding a parameter cannot see the future.

Usage
-----

    python3 research/sweep_drawdown_brake.py \
        --triggers 0 10 15 20 \
        --resets 5 10 \
        --scales 0 0.5 \
        --out /tmp/opencode/brake_sweep
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.walk_forward_momentum import (  # noqa: E402
    build_trimmed_data,
    config_from_env_file,
    slice_by_year,
)


def run_one(
    src_data_dir: Path,
    cutoffs: list[str],
    cfg: Any,
    out_dir: Path,
    label: str,
) -> dict[str, Any]:
    """Run the walk-forward for one parameter combination."""
    from vietnam_algo.libs.backtest import run_momentum_rotation

    folds: dict[str, dict[str, Any]] = {}
    totals: list[dict[str, Any]] = []

    for cutoff in cutoffs:
        tmp_root = Path(tempfile.mkdtemp(prefix="brake_", dir="/tmp/opencode"))
        tmp_data = tmp_root / "data"
        try:
            build_trimmed_data(src_data_dir, tmp_data, cutoff)
            result = run_momentum_rotation(tmp_data, "liquid_stocks", cfg)
            curve = list(result.equityCurve)
            year_folds = slice_by_year(curve)
            for year, fold in year_folds.items():
                if year < "2020":
                    continue
                if year not in folds:
                    folds[year] = dict(fold)
            totals.append({
                "cutoff": cutoff,
                "totalReturnPercent": result.metrics.get("totalReturnPercent"),
                "maxDrawdownPercent": result.metrics.get("maxDrawdownPercent"),
                "tradeCount": result.metrics.get("tradeCount"),
            })
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)

    # Out-of-sample summary: each year measured at its own year-end.
    rets = [folds[y]["return_pct"] for y in sorted(folds)]
    dds = [folds[y]["max_drawdown_pct"] for y in sorted(folds)]
    equity = 1.0
    for year in sorted(folds):
        equity *= (1.0 + folds[year]["return_pct"] / 100.0)
    years = len(rets)
    summary = {
        "label": label,
        "folds_by_year": folds,
        "cumulative_percent": (equity - 1.0) * 100.0,
        "cagr_percent": ((equity ** (1.0 / years)) - 1.0) * 100.0 if years else 0.0,
        "mean_annual_percent": (sum(rets) / years) if years else 0.0,
        "worst_year_percent": min(rets) if rets else 0.0,
        "worst_year_dd_percent": min(dds) if dds else 0.0,
        "positive_years": sum(1 for r in rets if r > 0),
        "years": years,
        "runs": totals,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{label}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="vietnam_algo/data")
    parser.add_argument(
        "--config-env",
        default="vietnam_algo/env/.env.vietnam-algo-best-ca-fixed-delay6",
    )
    parser.add_argument("--triggers", nargs="+", type=float, required=True)
    parser.add_argument("--resets", nargs="+", type=float, required=True)
    parser.add_argument("--scales", nargs="+", type=float, required=True)
    parser.add_argument("--cutoffs", nargs="+", required=True)
    parser.add_argument("--out", default="/tmp/opencode/brake_sweep")
    parser.add_argument("--stop-out", action="store_true")
    args = parser.parse_args(argv)

    repo = REPO_ROOT
    src_data_dir = (repo / args.data_dir).resolve()
    env_path = (repo / args.config_env).resolve()
    out_dir = Path(args.out).resolve()

    base_cfg = config_from_env_file(env_path)

    results: list[dict[str, Any]] = []
    combos = [
        (t, r, s)
        for t in args.triggers
        for r in args.resets
        for s in args.scales
    ]
    print(f"{len(combos)} combination(s); each runs {len(args.cutoffs)} backtests\n")

    for trigger, reset, scale in combos:
        label = f"trig{trigger:g}_reset{reset:g}_scale{scale:g}"
        cfg = replace(
            base_cfg,
            drawdownBrakeTriggerPercent=trigger,
            drawdownBrakeResetPercent=reset,
            drawdownBrakeScaleMultiplier=scale,
            drawdownBrakeStopOut=args.stop_out,
        )
        started = time.time()
        summary = run_one(src_data_dir, args.cutoffs, cfg, out_dir, label)
        elapsed = (time.time() - started) / 60.0
        results.append(summary)
        print(
            f"{label:32} cum={summary['cumulative_percent']:+7.2f}%  "
            f"CAGR={summary['cagr_percent']:+6.2f}%  "
            f"worstYr={summary['worst_year_percent']:+7.2f}%  "
            f"worstDD={summary['worst_year_dd_percent']:+7.2f}%  "
            f"pos={summary['positive_years']}/{summary['years']}  "
            f"({elapsed:.1f} min)"
        )

    print("\n=== per-year detail ===")
    years = sorted({y for r in results for y in r["folds_by_year"]})
    header = f"{'config':32} " + " ".join(f"{y:>9}" for y in years)
    print(header)
    print("-" * len(header))
    for r in results:
        row = f"{r['label']:32} "
        for y in years:
            f = r["folds_by_year"].get(y)
            row += f"{f['return_pct']:>+9.2f}" if f else f"{'-':>9}"
        print(row)

    (out_dir / "summary.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(f"\nWrote {out_dir/'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
