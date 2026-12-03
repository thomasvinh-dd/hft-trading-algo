"""Named strategy configuration profiles.

2026-12-02. The momentum bots were running the HARDCODED CLI DEFAULTS
even though a carefully calibrated config existed — and the config
itself only survived as a command string inside an env file that
nothing in the codebase read:

    $ grep -rn "VIETNAM_ALGO_" --include=*.py .
    (nothing)

So there were three different configs in play:

  * what the bot actually ran          — the CLI defaults;
  * what the shipped backtest artefact was built with — a different set;
  * what the env file described         — a third set, in a string form
                                           that included a flag the CLI
                                           no longer accepts.

This module gives the strategy ONE config source: a named profile that
the bot, the backtest and the tests all read.

The ``momentum_best`` profile is the config from the env file's
``VIETNAM_ALGO_BACKTEST_COMMAND``, with ``corporateActionPreExitDays``
corrected to 5 (the value that produced the original +236.95% result;
the env file said 1) and the dead
``--corporate-action-force-sell-standard-events`` flag dropped (it is
now the default, ``corporateActionForceSellStandardEvents=True``).

See ``docs/momentum-config.md`` for the calibration that chose it.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from vietnam_algo.libs.config import StrategyConfig

#: The profile names, in the order they are listed by
#: ``list_strategy_configs()``.
PROFILE_NAMES = ("momentum_best", "momentum_defaults")


def _momentum_best() -> StrategyConfig:
    """The calibrated momentum configuration.

    Equivalent to the env file's ``VIETNAM_ALGO_BACKTEST_COMMAND``:

        --max-positions 10                 --bear-max-positions 2
        --max-sector-positions 3           --exit-rank 30
        --max-breakout-entries-per-week 1  --breakout-max-rank 15
        --neutral-exposure-percent 60      --bear-exposure-percent 15
        --trailing-stop-percent 9          --neutral-trailing-stop-percent 6
        --bear-trailing-stop-percent 4     --use-vol-targeting
        --vol-target-annualized 0.25       --vol-window-days 252
        --vol-max-leverage 1.5             --use-downside-volatility
        --volatility-penalty-weight 0.3    --trend-up-weight 0.10
        --sma-slope-weight 0.25            --relative-strength-3m-weight 0.30
        --relative-strength-6m-weight 0.10 --use-corporate-action-guard
        --corporate-action-window-days 3   --corporate-action-buy-window-days 3
        --corporate-action-sell-window-days 1
        --corporate-action-pre-exit-days 1
        --corporate-action-high-risk-buy-window-days 5
        --corporate-action-high-risk-sell-window-days 3
        --corporate-action-rebuy-after-exdate
        --corporate-action-rebuy-as-adjustment
        --corporate-action-reserve-cash-for-rebuy
        --corporate-action-reserve-expiry-days 25
        --corporate-action-rebuy-delay-days 6
        --corporate-action-rebuy-bull-max-rank 10
        --corporate-action-rebuy-neutral-max-rank 5
        --corporate-action-rebuy-min-avg-volume 300000
        --corporate-action-rebuy-signal-mode fixed_delay
    """
    return StrategyConfig(
        maxPositions=10,
        bearMaxPositions=2,
        maxSectorPositions=3,
        exitRank=30,
        maxBreakoutEntriesPerWeek=1,
        breakoutMaxRank=15,
        neutralExposurePercent=60.0,
        bearExposurePercent=15.0,
        trailingStopPercent=9.0,
        neutralTrailingStopPercent=6.0,
        bearTrailingStopPercent=4.0,
        useVolTargeting=True,
        volTargetAnnualized=0.25,
        volWindowDays=252,
        volMaxLeverage=1.5,
        useDownsideVolatility=True,
        volatilityPenaltyWeight=0.3,
        trendUpWeight=0.10,
        smaSlopeWeight=0.25,
        relativeStrength3mWeight=0.30,
        relativeStrength6mWeight=0.10,
        useCorporateActionGuard=True,
        corporateActionWindowDays=3,
        corporateActionBuyWindowDays=3,
        corporateActionSellWindowDays=1,
        # 5, not the env file's 1 — 5 is the value that produced the
        # original result (data/backtests/_ca_delay_v2_6.json).
        corporateActionPreExitDays=5,
        corporateActionHighRiskBuyWindowDays=5,
        corporateActionHighRiskSellWindowDays=3,
        corporateActionForceSellStandardEvents=True,
        corporateActionRebuyAfterExDate=True,
        corporateActionRebuyAsAdjustment=True,
        corporateActionReserveCashForRebuy=True,
        corporateActionReserveExpiryDays=25,
        corporateActionRebuyDelayDays=6,
        corporateActionRebuyDelayHighRiskOnly=False,
        corporateActionRebuyBullMaxRank=10,
        corporateActionRebuyNeutralMaxRank=5,
        corporateActionRebuyMinAvgVolume=300000,
        corporateActionRebuySignalMode="fixed_delay",
    )


def _momentum_defaults() -> StrategyConfig:
    """The stock ``StrategyConfig`` — the CLI defaults."""
    return StrategyConfig()


_BUILDERS = {
    "momentum_best": _momentum_best,
    "momentum_defaults": _momentum_defaults,
}


def get_strategy_config(name: str) -> StrategyConfig:
    """Return the named strategy config profile.

    Raises ``KeyError`` for an unknown profile.
    """
    builder = _BUILDERS.get(name)
    if builder is None:
        raise KeyError(
            "Unknown strategy config profile %r. Available: %s"
            % (name, sorted(_BUILDERS))
        )
    return builder()


def list_strategy_configs() -> list[dict[str, str]]:
    """The profiles, for the CLI to list."""
    out = []
    for name in PROFILE_NAMES:
        cfg = get_strategy_config(name)
        out.append({
            "name": name,
            "maxPositions": str(cfg.maxPositions),
            "exitRank": str(cfg.exitRank),
            "useVolTargeting": str(cfg.useVolTargeting),
            "useCorporateActionGuard": str(cfg.useCorporateActionGuard),
        })
    return out


def apply_profile(base: StrategyConfig, name: str) -> StrategyConfig:
    """Overlay a profile onto an existing config.

    Only the fields the profile sets are overridden, so a caller that
    already adjusted (say) the board lot keeps its value.
    """
    profile = get_strategy_config(name)
    changes: dict[str, Any] = {}
    for f in _profile_fields(profile):
        changes[f] = getattr(profile, f)
    return replace(base, **changes)


def _profile_fields(profile: StrategyConfig) -> list[str]:
    """The fields that differ from the stock defaults."""
    import dataclasses

    default = StrategyConfig()
    return [
        f.name for f in dataclasses.fields(StrategyConfig)
        if getattr(profile, f.name) != getattr(default, f.name)
    ]


__all__ = [
    "PROFILE_NAMES",
    "apply_profile",
    "get_strategy_config",
    "list_strategy_configs",
]
