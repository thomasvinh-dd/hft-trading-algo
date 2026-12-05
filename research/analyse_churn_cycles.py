"""Measure the REGIME CHURN precisely: exit -> re-entry cycles.

The earlier measurement (in ``analyse_regime_churn.py``) paired each BUY
with the next SELL of the same symbol FIFO, which produced a nonsense
"median hold = 1 day" because overlapping positions interleave.

The churn that actually hurts is a CYCLE: the strategy sells a symbol
and buys it back within a few days, paying fees and slippage twice
for no thesis change. That is what ``market_bear_exit`` causes when the
regime classifier flips.

This script measures CYCLES per symbol:
    exit on day X -> re-entry on day Y, with 0 < Y - X <= window

Run:  python3 research/analyse_churn_cycles.py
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


def main() -> int:
    from vietnam_algo.libs.backtest import run_momentum_rotation

    data_dir = REPO_ROOT / "vietnam_algo/data"
    env_path = REPO_ROOT / "vietnam_algo/env/.env.vietnam-algo-best-ca-fixed-delay6"
    cfg = config_from_env_file(env_path)

    result = run_momentum_rotation(data_dir, "liquid_stocks", cfg)
    trades = result.trades

    dates = sorted({str(_get(t, "date", "")) for t in trades})
    index_of = {d: i for i, d in enumerate(dates)}

    # Per symbol: the sequence of BUY/SELL events.
    events: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for trade in trades:
        side = str(_get(trade, "side", "")).upper()
        events[str(_get(trade, "symbol", ""))].append(
            (str(_get(trade, "date", "")), side, str(_get(trade, "reason", "")))
        )

    print("=== EXIT -> RE-ENTRY CYCLES (same symbol, within N trading days) ===")
    print(f"{'window':>8} {'cycles':>8} {'of trades':>10} {'symbols':>8}")
    for window in (3, 5, 10, 20, 40):
        cycles = 0
        symbols = set()
        for symbol, seq in events.items():
            last_exit: str | None = None
            for date, side, _reason in seq:
                if side == "SELL":
                    last_exit = date
                elif side == "BUY" and last_exit is not None:
                    gap = index_of[date] - index_of[last_exit]
                    if 0 < gap <= window:
                        cycles += 1
                        symbols.add(symbol)
                        last_exit = None
        print(f"{window:>8} {cycles:>8} {cycles / len(trades) * 100:>9.0f}% {len(symbols):>8}")

    # Which exit reason precedes a re-entry?
    print("\n=== WHICH EXIT REASON PRECEDES A RE-ENTRY (within 10 days)? ===")
    reasons = Counter()
    for symbol, seq in events.items():
        last_exit: str | None = None
        last_reason = ""
        for date, side, reason in seq:
            if side == "SELL":
                last_exit = date
                last_reason = reason
            elif side == "BUY" and last_exit is not None:
                gap = index_of[date] - index_of[last_exit]
                if 0 < gap <= 10:
                    reasons[last_reason] += 1
                last_exit = None
    for reason, count in reasons.most_common(10):
        print(f"  {count:5}  {reason}")

    # The cost of churn: how much do the round trips cost?
    print("\n=== CHURN COST (round-trip fee + slippage on a re-entry within 10d) ===")
    total_fee = sum(float(_get(t, "fee", 0.0)) for t in trades)
    churn_fee = 0.0
    churn_count = 0
    for symbol, seq in events.items():
        last_exit: str | None = None
        for date, side, _reason in seq:
            if side == "SELL":
                last_exit = date
            elif side == "BUY" and last_exit is not None:
                gap = index_of[date] - index_of[last_exit]
                if 0 < gap <= 10:
                    churn_count += 1
                last_exit = None
    for trade in trades:
        pass
    # Fee on the BUY side of each churn cycle.
    by_symbol = defaultdict(list)
    for trade in trades:
        side = str(_get(trade, "side", "")).upper()
        if side == "BUY":
            by_symbol[str(_get(trade, "symbol", ""))].append((str(_get(trade, "date", "")), float(_get(trade, "fee", 0.0))))
    for symbol, seq in events.items():
        last_exit: str | None = None
        for date, side, _reason in seq:
            if side == "SELL":
                last_exit = date
            elif side == "BUY" and last_exit is not None:
                gap = index_of[date] - index_of[last_exit]
                if 0 < gap <= 10:
                    for buy_date, fee in by_symbol[symbol]:
                        if buy_date == date:
                            churn_fee += fee
                last_exit = None
    print(f"  churn cycles      : {churn_count}")
    print(f"  churn entry fees  : {churn_fee:,.0f} VND")
    print(f"  total fees        : {total_fee:,.0f} VND")
    print(f"  churn share of fees: {churn_fee / total_fee * 100:.0f}%")

    print("\n=== 2022: cycles and the bear-exit contribution ===")
    for symbol, seq in events.items():
        pass
    cycles_2022 = 0
    bear_cycles_2022 = 0
    for symbol, seq in events.items():
        last_exit: str | None = None
        last_reason = ""
        for date, side, reason in seq:
            if side == "SELL":
                last_exit = date
                last_reason = reason
            elif side == "BUY" and last_exit is not None:
                gap = index_of[date] - index_of[last_exit]
                if 0 < gap <= 10 and date[:4] == "2022":
                    cycles_2022 += 1
                    if "bear" in last_reason:
                        bear_cycles_2022 += 1
                last_exit = None
    print(f"  churn cycles in 2022      : {cycles_2022}")
    print(f"  of which after a bear exit: {bear_cycles_2022}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
