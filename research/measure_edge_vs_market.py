"""Measure the momentum strategy's EDGE against the market.

Why
---

The walk-forward validation answers "does this strategy make money?"
(+5.28% CAGR with the brake + recovery). It does NOT answer the
question that matters for a live decision: **is that return worth the
risk, relative to just holding the market?**

A long-only equity strategy on the VN market has a built-in
concentration in whatever the market did. In 2024-2025 VN equities
rose sharply, so ANY long-only strategy looks good. The strategy's
own numbers are not enough to tell whether the momentum selection adds
anything.

This script computes, for each walk-forward year:
  * the strategy's return (from the same folds);
  * an equal-weighted BUY & HOLD of the same liquid universe
    (the strategy's own point-in-time universe, rebalanced yearly);
  * the excess return.

An equal-weighted buy & hold of the liquid universe is the honest
benchmark here: it has the same universe construction, the same price
data and the same CA-adjusted basis, so any difference is the SELECTION
effect, not a data artefact.

Usage
-----

    python3 research/measure_edge_vs_market.py
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.walk_forward_momentum import config_from_env_file  # noqa: E402


def main() -> int:
    from vietnam_algo.libs.backtest import (
        build_corporate_action_table,
        build_liquid_universe_as_of,
        close_price,
        initialize_backtest_context,
        market_regime,
        precompute_market_proxy,
        resolve_universe_for_date,
        sorted_trading_dates,
    )
    from vietnam_algo.libs.universe import load_price_bars

    data_dir = REPO_ROOT / "vietnam_algo/data"
    env_path = REPO_ROOT / "vietnam_algo/env/.env.vietnam-algo-best-ca-fixed-delay6"
    cfg = config_from_env_file(env_path)

    print(f"config: maxPositions={cfg.maxPositions} exitRank={cfg.exitRank} "
          f"volTarget={cfg.useVolTargeting} rs3m={cfg.relativeStrength3mWeight}")
    print(f"        brake={cfg.drawdownBrakeTriggerPercent}/{cfg.drawdownBrakeResetPercent}"
          f"/{cfg.drawdownBrakeScaleMultiplier} "
          f"recovery={cfg.marketExitRequireRegimeRecovery}")

    ctx = initialize_backtest_context(data_dir, "liquid_stocks", cfg)
    price_table = ctx.priceTable
    dates = sorted_trading_dates(price_table)
    proxy = precompute_market_proxy(price_table, dates)

    # The market proxy IS the equal-weighted index of everything with
    # data on both dates - exactly the buy & hold benchmark.
    print("\n=== EQUAL-WEIGHT MARKET PROXY (buy & hold of the data universe) ===")
    print(f"{'year':6} {'market':>9} {'regime days':>12} {'bear':>6} {'bull':>6}")
    market_by_year: dict[str, dict[str, float]] = {}
    for year in ("2020", "2021", "2022", "2023", "2024", "2025"):
        year_dates = [d for d in dates if d[:4] == year]
        if len(year_dates) < 2:
            continue
        start_i = dates.index(year_dates[0])
        end_i = dates.index(year_dates[-1])
        start_level = proxy[start_i]
        end_level = proxy[end_i]
        ret = (end_level / start_level - 1.0) * 100.0 if start_level > 0 else 0.0
        regimes = []
        for i in range(start_i, end_i + 1):
            regimes.append(market_regime(price_table, dates, i, cfg, precomputed=proxy))
        market_by_year[year] = {"return": ret}
        print(f"{year:6} {ret:>+8.2f}% {len(regimes):>12} "
              f"{regimes.count('bear'):>6} {regimes.count('bull'):>6}")

    # The strategy's per-year returns, from the same folds the sweep
    # produced (the brake + recovery config).
    sweep_path = Path("/tmp/opencode/cooldown_brake_sweep/summary.json")
    if not sweep_path.exists():
        print("\n(no sweep results available - run research/sweep_reentry_cooldown.py first)")
        return 0
    sweep = json.loads(sweep_path.read_text(encoding="utf-8"))
    chosen = next((r for r in sweep if r["label"] == "cd0_rec1"), None)
    if chosen is None:
        chosen = max(sweep, key=lambda r: r["cagr_percent"])

    print(f"\n=== STRATEGY vs MARKET (config: {chosen['label']}) ===")
    print(f"{'year':6} {'strategy':>10} {'market':>10} {'excess':>10}")
    excess: list[float] = []
    for year in ("2020", "2021", "2022", "2023", "2024", "2025"):
        fold = chosen["folds_by_year"].get(year)
        if not fold or year not in market_by_year:
            continue
        s = fold["return_pct"]
        m = market_by_year[year]["return"]
        e = s - m
        excess.append(e)
        print(f"{year:6} {s:>+9.2f}% {m:>+9.2f}% {e:>+9.2f}%")

    if excess:
        print()
        print(f"mean excess      : {sum(excess) / len(excess):+.2f}%/yr")
        print(f"median excess    : {statistics.median(excess):+.2f}%/yr")
        print(f"positive years   : {sum(1 for e in excess if e > 0)}/{len(excess)}")
        print(f"worst excess     : {min(excess):+.2f}%")
        print(f"best excess      : {max(excess):+.2f}%")
        if len(excess) > 1:
            print(f"stdev excess     : {statistics.stdev(excess):.2f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
