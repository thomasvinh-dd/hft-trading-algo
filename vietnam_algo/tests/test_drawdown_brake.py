"""Tests for the equity-curve drawdown brake.

Context
-------

The 2026-11-30 walk-forward validation
(``docs/2026-11-30-momentum-walk-forward.md``) showed the tuned momentum
config losing **-29.01% in 2022** and **-44.95% peak-to-trough**
out-of-sample on the DNSE data. On the live account (~22M VND) that is
a ~10M VND loss, so the drawdown - not the return - is the binding
constraint.

The brake scales the exposure cap down once the account falls below a
configured percentage of its equity high-water mark, and releases when
the drawdown recovers past a smaller reset threshold (the gap is the
hysteresis that stops it oscillating around the trigger).
"""
from __future__ import annotations

import pytest

from vietnam_algo.libs.backtest import EquityPoint, compute_exposure_cap
from vietnam_algo.libs.config import StrategyConfig
from vietnam_algo.libs.drawdown_brake import (
    DrawdownBrakeState,
    current_drawdown_percent,
    evaluate_drawdown_brake,
    peak_equity_from_curve,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def test_current_drawdown_percent_is_zero_at_the_peak() -> None:
    assert current_drawdown_percent(1000.0, 1000.0) == 0.0


def test_current_drawdown_percent_is_negative_below_the_peak() -> None:
    assert current_drawdown_percent(850.0, 1000.0) == pytest.approx(-15.0)


def test_current_drawdown_percent_without_a_peak_is_zero() -> None:
    # The very first bar has no peak yet; the brake must not fire.
    assert current_drawdown_percent(1000.0, 0.0) == 0.0
    assert current_drawdown_percent(0.0, 1000.0) == 0.0


def test_peak_equity_from_curve_accepts_dataclasses_and_dicts() -> None:
    curve = [
        EquityPoint(date="2020-01-02", equity=1000.0, cash=0.0, positionsValue=1000.0),
        EquityPoint(date="2020-01-03", equity=1200.0, cash=0.0, positionsValue=1200.0),
        EquityPoint(date="2020-01-06", equity=900.0, cash=0.0, positionsValue=900.0),
    ]
    assert peak_equity_from_curve(curve) == 1200.0
    # The live engine builds dicts.
    assert peak_equity_from_curve([{"equity": 500.0}, {"equity": 700.0}]) == 700.0
    assert peak_equity_from_curve([]) == 0.0


# ---------------------------------------------------------------------------
# the brake itself
# ---------------------------------------------------------------------------
def test_brake_is_disabled_by_default() -> None:
    """A trigger of 0 must leave the strategy untouched."""
    state = evaluate_drawdown_brake(
        equity=100.0,
        peak_equity=1000.0,
        trigger_percent=0.0,
        reset_percent=10.0,
    )
    assert state.engaged is False
    assert state.exposure_multiplier == 1.0
    assert state.should_exit is False


def test_brake_engages_at_the_trigger() -> None:
    state = evaluate_drawdown_brake(
        equity=840.0,   # -16% from the peak
        peak_equity=1000.0,
        trigger_percent=15.0,
        reset_percent=10.0,
        scale_multiplier=0.5,
    )
    assert state.engaged is True
    assert state.exposure_multiplier == 0.5
    assert state.should_exit is False
    assert "trigger" in state.reason


def test_brake_does_not_engage_just_above_the_trigger() -> None:
    state = evaluate_drawdown_brake(
        equity=860.0,   # -14%
        peak_equity=1000.0,
        trigger_percent=15.0,
        reset_percent=10.0,
    )
    assert state.engaged is False
    assert state.exposure_multiplier == 1.0


def test_brake_releases_only_past_the_reset_threshold() -> None:
    """The hysteresis: once engaged, the brake holds until the drawdown
    recovers past the SMALLER reset threshold.
    """
    # -12%: below the trigger, but above the reset threshold. The brake
    # is already engaged, so it stays engaged.
    held = evaluate_drawdown_brake(
        equity=880.0,
        peak_equity=1000.0,
        trigger_percent=15.0,
        reset_percent=10.0,
        hysteresis_active=True,
    )
    assert held.engaged is True

    # -8%: past the reset threshold -> released.
    released = evaluate_drawdown_brake(
        equity=920.0,
        peak_equity=1000.0,
        trigger_percent=15.0,
        reset_percent=10.0,
        hysteresis_active=True,
    )
    assert released.engaged is False
    assert released.exposure_multiplier == 1.0


def test_brake_can_ask_for_a_stop_out() -> None:
    state = evaluate_drawdown_brake(
        equity=700.0,
        peak_equity=1000.0,
        trigger_percent=15.0,
        reset_percent=10.0,
        stop_out=True,
    )
    assert state.engaged is True
    assert state.should_exit is True


def test_scale_multiplier_zero_stops_new_entries() -> None:
    state = evaluate_drawdown_brake(
        equity=700.0,
        peak_equity=1000.0,
        trigger_percent=15.0,
        reset_percent=10.0,
        scale_multiplier=0.0,
    )
    assert state.engaged is True
    assert state.exposure_multiplier == 0.0


# ---------------------------------------------------------------------------
# integration with compute_exposure_cap
# ---------------------------------------------------------------------------
def _curve(equities: list[float]) -> list[EquityPoint]:
    return [
        EquityPoint(date=f"2020-01-{i + 2:02d}", equity=e, cash=0.0, positionsValue=e)
        for i, e in enumerate(equities)
    ]


def test_exposure_cap_is_unchanged_when_the_brake_is_off() -> None:
    config = StrategyConfig()
    config = config.__class__(**{**config.__dict__, "useVolTargeting": False})
    curve = _curve([1000.0, 900.0, 850.0])
    cap, scalar = compute_exposure_cap(850.0, "bull", config, curve)
    # bullExposurePercent default is 100 -> cap == equity.
    assert cap == pytest.approx(850.0)
    assert scalar == 1.0


def test_exposure_cap_is_scaled_by_the_brake() -> None:
    config = StrategyConfig()
    config = config.__class__(**{
        **config.__dict__,
        "useVolTargeting": False,
        "drawdownBrakeTriggerPercent": 15.0,
        "drawdownBrakeResetPercent": 10.0,
        "drawdownBrakeScaleMultiplier": 0.5,
    })
    curve = _curve([1000.0, 900.0, 850.0])
    cap, _scalar = compute_exposure_cap(850.0, "bull", config, curve)
    # 850 * 1.0 * 0.5
    assert cap == pytest.approx(425.0)


def test_exposure_cap_holds_the_brake_while_engaged() -> None:
    """Once engaged, the flag passed in keeps it engaged even if the
    drawdown recovers to just above the reset threshold.
    """
    config = StrategyConfig()
    config = config.__class__(**{
        **config.__dict__,
        "useVolTargeting": False,
        "drawdownBrakeTriggerPercent": 15.0,
        "drawdownBrakeResetPercent": 10.0,
        "drawdownBrakeScaleMultiplier": 0.5,
    })
    curve = _curve([1000.0, 880.0])
    # -12%: below trigger but above reset. With the brake already
    # engaged it stays engaged.
    cap, _ = compute_exposure_cap(
        880.0, "bull", config, curve, drawdown_breaker_active=True
    )
    assert cap == pytest.approx(440.0)

    # -8%: past the reset threshold -> released.
    cap, _ = compute_exposure_cap(
        920.0, "bull", config, curve, drawdown_breaker_active=True
    )
    assert cap == pytest.approx(920.0)


def test_explicit_peak_equity_overrides_the_curve_peak() -> None:
    """The live engine's curve is a flat approximation, so production
    passes the account's own high-water mark.
    """
    config = StrategyConfig()
    config = config.__class__(**{
        **config.__dict__,
        "useVolTargeting": False,
        "drawdownBrakeTriggerPercent": 15.0,
        "drawdownBrakeResetPercent": 10.0,
        "drawdownBrakeScaleMultiplier": 0.5,
    })
    flat_curve = _curve([500.0, 500.0, 500.0])
    # Without the override the curve peak is 500 -> no drawdown.
    cap, _ = compute_exposure_cap(500.0, "bull", config, flat_curve)
    assert cap == pytest.approx(500.0)
    # With the real account peak of 1000 -> -50% -> brake engaged.
    cap, _ = compute_exposure_cap(
        500.0, "bull", config, flat_curve, peak_equity=1000.0
    )
    assert cap == pytest.approx(250.0)


# ---------------------------------------------------------------------------
# the live signal state
# ---------------------------------------------------------------------------
def test_signal_state_round_trips_the_peak_equity() -> None:
    """The live engine has no equity history, so the peak must survive
    a restart via the persisted state file.
    """
    from vietnam_algo.libs.momentum_signal import SignalState

    state = SignalState(peak_equity=1234.5, drawdown_breaker_active=True)
    restored = SignalState.from_json(state.to_json())
    assert restored.peak_equity == 1234.5
    assert restored.drawdown_breaker_active is True


def test_signal_state_defaults_have_no_peak() -> None:
    from vietnam_algo.libs.momentum_signal import SignalState

    state = SignalState.from_json({})
    assert state.peak_equity == 0.0
    assert state.drawdown_breaker_active is False
