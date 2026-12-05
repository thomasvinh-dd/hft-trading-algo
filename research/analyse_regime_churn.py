"""Measure the regime-churn problem in the momentum strategy.

Run:  python3 research/analyse_regime_churn.py
"""
from __future__ import annotations

import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.walk_forward_momentum import config_from_env_file  # noqa: E402


def _get(trade, key, default=""):
    if isinstance(trade, dict):
        return trade.get(key, default)
    return getattr(trade, key, default)


def _side(trade):
    return str(_get(trade, "side", "")).upper()


def _reason(trade):
    return str(_get(trade, "reason", ""))


def _symbol(trade):
    return str(_get(trade, "symbol", ""))


def _date(trade):
    return str(_get(trade, "date", ""))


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

    # --- regime timeline -------------------------------------------------
    ctx = initialize_backtest_context(data_dir, "liquid_stocks", cfg)
    price_table = ctx.priceTable
    dates = sorted_trading_dates(price_table)
    proxy = precompute_market_proxy(price_table, dates)

    regimes: list[tuple[str, str]] = []
    for index, date in enumerate(dates):
        if index < 250:
            continue
        regimes.append((date, market_regime(price_table, dates, index, cfg, precomputed=proxy)))

    print("=== REGIME MIX PER YEAR ===")
    print(f"{'year':6} {'flips':>6} {'bear':>6} {'neutral':>8} {'bull':>6} {'days':>6}")
    for year in ("2020", "2021", "2022", "2023", "2024", "2025"):
        sub = [r for d, r in regimes if d[:4] == year]
        if not sub:
            continue
        flips = sum(1 for a, b in zip(sub, sub[1:]) if a != b)
        counts = Counter(sub)
        print(
            f"{year:6} {flips:>6} {counts['bear']:>6} {counts['neutral']:>8} "
            f"{counts['bull']:>6} {len(sub):>6}"
        )

    # --- trade cycle -----------------------------------------------------
    print("\n=== RUNNING THE BACKTEST (this takes a few minutes) ===")
    result = run_momentum_rotation(data_dir, "liquid_stocks", cfg)
    trades = result.trades
    print(f"total trades: {len(trades)}")

    exits = [t for t in trades if _side(t) == "SELL"]
    print("\n=== EXIT REASONS (all years) ===")
    for reason, count in Counter(_reason(t) for t in exits).most_common(10):
        print(f"  {count:5}  {reason}")

    all_dates = sorted({_date(t) for t in trades})
    index_of = {d: i for i, d in enumerate(all_dates)}

    buys: dict[str, list[str]] = defaultdict(list)
    holds: list[tuple[int, str, str, str]] = []
    for trade in trades:
        if _side(trade) == "BUY":
            buys[_symbol(trade)].append(_date(trade))
        elif buys[_symbol(trade)]:
            entry = buys[_symbol(trade)].pop(0)
            holds.append((index_of[_date(trade)] - index_of[entry], _symbol(trade), entry, _date(trade)))

    print(f"\n=== HOLDING PERIODS ({len(holds)} closed trades) ===")
    for limit in (5, 10, 20, 40, 60):
        count = sum(1 for h in holds if h[0] <= limit)
        print(f"  held <= {limit:3} trading days: {count:5} ({count / len(holds) * 100:.0f}%)")

    print("\n=== PER-YEAR DETAIL ===")
    print(f"{'year':6} {'trades':>7} {'bearExit':>9} {'medHold':>8} {'<=10d':>6}")
    for year in ("2020", "2021", "2022", "2023", "2024", "2025"):
        year_trades = [t for t in trades if _date(t)[:4] == year]
        year_exits = [t for t in year_trades if _side(t) == "SELL"]
        bear_exits = [t for t in year_exits if "bear" in _reason(t)]
        year_holds = [h[0] for h in holds if h[3][:4] == year]
        short = sum(1 for h in year_holds if h <= 10)
        median = sorted(year_holds)[len(year_holds) // 2] if year_holds else 0
        print(
            f"{year:6} {len(year_trades):>7} {len(bear_exits):>9} {median:>8} "
            f"{short:>6}"
        )

    print("\n=== 2022 EXIT REASONS ===")
    for reason, count in Counter(_reason(t) for t in exits if _date(t)[:4] == "2022").most_common(8):
        print(f"  {count:5}  {reason}")

    print("\n=== CHURN PAIRS: an exit immediately followed by a re-entry ===")
    # A churn cycle is: sell on day X, buy the same symbol again within
    # a short window.
    by_symbol_sells = defaultdict(list)
    for trade in trades:
        if _side(trade) == "SELL":
            by_symbol_sells[_symbol(trade)].append(_date(trade))
    churn = 0
    for trade in trades:
        if _side(trade) != "BUY":
            continue
        for sell_date in by_symbol_sells[_symbol(trade)]:
            gap = index_of[_date(trade)] - index_of[sell_date]
            if 0 < gap <= 10:
                churn += 1
                break
    print(f"  re-entries within 10 trading days of an exit: {churn}")
    print(f"  as a share of all {len(trades)} trades: {churn / len(trades) * 100:.0f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
