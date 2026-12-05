"""Regression test: the walk-forward tools must measure the REAL config.

The bug
-------

``tools/walk_forward_momentum.py`` used to carry its OWN hardcoded copy
of the ``VIETNAM_ALGO_*`` -> ``StrategyConfig`` mapping, instead of
using ``libs.strategy_env.load_strategy_config`` (the loader the bot
itself uses).

That copy silently ignored every ``StrategyConfig`` field added after
it was written - including the drawdown brake and the re-entry
cooldown. So a parameter sweep could measure a DIFFERENT strategy from
the one production runs, and report numbers that do not correspond to
anything the bot would ever do.

It was caught on 2026-12-01: the cooldown sweep reported
``cd0_rec0 = CAGR +5.79%``, which is the NO-BRAKE baseline, even
though the env file had ``VIETNAM_ALGO_DRAWDOWN_BRAKE_TRIGGER_PERCENT=15``.
The sweep tool was silently running without the brake.

The fix: the sweep tools delegate to the shared loader.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

# The ``tools`` directory is not a package on sys.path when pytest runs
# from a different rootdir (it resolves as a namespace package only
# when the repo root happens to be importable). Put the repo root on
# the path explicitly so these tests measure the same code the sweep
# scripts run.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

ENV_PATH = REPO_ROOT / "vietnam_algo/env/.env.vietnam-algo-best-ca-fixed-delay6"


def test_the_sweep_tool_uses_the_shared_loader() -> None:
    """No duplicate config mapping may live in the sweep tool."""
    import inspect

    from research import walk_forward_momentum

    source = inspect.getsource(walk_forward_momentum.config_from_env_file)
    assert "load_strategy_config" in source, (
        "the sweep tool does not use the shared env loader"
    )
    # A duplicate mapping would build StrategyConfig field by field.
    assert "StrategyConfig(" not in source, (
        "the sweep tool still has its own hand-rolled config mapping - "
        "new StrategyConfig fields would be silently ignored"
    )


def test_the_sweep_tool_reads_the_tuned_config() -> None:
    """The values the sweep uses must be the tuned ones."""
    if not ENV_PATH.exists():
        pytest.skip("per-strategy env file not present in this checkout")

    from research.walk_forward_momentum import config_from_env_file

    config = config_from_env_file(ENV_PATH)

    assert config.maxPositions == 10
    assert config.exitRank == 30
    assert config.useVolTargeting is True
    assert config.volWindowDays == 252
    assert config.relativeStrength3mWeight == 0.30
    assert config.useCorporateActionGuard is True
    assert config.corporateActionRebuyDelayDays == 6


def test_the_sweep_tool_sees_the_drawdown_brake() -> None:
    """The brake must be visible to the sweep - it was the field that
    exposed the duplicate-mapping bug.
    """
    if not ENV_PATH.exists():
        pytest.skip("per-strategy env file not present in this checkout")

    from research.walk_forward_momentum import config_from_env_file

    config = config_from_env_file(ENV_PATH)
    assert config.drawdownBrakeTriggerPercent == 15.0
    assert config.drawdownBrakeResetPercent == 8.0
    assert config.drawdownBrakeScaleMultiplier == 0.5


def test_the_sweep_tool_resolves_an_absolute_path() -> None:
    """A relative path must still resolve to the same file.

    The loader takes a file name plus a directory (or an absolute
    path). A relative path that does not resolve would silently fall
    back to the DEFAULTS - the same failure mode as the duplicate
    mapping, and just as invisible.
    """
    if not ENV_PATH.exists():
        pytest.skip("per-strategy env file not present in this checkout")

    from research.walk_forward_momentum import config_from_env_file

    absolute = config_from_env_file(ENV_PATH)
    relative = config_from_env_file(
        REPO_ROOT / "vietnam_algo/env/.env.vietnam-algo-best-ca-fixed-delay6"
    )
    assert absolute.maxPositions == relative.maxPositions == 10
    assert absolute.drawdownBrakeTriggerPercent == relative.drawdownBrakeTriggerPercent


def test_the_cooldown_sweep_tool_uses_the_shared_loader() -> None:
    """The cooldown sweep must not re-introduce the duplicate mapping."""
    import inspect

    from research import sweep_reentry_cooldown

    source = inspect.getsource(sweep_reentry_cooldown)
    assert "config_from_env_file" in source
    # It must import the loader from the walk-forward module, not
    # build a StrategyConfig itself.
    assert "StrategyConfig(" not in source, (
        "the cooldown sweep has its own config mapping"
    )


def test_the_brake_sweep_tool_uses_the_shared_loader() -> None:
    import inspect

    from research import sweep_drawdown_brake

    source = inspect.getsource(sweep_drawdown_brake)
    assert "config_from_env_file" in source
    assert "StrategyConfig(" not in source
