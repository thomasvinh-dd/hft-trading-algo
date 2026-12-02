"""Tests for the named strategy config profiles.

2026-12-02. The momentum bots ran the hardcoded CLI DEFAULTS while a
calibrated config existed only as a command string inside an env file
that nothing in the codebase read::

    $ grep -rn "VIETNAM_ALGO_" --include=*.py .
    (nothing)

So three different configs were in play at once: the one the bot ran,
the one the shipped backtest artefact was built with, and the one the
env file described. These tests lock down the single source.
"""

from __future__ import annotations

import dataclasses
import shlex
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vietnam_algo.libs.config import StrategyConfig
from vietnam_algo.libs.strategy_configs import (
    PROFILE_NAMES,
    apply_profile,
    get_strategy_config,
    list_strategy_configs,
)


class TestProfiles:

    def test_every_profile_loads(self) -> None:
        for name in PROFILE_NAMES:
            cfg = get_strategy_config(name)
            assert isinstance(cfg, StrategyConfig)

    def test_an_unknown_profile_raises(self) -> None:
        with pytest.raises(KeyError):
            get_strategy_config("no_such_profile")

    def test_the_listing_matches_the_profiles(self) -> None:
        listed = {row["name"] for row in list_strategy_configs()}
        assert listed == set(PROFILE_NAMES)

    def test_the_defaults_profile_is_the_stock_config(self) -> None:
        assert get_strategy_config("momentum_defaults") == StrategyConfig()


class TestMomentumBest:
    """The calibrated profile must carry the calibrated values."""

    @pytest.mark.parametrize("field,expected", [
        ("maxPositions", 10),
        ("bearMaxPositions", 2),
        ("maxSectorPositions", 3),
        ("exitRank", 30),
        ("maxBreakoutEntriesPerWeek", 1),
        ("breakoutMaxRank", 15),
        ("neutralExposurePercent", 60.0),
        ("bearExposurePercent", 15.0),
        ("trailingStopPercent", 9.0),
        ("neutralTrailingStopPercent", 6.0),
        ("bearTrailingStopPercent", 4.0),
        ("useVolTargeting", True),
        ("volTargetAnnualized", 0.25),
        ("volWindowDays", 252),
        ("volMaxLeverage", 1.5),
        ("useDownsideVolatility", True),
        ("volatilityPenaltyWeight", 0.3),
        ("trendUpWeight", 0.10),
        ("smaSlopeWeight", 0.25),
        ("relativeStrength3mWeight", 0.30),
        ("relativeStrength6mWeight", 0.10),
        ("useCorporateActionGuard", True),
        ("corporateActionBuyWindowDays", 3),
        ("corporateActionSellWindowDays", 1),
        ("corporateActionRebuyDelayDays", 6),
        ("corporateActionRebuySignalMode", "fixed_delay"),
    ])
    def test_the_calibrated_value_is_present(self, field, expected) -> None:
        cfg = get_strategy_config("momentum_best")
        assert getattr(cfg, field) == expected, field

    def test_the_pre_exit_days_are_corrected_to_five(self) -> None:
        """The env file said 1; the value that produced the original
        +236.95% result was 5 (``data/backtests/_ca_delay_v2_6.json``).

        The env file's value was wrong, so the profile carries the
        corrected one.
        """
        assert get_strategy_config("momentum_best").corporateActionPreExitDays == 5

    def test_the_corporate_action_guard_is_always_on(self) -> None:
        """It is the safety-relevant setting; it must never be off."""
        assert get_strategy_config("momentum_best").useCorporateActionGuard


class TestProfileMatchesTheEnvFile:
    """The profile must equal the env file's BACKTEST_COMMAND.

    If these drift apart the "one source of truth" is a fiction.
    """

    ENV = Path(__file__).resolve().parents[1] / "env" / ".env.vietnam-algo-best-ca-fixed-delay6"

    def _env_command(self) -> str:
        for line in self.ENV.read_text().splitlines():
            line = line.strip()
            if line.startswith("VIETNAM_ALGO_BACKTEST_COMMAND"):
                return line.split("=", 1)[1].strip().strip('"')
        raise AssertionError("the env file has no BACKTEST_COMMAND")

    def test_the_profile_equals_the_env_command(self) -> None:
        from vietnam_algo.main import build_parser, strategy_config_from_args

        parser = build_parser()
        parts = shlex.split(self._env_command())
        argv = parts[parts.index("backtest-momentum"):]

        known = set()
        for action in parser._subparsers._group_actions[0].choices["backtest-momentum"]._actions:
            known.update(action.option_strings)
        kept, j = [], 0
        while j < len(argv):
            tok = argv[j]
            if tok.startswith("--"):
                name = tok.split("=", 1)[0]
                if name not in known:
                    j += 1
                    if j < len(argv) and not argv[j].startswith("--"):
                        j += 1
                    continue
            kept.append(tok)
            j += 1

        env_cfg = strategy_config_from_args(parser.parse_args(kept))
        profile = get_strategy_config("momentum_best")

        diffs = []
        for f in dataclasses.fields(StrategyConfig):
            if f.name == "universe":
                continue
            a = getattr(profile, f.name)
            b = getattr(env_cfg, f.name)
            if a != b:
                diffs.append((f.name, a, b))

        # The ONLY permitted difference is the corrected pre-exit days.
        assert [d[0] for d in diffs] == ["corporateActionPreExitDays"], diffs
        assert diffs[0][1] == 5 and diffs[0][2] == 1


class TestApplyProfile:

    def test_the_profile_overrides_the_base(self) -> None:
        base = StrategyConfig(maxPositions=3)
        out = apply_profile(base, "momentum_best")
        assert out.maxPositions == 10

    def test_the_profile_does_not_touch_unrelated_fields(self) -> None:
        base = StrategyConfig(boardLotSize=50, sellSettlementDays=1)
        out = apply_profile(base, "momentum_best")
        assert out.boardLotSize == 50
        assert out.sellSettlementDays == 1

    def test_applying_the_defaults_profile_is_a_no_op(self) -> None:
        base = StrategyConfig()
        assert apply_profile(base, "momentum_defaults") == base


class TestCliWiring:
    """``--strategy-config`` must reach the config the bot runs."""

    def _cfg(self, *extra):
        from vietnam_algo.main import build_parser, strategy_config_from_args

        parser = build_parser()
        args = parser.parse_args([
            "auto-trading-bot", "--account-no", "0003937868",
            "--loan-package-id", "1775", *extra,
        ])
        return strategy_config_from_args(args)

    def test_without_the_flag_the_defaults_are_used(self) -> None:
        cfg = self._cfg()
        assert cfg.maxPositions == StrategyConfig().maxPositions
        assert not cfg.useVolTargeting

    def test_the_flag_selects_the_profile(self) -> None:
        cfg = self._cfg("--strategy-config", "momentum_best")
        assert cfg.maxPositions == 10
        assert cfg.useVolTargeting
        assert cfg.useCorporateActionGuard

    def test_the_profile_beats_an_explicit_flag(self) -> None:
        """The profile is the single source; it wins."""
        cfg = self._cfg("--max-positions", "3", "--strategy-config", "momentum_best")
        assert cfg.maxPositions == 10

    def test_an_unknown_profile_fails_loudly(self) -> None:
        with pytest.raises(SystemExit):
            self._cfg("--strategy-config", "nope")
