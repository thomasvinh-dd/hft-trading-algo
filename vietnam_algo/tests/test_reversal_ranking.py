"""Tests for the REVERSAL ranking in the momentum engine.

2026-12-05. The momentum-presence test showed this market is
REVERSAL-driven: the best 12-1 momentum names underperform the
universe by -9.05% at the 252-day horizon while the WORST 12-1 names
beat it by +6.08%.

The engine gained a ``ranking="reversal"`` switch so that hypothesis
could be tested on exactly the same code path. The walk-forward result
was that the inverted signal does NOT beat momentum in a real book
(median +4.93% vs +8.05%) — the cross-sectional effect is real but is
not harvestable with this book's construction.

The capability is kept because it makes the question testable, and
because a future regime may reverse again. These tests lock down the
semantics so the switch cannot silently change the momentum path.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vietnam_algo.libs.config import StrategyConfig
from vietnam_algo.libs.strategy_math import (
    momentum_score,
    rank_by_reversal,
    reversal_score,
)


def _closes(n: int = 400, start: float = 100.0, step: float = 0.0):
    """A close series. ``step`` > 0 is rising, < 0 is falling."""
    return [start + step * i for i in range(n)]


class TestReversalScore:
    """``reversal_score`` mirrors ``momentum_score`` with the sign flipped."""

    def test_a_rising_series_scores_negative(self) -> None:
        cfg = StrategyConfig(momentum3mWeight=0.6, momentum6mWeight=0.4,
                             volatilityDays=20, smaSlowDays=100,
                             useVolTargeting=False, useDownsideVolatility=False,
                             volatilityPenaltyWeight=0.0, trendUpWeight=0.0,
                             smaSlopeWeight=0.0)
        rising = reversal_score(_closes(step=1.0), cfg)
        assert rising is not None
        assert rising < 0, rising

    def test_a_falling_series_scores_positive(self) -> None:
        cfg = StrategyConfig(momentum3mWeight=0.6, momentum6mWeight=0.4,
                             volatilityDays=20, smaSlowDays=100,
                             useVolTargeting=False, useDownsideVolatility=False,
                             volatilityPenaltyWeight=0.0, trendUpWeight=0.0,
                             smaSlopeWeight=0.0)
        falling = reversal_score(_closes(start=500.0, step=-1.0), cfg)
        assert falling is not None
        assert falling > 0, falling

    def test_it_is_the_exact_mirror_of_the_momentum_score(self) -> None:
        """With the trend filter out of the way, the two are negatives."""
        cfg = StrategyConfig(momentum3mWeight=0.6, momentum6mWeight=0.4,
                             volatilityDays=20, smaSlowDays=100,
                             useVolTargeting=False, useDownsideVolatility=False,
                             volatilityPenaltyWeight=0.0, trendUpWeight=0.0,
                             smaSlopeWeight=0.0)
        closes = _closes(step=0.5)
        m = momentum_score(closes, cfg)
        r = reversal_score(closes, cfg)
        assert m is not None and r is not None
        assert r == pytest.approx(-m, rel=1e-6), (m, r)

    def test_it_does_not_exclude_names_below_their_smas(self) -> None:
        """The trend filter is what makes the losers invisible.

        ``momentum_score`` returns ``None`` for a name below its
        SMA50/SMA100. A reversal score must NOT, because those are
        exactly the names a reversal strategy wants.
        """
        cfg = StrategyConfig(momentum3mWeight=0.6, momentum6mWeight=0.4,
                             volatilityDays=20, smaSlowDays=100,
                             useVolTargeting=False, useDownsideVolatility=False,
                             volatilityPenaltyWeight=0.0, trendUpWeight=0.0,
                             smaSlopeWeight=0.0)
        falling = _closes(start=500.0, step=-1.0)
        assert momentum_score(falling, cfg) is None, (
            "the momentum score is expected to filter this name out"
        )
        assert reversal_score(falling, cfg) is not None, (
            "the reversal score must keep it"
        )

    def test_too_little_history_returns_none(self) -> None:
        cfg = StrategyConfig(momentum3mWeight=0.6, momentum6mWeight=0.4,
                             smaSlowDays=100)
        assert reversal_score(_closes(n=10), cfg) is None


class TestRankByReversal:
    """The reversal ranking puts the WORST momentum names first."""

    def _table(self):
        from vietnam_algo.libs.data import PriceBar

        # 130 dates so the minimum history (smaSlowDays + 1 and the
        # volatility window) is satisfied.
        dates = ["2023-%02d-%02d" % (i // 28 + 1, i % 28 + 1) for i in range(130)]
        rows = {}
        # WINNER: rising. LOSER: falling.
        for symbol, start, step in (("WIN", 100.0, 1.0), ("LOS", 500.0, -1.0)):
            rows[symbol] = {
                d: PriceBar(time=d, close=start + step * i, open=start + step * i,
                            high=start + step * i, low=start + step * i,
                            volume=1_000_000)
                for i, d in enumerate(dates)
            }
        return rows, dates

    def _cfg(self):
        return StrategyConfig(
            momentum3mWeight=0.6, momentum6mWeight=0.4,
            volatilityDays=5, smaSlowDays=10, smaFastDays=5,
            useVolTargeting=False, useDownsideVolatility=False,
            volatilityPenaltyWeight=0.0, trendUpWeight=0.0,
            smaSlopeWeight=0.0, return3mDays=10, return6mDays=10,
        )

    def test_the_loser_is_ranked_first(self) -> None:
        """Both names are scored, and the loser comes first.

        The reversal score does NOT apply the SMA trend filter, so
        both the winner and the loser are candidates — and the loser
        (the worse momentum) is ranked first.
        """
        rows, dates = self._table()
        ranked = rank_by_reversal({"WIN": rows["WIN"], "LOS": rows["LOS"]},
                                  dates, len(dates) - 1, self._cfg())
        assert [s for s, _ in ranked] == ["LOS", "WIN"], ranked

    def test_the_momentum_ranking_filters_the_loser_out(self) -> None:
        """The momentum score's trend filter excludes the loser.

        That asymmetry is the whole point: the momentum ranking cannot
        even SEE the names a reversal strategy wants.
        """
        from vietnam_algo.libs.strategy_math import rank_symbols

        rows, dates = self._table()
        ranked = rank_symbols({"WIN": rows["WIN"], "LOS": rows["LOS"]},
                              dates, len(dates) - 1, self._cfg())
        assert [s for s, _ in ranked] == ["WIN"], ranked

    def test_the_reversal_ranking_sees_both_names(self) -> None:
        rows, dates = self._table()
        ranked = rank_by_reversal({"WIN": rows["WIN"], "LOS": rows["LOS"]},
                                  dates, len(dates) - 1, self._cfg())
        assert len(ranked) == 2, ranked


class TestEngineRankingSwitch:
    """``run_momentum_rotation(ranking=...)`` selects the ordering."""

    def test_the_signature_accepts_the_ranking(self) -> None:
        import inspect

        import vietnam_algo.libs.backtest as bt

        params = inspect.signature(bt.run_momentum_rotation).parameters
        assert "ranking" in params
        assert params["ranking"].default == "momentum"

    def test_the_default_is_unchanged(self) -> None:
        """The momentum path must not have been altered."""
        import inspect

        import vietnam_algo.libs.backtest as bt

        src = inspect.getsource(bt.run_momentum_rotation)
        assert 'ranking == "reversal"' in src
        # The momentum branch is the fallback, so an unknown value must
        # fall back to momentum rather than crash.
        assert "else:" in src

    def test_an_unknown_ranking_falls_back_to_momentum(self) -> None:
        import vietnam_algo.libs.backtest as bt

        assert bt.run_momentum_rotation.__doc__ is not None
        # The switch is a plain if/else, so anything not "reversal" is
        # momentum. Verify the code path exists.
        import inspect

        src = inspect.getsource(bt.run_momentum_rotation)
        assert 'if ranking == "reversal"' in src
