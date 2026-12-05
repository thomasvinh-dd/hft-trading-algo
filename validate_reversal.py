"""Walk-forward test of the INVERTED (reversal) signal.

2026-12-04. The momentum-presence test showed the market is
REVERSAL-driven, not momentum-driven:

    best 12-1 momentum        252d excess  -9.05%  (positive 38/156)
    best by the strategy score 252d excess  -4.13%  (positive 39/128)
    worst 12-1 momentum       252d excess  +6.08%  (positive 105/174)

So the question is whether a strategy that BUYS THE LOSERS beats one
that buys the winners, on the same walk-forward folds.

This uses the REAL engine (``run_momentum_rotation``) with its new
``ranking`` switch, so the reversal variant differs from the momentum
one in NOTHING but the direction of the candidate ordering. (An earlier
attempt re-implemented the backtest and produced different numbers —
it was buggy. The engine is the source of truth.)

The equal-weight buy & hold benchmark is included: a strategy has to
beat THAT to be worth trading, not merely a worse-configured version
of itself.

A NOTE ON THE FOLDS
--------------------
The price history per symbol starts at different dates, and the
universe filter needs 252 bars, so the point-in-time universe is EMPTY
before late 2019, 57 names at 2021-01-04, and only the full 100 from
2022-01-03 onward. Folds 1 and 2 therefore run against a ramping
universe and are NOT comparable with folds 3-5. The per-fold universe
size is reported so this is visible.
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from vietnam_algo.libs.backtest import (
    initialize_backtest_context,
    resolve_universe_for_date,
    sorted_trading_dates,
)
from vietnam_algo.libs.config import StrategyConfig
from vietnam_algo.libs.strategy_configs import get_strategy_config
import vietnam_algo.libs.backtest as bt

DATA = Path("vietnam_algo/data")
OUT = DATA / "backtests" / "walkforward_reversal.json"

FOLDS = [
    ("fold 1", "2020-01-01", "2021-12-31"),
    ("fold 2", "2021-01-01", "2022-12-31"),
    ("fold 3", "2022-01-01", "2023-12-31"),
    ("fold 4", "2023-01-01", "2024-12-31"),
    ("fold 5", "2024-01-01", "2026-10-28"),
]


def universe_size(data_dir, config, start_date):
    ctx = initialize_backtest_context(data_dir, "liquid_stocks", config)
    u = resolve_universe_for_date(
        start_date, ctx.candidatePriceTable, ctx.metadataBySymbol,
        config.universe, config.usePointInTimeUniverse, ctx.universeCache,
        fallback_symbols=ctx.fallbackUniverse)
    return len(u)


def run_buy_and_hold(data_dir, config, start_date, end_date):
    """Equal-weight buy & hold of the point-in-time universe."""
    ctx = initialize_backtest_context(data_dir, "liquid_stocks", config)
    price_table = ctx.priceTable
    dates = sorted_trading_dates(price_table)
    window = [d for d in dates if start_date <= d <= end_date]
    if not window:
        return {}
    universe = set(resolve_universe_for_date(
        window[0], ctx.candidatePriceTable, ctx.metadataBySymbol,
        config.universe, config.usePointInTimeUniverse, ctx.universeCache,
        fallback_symbols=ctx.fallbackUniverse))
    p0 = {}
    for s in universe:
        bar = (price_table.get(s) or {}).get(window[0])
        if bar and bar.close > 0:
            p0[s] = bar.close
    p1 = {}
    for s in universe:
        bar = (price_table.get(s) or {}).get(window[-1])
        if bar and bar.close > 0:
            p1[s] = bar.close
    common = [s for s in p0 if s in p1]
    if not common:
        return {}
    ret = statistics.mean(p1[s] / p0[s] - 1.0 for s in common) * 100
    equity = [config.initialCash]
    for d in window:
        vals = []
        for s in common:
            b0 = (price_table.get(s) or {}).get(window[0])
            bd = (price_table.get(s) or {}).get(d)
            if b0 and bd and b0.close > 0:
                vals.append(bd.close / b0.close)
        if vals:
            equity.append(config.initialCash * statistics.mean(vals))
    peak = 0.0
    max_dd = 0.0
    for e in equity:
        peak = max(peak, e)
        if peak > 0:
            max_dd = min(max_dd, (e - peak) / peak)
    return {
        "totalReturnPercent": ret,
        "maxDrawdownPercent": max_dd * 100,
        "tradeCount": 0,
    }


def main():
    best = get_strategy_config("momentum_best")
    from vietnam_algo.main import build_parser, strategy_config_from_args
    defaults = strategy_config_from_args(build_parser().parse_args([
        "auto-trading-bot", "--account-no", "0003937868",
        "--loan-package-id", "1775", "--strategy", "momentum"]))

    print("=== walk-forward: the INVERTED (reversal) signal ===")
    print("    (the real engine, with only the RANKING DIRECTION changed)")
    print()

    results = {"MOMENTUM BEST": [], "REVERSAL": [], "DEFAULTS": [], "BUY & HOLD": []}
    universe_sizes = {}

    for name, vs, ve in FOLDS:
        uni = universe_size(DATA, best, vs)
        universe_sizes[name] = uni
        print("=== %s : test %s .. %s  (universe at the start: %d) ==="
              % (name, vs, ve, uni))

        for label, cfg, ranking in (
            ("MOMENTUM BEST", best, "momentum"),
            ("REVERSAL", best, "reversal"),
            ("DEFAULTS", defaults, "momentum"),
        ):
            t0 = time.time()
            r = bt.run_momentum_rotation(data_dir=DATA, config=cfg,
                                         start_date=vs, end_date=ve,
                                         ranking=ranking)
            m = r.metrics
            results[label].append(m)
            print("    %-13s ret=%8.2f%%  dd=%7.2f%%  trades=%-5d  (%.0fs)"
                  % (label, m.get("totalReturnPercent", 0),
                     m.get("maxDrawdownPercent", 0), m.get("tradeCount", 0),
                     time.time() - t0))
            sys.stdout.flush()

        b = run_buy_and_hold(DATA, best, vs, ve)
        results["BUY & HOLD"].append(b)
        print("    %-13s ret=%8.2f%%  dd=%7.2f%%  (benchmark)"
              % ("BUY & HOLD", b.get("totalReturnPercent", 0),
                 b.get("maxDrawdownPercent", 0)))
        sys.stdout.flush()
        print()

    print("=" * 84)
    print("  %-14s %9s %9s %9s %9s %8s" % (
        "strategy", "median", "mean", "worst", "best", "folds>0"))
    print("=" * 84)
    summary = {}
    for label, ms in results.items():
        rets = [float(m.get("totalReturnPercent", 0)) for m in ms]
        dds = [abs(float(m.get("maxDrawdownPercent", 0))) for m in ms]
        summary[label] = {
            "returns": rets, "drawdowns": dds,
            "median": statistics.median(rets),
            "mean": sum(rets) / len(rets),
            "worst": min(rets), "best": max(rets),
            "positive_folds": sum(1 for r in rets if r > 0),
            "folds": len(rets),
            "median_dd": statistics.median(dds),
        }
        print("  %-14s %8.2f%% %8.2f%% %8.2f%% %8.2f%% %4d/%d" % (
            label, summary[label]["median"], summary[label]["mean"],
            summary[label]["worst"], summary[label]["best"],
            summary[label]["positive_folds"], summary[label]["folds"]))

    print()
    print("=== the per-fold detail (return / drawdown) ===")
    print("  %-8s %-7s %-16s %-16s %-16s %-16s" % (
        "fold", "univ", "MOMENTUM BEST", "REVERSAL", "DEFAULTS", "BUY & HOLD"))
    for i, (name, vs, ve) in enumerate(FOLDS):
        cells = []
        for cname in ("MOMENTUM BEST", "REVERSAL", "DEFAULTS", "BUY & HOLD"):
            m = results[cname][i]
            cells.append("%+6.2f%%/%5.1f%%" % (
                float(m.get("totalReturnPercent", 0)),
                abs(float(m.get("maxDrawdownPercent", 0)))))
        print("  %-8s %-7d %-16s %-16s %-16s %-16s" % (
            name, universe_sizes[name], cells[0], cells[1], cells[2], cells[3]))

    OUT.write_text(json.dumps({
        "folds": [{"name": n, "test": [vs, ve], "universe": universe_sizes[n]}
                  for n, vs, ve in FOLDS],
        "summary": summary,
        "per_fold": results,
    }, ensure_ascii=False, indent=2, default=str))
    print()
    print("  wrote %s" % OUT)


if __name__ == "__main__":
    main()
