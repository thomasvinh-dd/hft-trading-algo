"""Sweep the re-entry-cooldown parameters with the walk-forward harness.

Why
---

The churn measurement (``research/analyse_churn_cycles.py``) showed the
regime exit is the main source of round-trip churn:

* 96 exit -> re-entry cycles within 10 trading days = **15% of all
  trades**, costing **20.2M VND** in fees (14% of total fees);
* **47 of 96** followed a ``market_bear_exit``;
* in 2022, **23 of the 29** cycles followed a bear exit.

Two mechanisms are tested here:

* ``marketExitReentryCooldownDays`` - a fixed wait before a symbol
  exited by the regime rule can be bought back;
* ``marketExitRequireRegimeRecovery`` - only re-enter once the market
  regime has actually recovered (stronger: it stops the churn
  structurally instead of delaying it).

Every year is measured at its OWN year-end cutoff, so adding a
parameter cannot see the future.

Usage
-----

    python3 research/sweep_reentry_cooldown.py \
        --cooldowns 0 5 10 20 \
        --recovery 0 1 \
        --cutoffs 2020-12-31 ... 2025-12-31 \
        --out /tmp/opencode/cooldown_sweep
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
    from vietnam_algo.libs.backtest import run_momentum_rotation

    folds: dict[str, dict[str, Any]] = {}
    for cutoff in cutoffs:
        tmp_root = Path(tempfile.mkdtemp(prefix="cool_", dir="/tmp/opencode"))
        tmp_data = tmp_root / "data"
        try:
            build_trimmed_data(src_data_dir, tmp_data, cutoff)
            result = run_momentum_rotation(tmp_data, "liquid_stocks", cfg)
            for year, fold in slice_by_year(list(result.equityCurve)).items():
                if year < "2020":
                    continue
                if year not in folds:
                    folds[year] = dict(fold)
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)

    rets = [folds[y]["return_pct"] for y in sorted(folds)]
    dds = [folds[y]["max_drawdown_pct"] for y in sorted(folds)]
    equity = 1.0
    for year in sorted(folds):
        equity *= (1.0 + folds[year]["return_pct"] / 100.0)
    years = len(rets)

    # Churn measurement on the last (fullest) run: count exit ->
    # re-entry cycles within 10 trading days.
    churn = _count_churn(result)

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
        "churn_cycles_10d": churn,
        "trade_count": result.metrics.get("tradeCount"),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{label}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return summary


def _count_churn(result: Any) -> int:
    """Count exit -> re-entry cycles within 10 trading days."""
    from collections import defaultdict

    def get(trade, key, default=""):
        if isinstance(trade, dict):
            return trade.get(key, default)
        return getattr(trade, key, default)

    trades = result.trades
    dates = sorted({str(get(t, "date", "")) for t in trades})
    index_of = {d: i for i, d in enumerate(dates)}

    events: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for trade in trades:
        events[str(get(trade, "symbol", ""))].append(
            (str(get(trade, "date", "")), str(get(trade, "side", "")).upper())
        )

    cycles = 0
    for _symbol, seq in events.items():
        last_exit: str | None = None
        for date, side in seq:
            if side == "SELL":
                last_exit = date
            elif side == "BUY" and last_exit is not None:
                if 0 < index_of[date] - index_of[last_exit] <= 10:
                    cycles += 1
                last_exit = None
    return cycles


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="vietnam_algo/data")
    parser.add_argument(
        "--config-env",
        default="vietnam_algo/env/.env.vietnam-algo-best-ca-fixed-delay6",
    )
    parser.add_argument("--cooldowns", nargs="+", type=int, required=True)
    parser.add_argument("--recovery", nargs="+", type=int, required=True,
                        help="0 = off, 1 = require regime recovery")
    parser.add_argument("--cutoffs", nargs="+", required=True)
    parser.add_argument("--out", default="/tmp/opencode/cooldown_sweep")
    parser.add_argument("--no-brake", action="store_true",
                        help="disable the drawdown brake (measure the cooldown in isolation)")
    args = parser.parse_args(argv)

    repo = REPO_ROOT
    src_data_dir = (repo / args.data_dir).resolve()
    env_path = (repo / args.config_env).resolve()
    out_dir = Path(args.out).resolve()

    base_cfg = config_from_env_file(env_path)
    if args.no_brake:
        base_cfg = replace(base_cfg, drawdownBrakeTriggerPercent=0.0)

    combos = [(c, bool(r)) for c in args.cooldowns for r in args.recovery]
    print(f"{len(combos)} combination(s); each runs {len(args.cutoffs)} backtests\n")

    results: list[dict[str, Any]] = []
    for cooldown, recovery in combos:
        label = f"cd{cooldown}_rec{int(recovery)}"
        cfg = replace(
            base_cfg,
            marketExitReentryCooldownDays=cooldown,
            marketExitRequireRegimeRecovery=recovery,
        )
        started = time.time()
        summary = run_one(src_data_dir, args.cutoffs, cfg, out_dir, label)
        elapsed = (time.time() - started) / 60.0
        results.append(summary)
        print(
            f"{label:18} CAGR={summary['cagr_percent']:+6.2f}%  "
            f"worstYr={summary['worst_year_percent']:+7.2f}%  "
            f"worstDD={summary['worst_year_dd_percent']:+7.2f}%  "
            f"pos={summary['positive_years']}/{summary['years']}  "
            f"churn={summary['churn_cycles_10d']:3}  "
            f"trades={summary['trade_count']:4}  ({elapsed:.1f} min)"
        )

    print("\n=== per-year detail ===")
    years = sorted({y for r in results for y in r["folds_by_year"]})
    header = f"{'config':18} " + " ".join(f"{y:>9}" for y in years)
    print(header)
    print("-" * len(header))
    for r in results:
        row = f"{r['label']:18} "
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
