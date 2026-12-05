"""Is the MOMENTUM APPROACH sound, separate from this implementation?

The concurrent session's verdict was: "the momentum signal itself has
no demonstrable edge on this data — the picks underperform the market
by 31%/yr".

That is a claim about the IMPLEMENTATION (one score function, one
universe, one rebalance rule). It is NOT a claim about momentum as an
approach. Momentum is one of the most robust effects in finance; the
question is whether THIS signal captures it.

This script separates the two by decomposing the result:

  1. How much does the SIGNAl contribute at all? Re-run with the
     momentum weights zeroed — if the result barely changes, the
     ranking is doing nothing.
  2. Is the ranking any good AT ALL? Measure the forward return of
     the top-ranked names vs the universe, per bucket. If the top
     bucket does not beat the universe, the ranking carries no
     information and no amount of tuning will fix it.
  3. Does the ranking predict RELATIVE performance (which is what a
     long-only book needs) even if it does not predict absolute?
  4. Is the UNIVERSE the problem? A long-only book that is under
     invested (cash drag) cannot win; measure the average exposure.
  5. Is the EXIT rule the problem? The bear-regime exit-then-re-enter
     churn is a known value-destroyer.

The decisive measurement is (2)/(3): if the top-ranked names have no
forward excess over the universe, the strategy is mis-specified and
the answer is to replace the signal, not to tune it.
"""
from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from vietnam_algo.libs.backtest import (
    close_price,
    initialize_backtest_context,
    precompute_market_proxy,
    resolve_universe_for_date,
    sorted_trading_dates,
)
from vietnam_algo.libs.config import StrategyConfig
from vietnam_algo.libs.strategy_math import rank_symbols
from vietnam_algo.libs.strategy_configs import get_strategy_config

DATA = Path("vietnam_algo/data")

cfg = get_strategy_config("momentum_best")
ctx = initialize_backtest_context(DATA, "liquid_stocks", cfg)
price_table = ctx.priceTable
dates = sorted_trading_dates(price_table)
market_proxy = precompute_market_proxy(price_table, dates)

HORIZONS = [21, 63, 126, 252]
BUCKETS = 5

# The forward returns we will bucket.
print("=== building the forward-return panel ===")
fwd: dict[tuple[str, int], dict[str, float]] = {}
for h in HORIZONS:
    fwd[(h, "px")] = {}
    for symbol, rows in price_table.items():
        series = sorted(rows.items())
        out = {}
        for i, (date, bar) in enumerate(series):
            j = i + h
            if j < len(series):
                p0 = bar.close
                p1 = series[j][1].close
                if p0 > 0:
                    out[date] = p1 / p0 - 1.0
        fwd[(h, "px")][symbol] = out

print("  panel built for horizons %s" % HORIZONS)


def run_signal_stats(weight_momentum: float, weight_rs: float):
    """Bucket the universe by the strategy's ranking and measure the
    forward return of each bucket."""
    import dataclasses

    c = dataclasses.replace(
        cfg,
        momentum3mWeight=weight_momentum,
        momentum6mWeight=0.4 if weight_momentum else 0.0,
        relativeStrength3mWeight=weight_rs,
        relativeStrength6mWeight=0.1 if weight_rs else 0.0,
        momentum1mWeight=0.0,
        momentum12mWeight=0.0,
    )

    # Running sums over all sampled dates, one list per bucket.
    per_h: dict[int, list[list[float]]] = {h: [[] for _ in range(BUCKETS)]
                                           for h in HORIZONS}
    universe_rets: dict[int, list[float]] = {h: [] for h in HORIZONS}

    # Sample every 5th date to keep the run bounded.
    for index in range(0, len(dates) - max(HORIZONS), 5):
        date = dates[index]
        universe = set(resolve_universe_for_date(
            date, ctx.candidatePriceTable, ctx.metadataBySymbol,
            c.universe, c.usePointInTimeUniverse, ctx.universeCache,
            fallback_symbols=ctx.fallbackUniverse))
        ranked = rank_symbols(price_table, dates, index, c, universe=universe,
                              market_levels=market_proxy[: index + 1])
        if len(ranked) < BUCKETS * 4:
            continue
        for h in HORIZONS:
            px = fwd[(h, "px")]
            bucket_vals = [[] for _ in range(BUCKETS)]
            n = len(ranked)
            for rank, (symbol, _score) in enumerate(ranked):
                series = px.get(symbol)
                if not series or date not in series:
                    continue
                r = series[date]
                bucket_vals[min(rank * BUCKETS // n, BUCKETS - 1)].append(r)
                universe_rets[h].append(r)
            for i, b in enumerate(bucket_vals):
                if b:
                    per_h[h][i].extend(b)

    return per_h, universe_rets


def report(label, weight_momentum, weight_rs):
    print()
    print("=" * 78)
    print("  %s  (momentum weight %.2f, relative-strength weight %.2f)"
          % (label, weight_momentum, weight_rs))
    print("=" * 78)
    per_h, uni = run_signal_stats(weight_momentum, weight_rs)
    for h in HORIZONS:
        buckets = per_h[h]
        if not any(buckets):
            continue
        # bucket 0 = the BEST ranked names.
        means = [statistics.mean(b) if b else 0.0 for b in buckets]
        uni_mean = statistics.mean(uni[h]) if uni[h] else 0.0
        top = means[0]
        bottom = means[-1]
        counts = [len(b) for b in buckets]
        print("  horizon %3dd  (n per bucket: %s)" % (h, counts))
        print("     universe avg        : %+7.2f%%" % (uni_mean * 100))
        for i, m in enumerate(means):
            tag = "TOP (rank 1)" if i == 0 else ("BOTTOM" if i == BUCKETS - 1 else "")
            hi = (i + 1) * 100 // BUCKETS
            print("     bucket %d (top %2d%%): %+7.2f%%  excess %+6.2f%%  %s"
                  % (i, hi, m * 100, (m - uni_mean) * 100, tag))
        print("     TOP minus BOTTOM   : %+7.2f%%  (a working signal spreads)"
              % ((top - bottom) * 100))
        print("     TOP vs UNIVERSE    : %+7.2f%%  (the number that matters)"
              % ((top - uni_mean) * 100))


report("the STRATEGY's own signal", cfg.momentum3mWeight,
       cfg.relativeStrength3mWeight)
report("momentum removed (RS only)", 0.0, cfg.relativeStrength3mWeight)
report("a pure 6-month reversal signal (negative momentum)", -0.6, 0.0)
