"""Walk-forward: the momentum strategy with the sector-cap fix and the
drawdown brake, on the same five folds.

2026-12-05. A concurrent audit found three defects:

  1. the sector-position limit was dead code (every symbol mapped to
     "unknown", so the book could never hold more than three positions
     and ``maxPositions`` was dead code);
  2. there was no drawdown brake;
  3. the regime-exit re-entry churn destroyed value.

This re-runs the SAME five folds with the fixes in place, so the
before/after is comparable:

    BEFORE  the config the bots run (with the defects)
    AFTER   the same config with the sector cap fixed and the brake on

and compares both against buy & hold.

This is the decisive test of the concurrent session's claim that the
fixes roughly doubled the out-of-sample CAGR.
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
OUT = DATA / "backtests" / "walkforward_fixed.json"

FOLDS = [
    ("fold 1", "2020-01-01", "2021-12-31"),
    ("fold 2", "2021-01-01", "2022-12-31"),
    ("fold 3", "2022-01-01", "2023-12-31"),
    ("fold 4", "2023-01-01", "2024-12-31"),
    ("fold 5", "2024-01-01", "2026-10-28"),
]


def env_config() -> StrategyConfig:
    """The tuned config, read from the env file the way the sweep tools do.

    This is what the bots should be running: the env file resolved by
    the shared loader, with the drawdown-brake settings included.
    """
    sys.path.insert(0, str(Path.cwd()))
    from research.walk_forward_momentum import config_from_env_file

    env_path = (DATA.parent / "env" / ".env.vietnam-algo-best-ca-fixed-delay6")
    return config_from_env_file(env_path)


def universe_size(data_dir, config, start_date):
    ctx = initialize_backtest_context(data_dir, "liquid_stocks", config)
    u = resolve_universe_for_date(
        start_date, ctx.candidatePriceTable, ctx.metadataBySymbol,
        config.universe, config.usePointInTimeUniverse, ctx.universeCache,
        fallback_symbols=ctx.fallbackUniverse)
    return len(u)


def run_buy_and_hold(data_dir, config, start_date, end_date):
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
    return {"totalReturnPercent": ret, "maxDrawdownPercent": max_dd * 100,
            "tradeCount": 0}


def main():
    tuned = env_config()
    # The profile the bots run (the env command's config).
    profile = get_strategy_config("momentum_best")

    print("=== the configs ===")
    print("  PROFILE (the bots' config): maxPositions=%s maxSectorPositions=%s "
          "brake=%.0f%%" % (profile.maxPositions, profile.maxSectorPositions,
                             profile.drawdownBrakeTriggerPercent))
    print("  ENV (the tuned config)     : maxPositions=%s maxSectorPositions=%s "
          "brake=%.0f%%" % (tuned.maxPositions, tuned.maxSectorPositions,
                             tuned.drawdownBrakeTriggerPercent))
    print("  sector map active         : %s" % _sector_active())
    print()

    results = {"PROFILE (no brake)": [], "ENV (brake+fixes)": [], "BUY & HOLD": []}
    universes = {}

    for name, vs, ve in FOLDS:
        uni = universe_size(DATA, tuned, vs)
        universes[name] = uni
        print("=== %s : test %s .. %s  (universe at the start: %d) ==="
              % (name, vs, ve, uni))
        for label, cfg in (("PROFILE (no brake)", profile),
                           ("ENV (brake+fixes)", tuned)):
            t0 = time.time()
            r = bt.run_momentum_rotation(data_dir=DATA, config=cfg,
                                         start_date=vs, end_date=ve)
            m = r.metrics
            results[label].append(m)
            print("    %-19s ret=%8.2f%%  dd=%7.2f%%  trades=%-5d  (%.0fs)"
                  % (label, m.get("totalReturnPercent", 0),
                     m.get("maxDrawdownPercent", 0), m.get("tradeCount", 0),
                     time.time() - t0))
            sys.stdout.flush()
        b = run_buy_and_hold(DATA, tuned, vs, ve)
        results["BUY & HOLD"].append(b)
        print("    %-19s ret=%8.2f%%  dd=%7.2f%%  (benchmark)"
              % ("BUY & HOLD", b.get("totalReturnPercent", 0),
                 b.get("maxDrawdownPercent", 0)))
        sys.stdout.flush()
        print()

    print("=" * 84)
    print("  %-20s %9s %9s %9s %9s %8s" % (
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
        print("  %-20s %8.2f%% %8.2f%% %8.2f%% %8.2f%% %4d/%d" % (
            label, summary[label]["median"], summary[label]["mean"],
            summary[label]["worst"], summary[label]["best"],
            summary[label]["positive_folds"], summary[label]["folds"]))

    print()
    print("=== the per-fold detail (return / drawdown) ===")
    print("  %-8s %-6s %-18s %-18s %-18s" % (
        "fold", "univ", "PROFILE (no brake)", "ENV (brake+fixes)", "BUY & HOLD"))
    for i, (name, vs, ve) in enumerate(FOLDS):
        cells = []
        for cname in ("PROFILE (no brake)", "ENV (brake+fixes)", "BUY & HOLD"):
            m = results[cname][i]
            cells.append("%+7.2f%%/%5.1f%%" % (
                float(m.get("totalReturnPercent", 0)),
                abs(float(m.get("maxDrawdownPercent", 0)))))
        print("  %-8s %-6d %-18s %-18s %-18s" % (
            name, universes[name], cells[0], cells[1], cells[2]))

    OUT.write_text(json.dumps({
        "folds": [{"name": n, "test": [vs, ve], "universe": universes[n]}
                  for n, vs, ve in FOLDS],
        "summary": summary,
        "per_fold": results,
    }, ensure_ascii=False, indent=2, default=str))
    print()
    print("  wrote %s" % OUT)


def _sector_active():
    from vietnam_algo.libs.sector_map import load_sector_map

    try:
        m = load_sector_map(DATA)
        return "real sectors (%s)" % m.source if m.usable else (
            "NO sector data -> the cap is inactive")
    except Exception as exc:
        return "error: %s" % exc


if __name__ == "__main__":
    main()
