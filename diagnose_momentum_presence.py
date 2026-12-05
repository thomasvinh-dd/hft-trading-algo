"""Does MOMENTUM WORK AT ALL in this market?

The strategy's own signal showed no forward excess. But that is one
formulation (a weighted blend with a volatility penalty and trend
terms). The question the operator asked is about the APPROACH.

This tests the textbook versions directly on the same data:

  A. plain 12-1 momentum: rank by the trailing 12-month return
     skipping the most recent month;
  B. plain 6-month momentum: rank by the trailing 6-month return;
  C. the strategy's own score.

For each we report the forward excess return of the TOP decile vs the
UNIVERSE at 1, 3, 6 and 12 months — the standard test for whether a
momentum signal predicts relative performance.

If (A) and (B) also show no excess, then momentum is not present in
this market and no reformulation of it will help. If they DO show
excess, the problem is the strategy's specific score, and the fix is
to use a textbook momentum signal instead.
"""
from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from vietnam_algo.libs.backtest import (
    initialize_backtest_context,
    resolve_universe_for_date,
    sorted_trading_dates,
)
from vietnam_algo.libs.config import StrategyConfig
from vietnam_algo.libs.strategy_configs import get_strategy_config

DATA = Path("vietnam_algo/data")
cfg = get_strategy_config("momentum_best")

ctx = initialize_backtest_context(DATA, "liquid_stocks", cfg)
price_table = ctx.priceTable
dates = sorted_trading_dates(price_table)

FWD = [63, 126, 252, 378]


def trailing_return(symbol, index, lookback, skip=0):
    """Trailing return over ``lookback`` bars ending ``skip`` bars ago."""
    rows = price_table.get(symbol) or {}
    end = index - skip
    if end < lookback:
        return None
    dates_slice = dates[end - lookback + 1: end + 1]
    p0 = None
    for d in dates_slice:
        bar = rows.get(d)
        if bar:
            p0 = bar.close
            break
    if p0 is None:
        return None
    bar = rows.get(dates[end])
    if not bar or bar.close <= 0:
        return None
    return bar.close / p0 - 1.0


def forward_return(symbol, index, h):
    rows = price_table.get(symbol) or {}
    j = index + h
    if j >= len(dates):
        return None
    p0 = rows.get(dates[index])
    p1 = rows.get(dates[j])
    if not p0 or not p1 or p0.close <= 0:
        return None
    return p1.close / p0.close - 1.0


SIGNALS = {
    "A. plain 12-1 momentum (252d, skip 21d)":
        lambda s, i: trailing_return(s, i, 252, skip=21),
    "B. plain 6-month momentum (126d)":
        lambda s, i: trailing_return(s, i, 126, skip=0),
    "C. plain 3-month momentum (63d)":
        lambda s, i: trailing_return(s, i, 63, skip=0),
    "D. the strategy's own score":
        None,   # filled in below
}

from vietnam_algo.libs.backtest import precompute_market_proxy
from vietnam_algo.libs.strategy_math import rank_symbols

market_proxy = precompute_market_proxy(price_table, dates)


def own_score(symbol, index, universe):
    ranked = rank_symbols(price_table, dates, index, cfg,
                          universe=universe, market_levels=market_proxy[: index + 1])
    for sym, score in ranked:
        if sym == symbol:
            return score
    return None


print("=== does momentum predict relative performance? ===")
print("    top-decile excess return vs the universe, by horizon")
print()

for label, fn in SIGNALS.items():
    excess: dict[int, list[float]] = {h: [] for h in FWD}
    top_rets: dict[int, list[float]] = {h: [] for h in FWD}
    uni_rets: dict[int, list[float]] = {h: [] for h in FWD}
    n_samples = 0

    for index in range(0, len(dates) - max(FWD), 7):
        date = dates[index]
        universe = set(resolve_universe_for_date(
            date, ctx.candidatePriceTable, ctx.metadataBySymbol,
            cfg.universe, cfg.usePointInTimeUniverse, ctx.universeCache,
            fallback_symbols=ctx.fallbackUniverse))
        if len(universe) < 40:
            continue

        if fn is None:
            ranked = rank_symbols(price_table, dates, index, cfg,
                                  universe=universe,
                                  market_levels=market_proxy[: index + 1])
            scores = {s: sc for s, sc in ranked}
            scored = [(s, scores[s]) for s in universe if s in scores]
            scored.sort(key=lambda t: -t[1])
        else:
            scored = [(s, fn(s, index)) for s in universe]
            scored = [(s, v) for s, v in scored if v is not None]
            scored.sort(key=lambda t: -t[1])
        if len(scored) < 20:
            continue

        n_samples += 1
        decile = max(1, len(scored) // 10)
        top = [s for s, _ in scored[:decile]]

        for h in FWD:
            t_vals = [v for v in (forward_return(s, index, h) for s in top) if v is not None]
            u_vals = [v for v in (forward_return(s, index, h) for s, _ in scored) if v is not None]
            if not t_vals or not u_vals:
                continue
            tm, um = statistics.mean(t_vals), statistics.mean(u_vals)
            top_rets[h].append(tm)
            uni_rets[h].append(um)
            excess[h].append(tm - um)

    print("  %s" % label)
    print("     samples: %d" % n_samples)
    for h in FWD:
        if not excess[h]:
            continue
        ex = statistics.mean(excess[h]) * 100
        pos = sum(1 for e in excess[h] if e > 0)
        print("     %3dd forward: top-decile %+6.2f%%  universe %+6.2f%%  "
              "EXCESS %+6.2f%%   (positive in %d/%d periods)"
              % (h, statistics.mean(top_rets[h]) * 100,
                 statistics.mean(uni_rets[h]) * 100, ex, pos, len(excess[h])))
    print()
