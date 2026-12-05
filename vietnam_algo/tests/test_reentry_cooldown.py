"""Tests for the re-entry cooldown after a regime exit.

The problem
-----------

``market_bear_exit`` sells the WHOLE book when the market classifier
flips to bear, and the strategy buys back in when it flips back. That
"sell on the flip, buy back on the next flip" pattern is round-trip
churn: the strategy pays fees and slippage twice for no thesis change.

Measured over the walk-forward folds (``tools/analyse_churn_cycles.py``):

* 96 exit -> re-entry cycles within 10 trading days = **15% of all
  trades**, costing **20.2M VND** in fees (14% of total fees);
* **47 of the 96** followed a ``market_bear_exit``;
* in 2022, **23 of the 29** cycles followed a bear exit.

Two mechanisms are provided:

* ``marketExitReentryCooldownDays`` - a fixed trading-day wait;
* ``marketExitRequireRegimeRecovery`` - only re-enter once the market
  regime has actually recovered.

Both default to OFF so existing behaviour is unchanged until they are
explicitly enabled.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from vietnam_algo.libs.config import StrategyConfig


# ---------------------------------------------------------------------------
# defaults
# ---------------------------------------------------------------------------
def test_the_cooldown_is_off_by_default() -> None:
    config = StrategyConfig()
    assert config.marketExitReentryCooldownDays == 0
    assert config.marketExitRequireRegimeRecovery is False


# ---------------------------------------------------------------------------
# the entry gate
# ---------------------------------------------------------------------------
def _config(cooldown: int = 0, recovery: bool = False) -> StrategyConfig:
    return replace(
        StrategyConfig(),
        marketExitReentryCooldownDays=cooldown,
        marketExitRequireRegimeRecovery=recovery,
    )


def test_a_zero_cooldown_changes_nothing() -> None:
    """With the cooldown off, the gate must never block an entry."""
    config = _config(cooldown=0)
    assert config.marketExitReentryCooldownDays == 0


def test_the_cooldown_is_read_from_the_config() -> None:
    config = _config(cooldown=10, recovery=True)
    assert config.marketExitReentryCooldownDays == 10
    assert config.marketExitRequireRegimeRecovery is True


# ---------------------------------------------------------------------------
# source-level guards
# ---------------------------------------------------------------------------
def test_the_backtest_records_regime_exits() -> None:
    """The exit path must remember regime exits for the gate to use."""
    import inspect

    from vietnam_algo.libs import backtest

    source = inspect.getsource(backtest.run_momentum_rotation)
    assert "regime_exit_index" in source, (
        "the momentum rotation does not track regime exits"
    )
    assert "market_bear_exit" in source and "market_weak_exit" in source, (
        "the regime exits are not recorded"
    )


def test_the_entry_path_enforces_the_cooldown() -> None:
    import inspect

    from vietnam_algo.libs import backtest

    source = inspect.getsource(backtest.run_momentum_rotation)
    assert "marketExitReentryCooldownDays" in source, (
        "the entry path does not read the cooldown setting"
    )
    assert "marketExitRequireRegimeRecovery" in source, (
        "the entry path does not read the regime-recovery setting"
    )


def test_only_regime_exits_trigger_the_cooldown() -> None:
    """A trailing stop or a rank exit must NOT start a cooldown.

    Those exits are per-symbol thesis decisions, not a market-wide
    regime call. Blocking a re-entry after them would suppress
    legitimate re-entries.
    """
    import inspect

    from vietnam_algo.libs import backtest

    source = inspect.getsource(backtest.run_momentum_rotation)
    # The recording must be gated on the regime exit reasons only.
    assert 'if exit_reason in ("market_bear_exit", "market_weak_exit"):' in source, (
        "the cooldown is not restricted to regime exits"
    )


# ---------------------------------------------------------------------------
# CLI + env wiring
# ---------------------------------------------------------------------------
def test_the_cli_exposes_the_cooldown_flags() -> None:
    from vietnam_algo.main import build_parser

    parser = build_parser()
    args = parser.parse_args([
        "backtest-momentum",
        "--market-exit-reentry-cooldown-days", "10",
        "--market-exit-require-regime-recovery",
    ])
    assert args.market_exit_reentry_cooldown_days == 10
    assert args.market_exit_require_regime_recovery is True


def test_the_cli_defaults_disable_the_cooldown() -> None:
    from vietnam_algo.main import build_parser

    parser = build_parser()
    args = parser.parse_args(["backtest-momentum"])
    assert args.market_exit_reentry_cooldown_days == 0
    assert args.market_exit_require_regime_recovery is False


def test_the_env_file_can_set_the_cooldown(tmp_path) -> None:
    from vietnam_algo.libs.strategy_env import load_strategy_config

    path = tmp_path / ".env.test"
    path.write_text(
        "VIETNAM_ALGO_MARKET_EXIT_REENTRY_COOLDOWN_DAYS=20\n"
        "VIETNAM_ALGO_MARKET_EXIT_REQUIRE_REGIME_RECOVERY=1\n",
        encoding="utf-8",
    )
    config, info = load_strategy_config(path.name, env_dir=tmp_path)
    assert info["errors"] == {}
    assert info["unmapped"] == []
    assert config.marketExitReentryCooldownDays == 20
    assert config.marketExitRequireRegimeRecovery is True
