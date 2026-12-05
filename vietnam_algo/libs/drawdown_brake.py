"""Equity-curve drawdown brake for the momentum strategy.

Why this exists
---------------

The 2026-11-30 walk-forward validation (``docs/2026-11-30-momentum-walk-forward.md``)
showed the tuned momentum config producing a **-29.01% year (2022)** and
a **-44.95% full-period max drawdown** out-of-sample on the DNSE data
the strategy will actually trade against.

That is not deployable on the live account (~22M VND): a -45% drawdown
is a ~10M VND loss, and no plausible return compensates for it. The
drawdown is the binding constraint, not the return.

The mechanism of the damage is the regime churn. ``market_bear_exit``
sells the whole book when the market classifier flips to bear, and the
strategy buys back in when it flips back. In 2022 that produced
3-7-day round trips (documented in
``docs/2026-09-01-dnse-vs-fiintrade-backtest.md``) into a falling
market. Each churn cycle realises a loss.

The brake
---------

Track the equity curve's high-water mark. When the account falls below
``drawdownBrakeTriggerPercent`` from that peak, scale the exposure cap
down (and optionally flatten the book) until the drawdown recovers
below ``drawdownBrakeResetPercent``.

This is a **risk** control, not a return control: it deliberately gives
up upside in exchange for a bounded drawdown.

Design notes
------------

* It lives in ``compute_exposure_cap`` so the backtest AND the live
  signal engine get it from one place - the live engine already calls
  that function for its sizing, so a backtest-only brake would leave
  production unprotected.
* The live engine's equity curve is a flat approximation
  (``momentum_signal._build_equity_curve``), so it cannot produce a
  drawdown on its own. For live use we need the account's own peak
  equity, which is passed in explicitly via ``current_drawdown_percent``
  (computed from the live account's recorded high-water mark).
* The brake is **off by default** (``drawdownBrakeTriggerPercent = 0``)
  so existing behaviour is unchanged until it is explicitly enabled.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class DrawdownBrakeState:
    """The result of evaluating the brake at one point in time."""

    #: Multiplier applied to the exposure cap (0.0 = fully stopped out).
    exposure_multiplier: float = 1.0
    #: The drawdown from the equity high-water mark, as a percent (negative).
    drawdown_percent: float = 0.0
    #: True when the brake is engaged (drawdown past the trigger).
    engaged: bool = False
    #: True when the brake wants the book flattened, not just scaled.
    should_exit: bool = False
    #: A human-readable reason, for the Telegram summary.
    reason: str = ""


def current_drawdown_percent(equity: float, peak_equity: float) -> float:
    """Drawdown from the high-water mark, as a negative percent.

    ``0.0`` when there is no usable peak (e.g. the very first bar).
    """
    if peak_equity <= 0 or equity <= 0:
        return 0.0
    return (equity / peak_equity - 1.0) * 100.0


def peak_equity_from_curve(equity_curve: list[Any]) -> float:
    """Highest equity in the curve so far.

    Accepts either ``EquityPoint`` dataclasses or plain dicts with an
    ``equity`` key, because the live engine builds dicts while the
    backtest builds dataclasses.
    """
    peak = 0.0
    for point in equity_curve or []:
        if isinstance(point, dict):
            value = float(point.get("equity", 0.0))
        else:
            value = float(getattr(point, "equity", 0.0))
        if value > peak:
            peak = value
    return peak


def evaluate_drawdown_brake(
    *,
    equity: float,
    peak_equity: float,
    trigger_percent: float,
    reset_percent: float,
    scale_multiplier: float = 0.5,
    stop_out: bool = False,
    hysteresis_active: bool = False,
) -> DrawdownBrakeState:
    """Evaluate the drawdown brake.

    Parameters
    ----------
    equity:
        Current account equity.
    peak_equity:
        The account's high-water mark. ``0`` disables the brake.
    trigger_percent:
        Drawdown (as a positive percent) at which the brake engages.
        ``0`` or less disables the brake entirely.
    reset_percent:
        Drawdown (as a positive percent) at which the brake releases.
        Should be SMALLER than ``trigger_percent`` - that gap is the
        hysteresis that stops the brake from oscillating around the
        trigger.
    scale_multiplier:
        Exposure multiplier applied while the brake is engaged.
        ``0.0`` means "no new entries"; ``1.0`` would be a no-op.
    stop_out:
        When True the brake asks the caller to flatten the book rather
        than merely scale down. Only meaningful while engaged.
    hysteresis_active:
        Whether the brake was already engaged on the previous
        evaluation. Used so the trigger and reset thresholds are
        applied asymmetrically.

    Returns
    -------
    DrawdownBrakeState
    """
    if trigger_percent is None or trigger_percent <= 0:
        return DrawdownBrakeState()

    drawdown = current_drawdown_percent(equity, peak_equity)
    drawdown_abs = abs(drawdown)

    if hysteresis_active:
        # Already engaged: only release once the drawdown recovers
        # below the (smaller) reset threshold.
        if drawdown_abs <= reset_percent:
            return DrawdownBrakeState(
                exposure_multiplier=1.0,
                drawdown_percent=drawdown,
                engaged=False,
                should_exit=False,
                reason="",
            )
        return DrawdownBrakeState(
            exposure_multiplier=scale_multiplier,
            drawdown_percent=drawdown,
            engaged=True,
            should_exit=stop_out,
            reason=f"drawdown {drawdown:.2f}% past reset ({reset_percent:.2f}%)",
        )

    if drawdown_abs >= trigger_percent:
        return DrawdownBrakeState(
            exposure_multiplier=scale_multiplier,
            drawdown_percent=drawdown,
            engaged=True,
            should_exit=stop_out,
            reason=f"drawdown {drawdown:.2f}% hit trigger ({trigger_percent:.2f}%)",
        )

    return DrawdownBrakeState(
        exposure_multiplier=1.0,
        drawdown_percent=drawdown,
        engaged=False,
        should_exit=False,
        reason="",
    )
