"""Is the market REVERSAL-driven rather than momentum-driven here?

The textbook momentum signals had NEGATIVE forward excess in this
market. If momentum is absent, the natural question is whether the
opposite works: do the WORST-ranked names (the losers) outperform?

We reuse the momentum-presence harness but rank ASCENDING (worst
first), so the "top decile" is the set of names that looked WORST on
momentum. If that set has positive forward excess, the market is
mean-reverting and the strategy should be inverted (or overlaid with
a reversion term).

This is a much cheaper test than re-ranking with negative weights:
we rank ONCE per date and read the bottom of the ranking.
"""
from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from vietnam_algo.libs.backtest import (
    initialize_backtest_context,
    precompute_market_proxy,
    resolve_universe_for_date,
    sorted_trading_dates,
)
from vietnam_algo.libs.strategy_configs import get_strategy_config
from vietnam_algo.libs.strategy_math import rank_symbols

DATA = Path("vietnam_algo/data")
cfg = get_strategy_config("momentum_best")

ctx = initialize_backtest_context(DATA, "liquid_stocks", cfg)
price_table = ctx.priceTable
dates = sorted_trading_dates(price_table)
market_proxy = precompute_market_proxy(price_table, dates)

FWD = [63, 126, 252]


def trailing_return(symbol, index, lookback, skip=0):
    rows = price_table.get(symbol) or {}
    end = index - skip
    if end < lookback:
        return None
    p0 = None
    for d in dates[end - lookback + 1: end + 1]:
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


def test(label, ranked_pairs, n_samples_ref=None):
    """``ranked_pairs`` is [(symbol, score)] sorted BEST first."""
    excess = {h: [] for h in FWD}
    top = {h: [] for h in FWD}
    uni = {h: [] for h in FWD}
    n = 0
    for index in range(0, len(dates) - max(FWD), 7):
        date = dates[index]
        universe = set(resolve_universe_for_date(
            date, ctx.candidatePriceTable, ctx.metadataBySymbol,
            cfg.universe, cfg.usePointInTimeUniverse, ctx.universeCache,
            fallback_symbols=ctx.fallbackUniverse))
        if len(universe) < 40:
            continue
        pairs = ranked_pairs(index, universe)
        if len(pairs) < 20:
            continue
        n += 1
        decile = max(1, len(pairs) // 10)
        worst = [s for s, _ in pairs[-decile:]]
        for h in FWD:
            w = [v for v in (forward_return(s, index, h) for s in worst) if v is not None]
            u = [v for v in (forward_return(s, index, h) for s, _ in pairs) if v is not None]
            if not w or not u:
                continue
            top[h].append(statistics.mean(w))
            uni[h].append(statistics.mean(u))
            excess[h].append(statistics.mean(w) - statistics.mean(u))
    print("  %s" % label)
    print("     samples: %d" % n)
    for h in FWD:
        if not excess[h]:
            continue
        ex = statistics.mean(excess[h]) * 100
        pos = sum(1 for e in excess[h] if e > 0)
        print("     %3dd forward: WORST-decile %+6.2f%%  universe %+6.2f%%  "
              "EXCESS %+6.2f%%  (positive in %d/%d)"
              % (h, statistics.mean(top[h]) * 100, statistics.mean(uni[h]) * 100,
                 ex, pos, len(excess[h])))
    print()


def by_6m_momentum(index, universe):
    out = []
    for s in universe:
        v = trailing_return(s, index, 126, skip=0)
        if v is not None:
            out.append((s, v))
    out.sort(key=lambda t: -t[1])   # best momentum first
    return out


def by_12m_momentum(index, universe):
    out = []
    for s in universe:
        v = trailing_return(s, index, 252, skip=21)
        if v is not None:
            out.append((s, v))
    out.sort(key=lambda t: -t[1])
    return out


def by_own_score(index, universe):
    ranked = rank_symbols(price_table, dates, index, cfg, universe=universe,
                          market_levels=market_proxy[: index + 1])
    return [(s, sc) for s, sc in ranked]


print("=== is the market REVERSAL-driven? ===")
print("    (the WORST-momentum names, held forward)")
print()
test("worst of the 6-month momentum names", by_6m_momentum)
test("worst of the 12-1 momentum names", by_12m_momentum)
test("worst by the strategy's own score", by_own_score)
