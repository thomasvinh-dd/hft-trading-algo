"""Regression tests for the strategy-config env-file wiring.

The bug
-------

The auto-trading bot built its ``StrategyConfig`` from CLI argparse
defaults. The per-strategy env files under ``vietnam_algo/env/`` held
the TUNED parameters but NOTHING read them - a repo-wide grep for
``VIETNAM_ALGO_`` in any ``.py`` file returned zero hits.

The momentum bot therefore ran with ``maxPositions=5, exitRank=20,
useVolTargeting=False, useDownsideVolatility=False,
relativeStrength3mWeight=0.0, ...`` while the operator believed it was
running the tuned config (10 positions, rank 30, vol targeting on).

Measured impact on the momentum backtest (same data, same window):

    argparse defaults      -39.79% return, -58.96% max DD, 570 trades
    tuned env config       +32.98% return, -44.95% max DD, 660 trades

These tests lock in the fix: the env file must load, must be typed
correctly, and must lose to an explicit CLI flag.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from vietnam_algo.libs.config import StrategyConfig
from vietnam_algo.libs.strategy_env import (
    config_diff,
    describe_unmapped_keys,
    env_file_to_vars,
    load_strategy_config,
)


ENV_TEXT = """\
# a comment
VIETNAM_ALGO_MAX_POSITIONS=10
VIETNAM_ALGO_BEAR_MAX_POSITIONS=2
VIETNAM_ALGO_EXIT_RANK=30
VIETNAM_ALGO_NEUTRAL_EXPOSURE_PERCENT=60
VIETNAM_ALGO_BEAR_EXPOSURE_PERCENT=15
VIETNAM_ALGO_TRAILING_STOP_PERCENT=9
VIETNAM_ALGO_USE_VOL_TARGETING=1
VIETNAM_ALGO_USE_DOWNSIDE_VOLATILITY=1
VIETNAM_ALGO_VOL_WINDOW_DAYS=252
VIETNAM_ALGO_VOLATILITY_PENALTY_WEIGHT=0.3
VIETNAM_ALGO_TREND_UP_WEIGHT=0.10
VIETNAM_ALGO_SMA_SLOPE_WEIGHT=0.25
VIETNAM_ALGO_RELATIVE_STRENGTH_3M_WEIGHT=0.30
VIETNAM_ALGO_RELATIVE_STRENGTH_6M_WEIGHT=0.10
VIETNAM_ALGO_USE_CORPORATE_ACTION_GUARD=1
VIETNAM_ALGO_CORPORATE_ACTION_REBUY_DELAY_DAYS=6
VIETNAM_ALGO_CORPORATE_ACTION_REBUY_AFTER_EXDATE=1
VIETNAM_ALGO_CORPORATE_ACTION_REBUY_AS_ADJUSTMENT=1
VIETNAM_ALGO_INITIAL_CASH=1000000000
VIETNAM_ALGO_TOTAL_RETURN_PERCENT=236.94624302462327
VIETNAM_ALGO_TRADE_COUNT=1406
VIETNAM_ALGO_BACKTEST_COMMAND="python3 -m vietnam_algo.main backtest-momentum --max-positions 10"
"""


@pytest.fixture()
def env_file(tmp_path: Path) -> Path:
    path = tmp_path / ".env.test-strategy"
    path.write_text(ENV_TEXT, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# env parsing
# ---------------------------------------------------------------------------
def test_env_file_to_vars_parses_values(env_file: Path) -> None:
    vars_ = env_file_to_vars(env_file)
    assert vars_["VIETNAM_ALGO_MAX_POSITIONS"] == "10"
    assert vars_["VIETNAM_ALGO_TREND_UP_WEIGHT"] == "0.10"
    # The quoted BACKTEST_COMMAND keeps its inner spaces.
    assert "backtest-momentum" in vars_["VIETNAM_ALGO_BACKTEST_COMMAND"]
    # Comments are dropped.
    assert not any(key.startswith("#") for key in vars_)


def test_env_file_to_vars_missing_file_is_empty(tmp_path: Path) -> None:
    assert env_file_to_vars(tmp_path / "nope.env") == {}


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------
def test_loads_numeric_fields_as_numbers_not_strings(env_file: Path) -> None:
    """The PEP 563 trap: ``field.type`` is the STRING "int"/"float".

    If we forgot to resolve the string annotation, every numeric field
    would load as a str and the arithmetic would break silently.
    """
    config, info = load_strategy_config(env_file.name, env_dir=env_file.parent)

    assert info["errors"] == {}
    assert config.maxPositions == 10
    assert isinstance(config.maxPositions, int)
    assert config.exitRank == 30
    assert isinstance(config.exitRank, int)
    assert config.neutralExposurePercent == 60.0
    assert isinstance(config.neutralExposurePercent, float)
    assert config.volatilityPenaltyWeight == 0.3
    assert config.initialCash == 1_000_000_000.0


def test_loads_boolean_fields(env_file: Path) -> None:
    config, _info = load_strategy_config(env_file.name, env_dir=env_file.parent)
    assert config.useVolTargeting is True
    assert config.useDownsideVolatility is True
    assert config.useCorporateActionGuard is True
    assert config.corporateActionRebuyAsAdjustment is True


def test_loads_the_alternate_digit_spelling(env_file: Path) -> None:
    """``RELATIVE_STRENGTH_3M_WEIGHT`` must map to relativeStrength3mWeight."""
    config, _info = load_strategy_config(env_file.name, env_dir=env_file.parent)
    assert config.relativeStrength3mWeight == 0.30
    assert config.relativeStrength6mWeight == 0.10


def test_loads_the_exdate_spelling(env_file: Path) -> None:
    config, _info = load_strategy_config(env_file.name, env_dir=env_file.parent)
    assert config.corporateActionRebuyAfterExDate is True


def test_result_metadata_keys_are_not_treated_as_config(env_file: Path) -> None:
    """TOTAL_RETURN_PERCENT / TRADE_COUNT / BACKTEST_COMMAND are metadata."""
    config, info = load_strategy_config(env_file.name, env_dir=env_file.parent)
    assert info["unmapped"] == []
    assert info["errors"] == {}
    # They must not have leaked into the config.
    assert not hasattr(config, "totalReturnPercent")
    assert not hasattr(config, "tradeCount")


def test_unknown_env_key_is_reported_not_ignored_silently(tmp_path: Path) -> None:
    path = tmp_path / ".env.test"
    path.write_text(
        "VIETNAM_ALGO_MAX_POSITIONS=10\nVIETNAM_ALGO_MAX_POSTION=5\n",
        encoding="utf-8",
    )
    _config, info = load_strategy_config(path.name, env_dir=tmp_path)
    assert "VIETNAM_ALGO_MAX_POSTION" in info["unmapped"]


def test_bad_value_is_reported_as_an_error(tmp_path: Path) -> None:
    path = tmp_path / ".env.test"
    path.write_text("VIETNAM_ALGO_MAX_POSITIONS=lots\n", encoding="utf-8")
    config, info = load_strategy_config(path.name, env_dir=tmp_path)
    assert "VIETNAM_ALGO_MAX_POSITIONS" in info["errors"]
    # The field keeps its default rather than becoming a string.
    assert config.maxPositions == StrategyConfig().maxPositions


def test_missing_env_file_returns_defaults(tmp_path: Path) -> None:
    config, info = load_strategy_config(".env.absent", env_dir=tmp_path)
    assert info["exists"] is False
    assert config == StrategyConfig()


def test_overrides_win_over_the_env_file(env_file: Path) -> None:
    config, _info = load_strategy_config(
        env_file.name,
        env_dir=env_file.parent,
        overrides={"maxPositions": 3},
    )
    assert config.maxPositions == 3
    # Everything else still comes from the env file.
    assert config.exitRank == 30


# ---------------------------------------------------------------------------
# diff reporting
# ---------------------------------------------------------------------------
def test_config_diff_reports_changed_fields(env_file: Path) -> None:
    config, _info = load_strategy_config(env_file.name, env_dir=env_file.parent)
    diff = config_diff(config)
    assert "maxPositions" in diff
    assert diff["maxPositions"] == (5, 10)
    assert "exitRank" in diff
    # A field that did not change must not appear.
    assert "boardLotSize" not in diff


# ---------------------------------------------------------------------------
# the real env file
# ---------------------------------------------------------------------------
def test_the_shipped_momentum_env_file_loads_with_no_errors() -> None:
    """The actual file the momentum bot uses must load cleanly."""
    env_path = (
        Path(__file__).resolve().parents[1]
        / "env"
        / ".env.vietnam-algo-best-ca-fixed-delay6"
    )
    if not env_path.exists():
        pytest.skip("per-strategy env file not present in this checkout")

    config, info = load_strategy_config(env_path.name)

    assert info["errors"] == {}, f"env file has bad values: {info['errors']}"
    assert info["unmapped"] == [], f"unknown env keys: {info['unmapped']}"

    # The tuned values the Aug-2026 sweep produced.
    assert config.maxPositions == 10
    assert config.exitRank == 30
    assert config.useVolTargeting is True
    assert config.useDownsideVolatility is True
    assert config.volWindowDays == 252
    assert config.relativeStrength3mWeight == 0.30
    assert config.relativeStrength6mWeight == 0.10
    assert config.trendUpWeight == 0.10
    assert config.smaSlopeWeight == 0.25
    assert config.useCorporateActionGuard is True
    assert config.corporateActionRebuyDelayDays == 6
    assert config.corporateActionRebuyAsAdjustment is True
    assert config.corporateActionRebuyAfterExDate is True


# ---------------------------------------------------------------------------
# resolver: precedence
# ---------------------------------------------------------------------------
def _make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    bot = sub.add_parser("auto-trading-bot")
    bot.add_argument("--max-positions", type=int, default=5)
    bot.add_argument("--exit-rank", type=int, default=20)
    bot.add_argument("--use-vol-targeting", action="store_true")
    bot.add_argument("--account-no", default="")
    return parser


def test_resolver_prefers_env_file_over_defaults(tmp_path: Path) -> None:
    from vietnam_algo.libs.strategy_config_resolver import resolve_strategy_config

    (tmp_path / ".env.test-strategy").write_text(ENV_TEXT, encoding="utf-8")
    parser = _make_parser()
    args = parser.parse_args(["auto-trading-bot", "--account-no", "x"])

    config, report = resolve_strategy_config(
        args,
        parser,
        strategy_name="test-strategy",
        env_dir=tmp_path,
        verbose=False,
    )

    assert report["source"] == "env-file"
    assert config.maxPositions == 10
    assert config.exitRank == 30
    assert config.useVolTargeting is True


def test_resolver_explicit_cli_flag_wins_over_env_file(tmp_path: Path) -> None:
    from vietnam_algo.libs.strategy_config_resolver import resolve_strategy_config

    (tmp_path / ".env.test-strategy").write_text(ENV_TEXT, encoding="utf-8")
    parser = _make_parser()
    args = parser.parse_args(
        ["auto-trading-bot", "--account-no", "x", "--max-positions", "3"]
    )

    config, report = resolve_strategy_config(
        args,
        parser,
        strategy_name="test-strategy",
        env_dir=tmp_path,
        verbose=False,
    )

    assert config.maxPositions == 3
    # The env file still supplies the rest.
    assert config.exitRank == 30
    assert report["overrides"] == {"maxPositions": 3}


def test_resolver_falls_back_when_no_env_file(tmp_path: Path) -> None:
    from vietnam_algo.libs.strategy_config_resolver import resolve_strategy_config

    parser = _make_parser()
    args = parser.parse_args(["auto-trading-bot", "--account-no", "x"])

    config, report = resolve_strategy_config(
        args,
        parser,
        strategy_name="no-such-strategy",
        env_dir=tmp_path,
        verbose=False,
    )

    assert report["source"] == "cli-only"
    assert config.maxPositions == 5
    assert config.exitRank == 20


def test_resolver_detects_only_the_flags_that_were_passed(tmp_path: Path) -> None:
    """Regression: the top-level parser returns None for a sub-parser's
    default, which made every argument look explicitly set.
    """
    from vietnam_algo.libs.strategy_config_resolver import resolve_strategy_config

    (tmp_path / ".env.test-strategy").write_text(ENV_TEXT, encoding="utf-8")
    parser = _make_parser()
    args = parser.parse_args(["auto-trading-bot", "--account-no", "x"])

    _config, report = resolve_strategy_config(
        args,
        parser,
        strategy_name="test-strategy",
        env_dir=tmp_path,
        verbose=False,
    )

    # Nothing was passed, so nothing should be reported as an override.
    assert report["overrides"] == {}
