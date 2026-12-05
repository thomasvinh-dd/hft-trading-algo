"""Tests for the walk-forward window on the momentum backtest.

2026-12-02. The strategy's headline number (+236.95%) was produced on
2026-08-22 against a 645-symbol, 2019-2026 dataset. The price source
has since changed (vietnamfinance.vn -> DNSE OpenAPI) and the symbol
universe tripled, so that number is not reproducible.

To re-calibrate against the CURRENT data we need to evaluate the
strategy on a chosen window — with the indicators warmed up on the
history before it, and with no trade dated outside it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vietnam_algo.libs.config import StrategyConfig


class TestMomentumWindow:
    """``run_momentum_rotation`` accepts a trading window."""

    def _run(self, **kwargs):
        import vietnam_algo.libs.backtest as bt

        return bt.run_momentum_rotation(
            data_dir=Path("vietnam_algo/data"),
            config=StrategyConfig(**kwargs),
            **kwargs.pop("_window", {}),
        )

    def test_the_signature_accepts_a_window(self) -> None:
        import inspect

        import vietnam_algo.libs.backtest as bt

        params = inspect.signature(bt.run_momentum_rotation).parameters
        assert "start_date" in params
        assert "end_date" in params

    def test_a_windowed_run_keeps_every_trade_inside_the_window(self) -> None:
        """The point of the window: no trade may fall outside it.

        A trade's ``date`` is its FILL date, and a signal fills on the
        next trading day, so the window bounds apply to the fill date.
        """
        import vietnam_algo.libs.backtest as bt

        start, end = "2024-01-01", "2024-12-31"
        result = bt.run_momentum_rotation(
            data_dir=Path("vietnam_algo/data"),
            config=StrategyConfig(),
            start_date=start, end_date=end,
        )
        dates = [t["date"] for t in result.trades]
        assert dates, "the window must still produce trades"
        assert all(start <= d <= end for d in dates), [
            d for d in dates if not (start <= d <= end)
        ]

    def test_the_equity_curve_stays_inside_the_window(self) -> None:
        """The equity curve may start one bar EARLY, but not later.

        A signal fills on the next trading day, so the bar BEFORE the
        window is visited (its signal fills on the window's first
        day). That bar contributes an equity point, so the curve can
        start one bar early — but it must not start after the window,
        and it must not run past the end.
        """
        import vietnam_algo.libs.backtest as bt
        from vietnam_algo.libs.backtest import sorted_trading_dates

        start, end = "2024-01-01", "2024-12-31"
        result = bt.run_momentum_rotation(
            data_dir=Path("vietnam_algo/data"),
            config=StrategyConfig(),
            start_date=start, end_date=end,
        )
        bars = [p["date"] for p in result.equityCurve]
        assert bars
        assert bars[-1] <= end, bars[-3:]
        # The curve may start at most one trading bar before ``start``.
        # NOTE: ``start`` itself may not be a trading day (2024-01-01 is
        # a holiday), so the bound is the last trading day on or before
        # ``start`` minus one bar.
        ctx = bt.initialize_backtest_context(
            Path("vietnam_algo/data"), "liquid_stocks", StrategyConfig())
        dates = sorted_trading_dates(ctx.priceTable)
        eligible = [d for d in dates if d <= start]
        assert eligible, start
        earliest_allowed = eligible[-2] if len(eligible) >= 2 else eligible[-1]
        assert bars[0] >= earliest_allowed, (bars[0], earliest_allowed)

    def test_the_window_is_not_a_trivial_slice_of_the_full_run(self) -> None:
        """A windowed run starts with an EMPTY book.

        If the window merely sliced the full run's trades, the earlier
        window's positions would leak in and the walk-forward would be
        meaningless. The tell is the cash: the full run's cash carries
        the value of everything it bought before the window, so the
        windowed run's cash must start near the initial cash.
        """
        import vietnam_algo.libs.backtest as bt

        result = bt.run_momentum_rotation(
            data_dir=Path("vietnam_algo/data"),
            config=StrategyConfig(),
            start_date="2024-01-01", end_date="2024-12-31",
        )
        initial = result.metrics.get("initialCash", 1_000_000_000)
        first = result.equityCurve[0]
        # Cash can only have DECREASED from the initial cash (fees and
        # buys); it must never be higher, which is what a leaked-in
        # book from an earlier window would look like.
        assert first["cash"] <= initial + 1, first
        # And the equity must start at the initial cash plus whatever
        # the first day's trades did — not at the full run's value.
        assert first["equity"] < initial * 1.05, first


class TestWindowIsolation:
    """Two windows must not contaminate each other."""

    def test_two_windows_produce_independent_results(self) -> None:
        import vietnam_algo.libs.backtest as bt

        a = bt.run_momentum_rotation(
            data_dir=Path("vietnam_algo/data"),
            config=StrategyConfig(),
            start_date="2024-01-01", end_date="2024-12-31",
        )
        b = bt.run_momentum_rotation(
            data_dir=Path("vietnam_algo/data"),
            config=StrategyConfig(),
            start_date="2025-01-01", end_date="2025-12-31",
        )
        a_dates = {t["date"] for t in a.trades}
        b_dates = {t["date"] for t in b.trades}
        assert not (a_dates & b_dates), (
            "the two windows must not share trade dates"
        )
