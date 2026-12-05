"""Diagnose WHY the momentum strategy underperforms buy & hold.

What we know
------------
The walk-forward numbers say the strategy makes +5.28% CAGR, but the
equal-weighted market made +38% over the same years, so the strategy
loses ~36%/yr to a plain buy & hold.

A long-only strategy cannot "lose to" a buy & hold by being wrong about
direction if it is fully invested - it can only lose by:
  (a) holding CASH during rallies, or
  (b) selecting the wrong names.

This script measures (a) directly: the strategy's ACTUAL average
exposure (positions value / equity) per year, next to the market's.

It also decomposes the gap into:
  * cash drag  (market return x (1 - average exposure))
  * selection  (strategy return - what a fully-invested portfolio would
    have returned on the same names)

Usage
-----

    python3 research/diagnose_underperformance.py
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.walk_forward_momentum import config_from_env_file  # noqa: E402


def main() -> int:
    from vietnam_algo.libs.backtest import (
        initialize_backtest_context,
        market_regime,
        precompute_market_proxy,
        run_momentum_rotation,
        sorted_trading_dates,
    )

    data_dir = REPO_ROOT / "vietnam_algo/data"
    env_path = REPO_ROOT / "vietnam_algo/env/.env.vietnam-algo-best-ca-fixed-delay6"
    cfg = config_from_env_file(env_path)

    ctx = initialize_backtest_context(data_dir, "liquid_stocks", cfg)
    price_table = ctx.priceTable
    dates = sorted_trading_dates(price_table)
    proxy = precompute_market_proxy(price_table, dates)

    print("=== REGIME MIX + MARKET ===")
    market_by_year: dict[str, float] = {}
    for year in ("2020", "2021", "2022", "2023", "2024", "2025"):
        year_dates = [d for d in dates if d[:4] == year]
        if len(year_dates) < 2:
            continue
        si, ei = dates.index(year_dates[0]), dates.index(year_dates[-1])
        market_by_year[year] = (proxy[ei] / proxy[si] - 1.0) * 100.0 if proxy[si] > 0 else 0.0

    print("=== RUNNING THE BACKTEST (a few minutes) ===")
    result = run_momentum_rotation(data_dir, "liquid_stocks", cfg)
    curve = result.equityCurve

    print("\n=== ACTUAL EXPOSURE PER YEAR (positions value / equity) ===")
    print(f"{'year':6} {'avgExp':>8} {'maxExp':>8} {'minExp':>8} {'daysIn':>7} {'market':>9}")
    exposure_by_year: dict[str, float] = {}
    for year in ("2020", "2021", "2022", "2023", "2024", "2025"):
        points = [p for p in curve if str(p.get("date", ""))[:4] == year]
        if not points:
            continue
        exposures = []
        for p in points:
            equity = float(p.get("equity", 0.0))
            positions_value = float(p.get("positionsValue", 0.0))
            if equity > 0:
                exposures.append(positions_value / equity)
        if not exposures:
            continue
        exposure_by_year[year] = sum(exposures) / len(exposures)
        print(
            f"{year:6} {exposure_by_year[year] * 100:>7.1f}% "
            f"{max(exposures) * 100:>7.1f}% {min(exposures) * 100:>7.1f}% "
            f"{len(points):>7} {market_by_year.get(year, 0.0):>+8.2f}%"
        )

    print("\n=== DECOMPOSITION: cash drag vs selection ===")
    print(f"{'year':6} {'strategy':>10} {'market':>9} {'avgExp':>8} "
          f"{'cashDrag':>10} {'selection':>10}")
    total_cash = 0.0
    total_sel = 0.0
    for year in ("2020", "2021", "2022", "2023", "2024", "2025"):
        points = [p for p in curve if str(p.get("date", ""))[:4] == year]
        if not points or year not in exposure_by_year:
            continue
        start_equity = float(points[0].get("equity", 0.0))
        end_equity = float(points[-1].get("equity", 0.0))
        strategy_ret = (end_equity / start_equity - 1.0) * 100.0 if start_equity > 0 else 0.0
        market = market_by_year.get(year, 0.0)
        avg_exp = exposure_by_year[year]
        # What the strategy WOULD have made with the same average
        # exposure but the market's return.
        levered_market = market * avg_exp
        cash_drag = levered_market - strategy_ret
        # And what a fully-invested portfolio on the SAME names would
        # have made (approximated by the strategy's own return scaled
        # up by its exposure).
        fully_invested = strategy_ret / avg_exp if avg_exp > 0 else 0.0
        selection = fully_invested - market
        total_cash += cash_drag
        total_sel += selection
        print(
            f"{year:6} {strategy_ret:>+9.2f}% {market:>+8.2f}% {avg_exp * 100:>7.1f}% "
            f"{cash_drag:>+9.2f}% {selection:>+9.2f}%"
        )
    n = len(exposure_by_year)
    if n:
        print()
        print(f"mean cash drag  : {total_cash / n:+.2f}%/yr")
        print(f"mean selection  : {total_sel / n:+.2f}%/yr")
        print()
        print("=> a NEGATIVE cash drag means the strategy's exposure was")
        print("   ADDING return vs the market (it was invested when the")
        print("   market rose). A POSITIVE cash drag means it was in cash")
        print("   during rallies.")
        print("=> a NEGATIVE selection means the names it picked did WORSE")
        print("   than the market on average - the momentum signal itself")
        print("   has no edge on this data.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
