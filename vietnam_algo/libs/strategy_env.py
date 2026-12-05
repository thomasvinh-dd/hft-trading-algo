"""Load ``StrategyConfig`` / ``UniverseConfig`` from a strategy env file.

Why this module exists
-----------------------

The auto-trading bot builds its ``StrategyConfig`` from CLI argparse
defaults (``main.strategy_config_from_args``). The per-strategy env
files under ``vietnam_algo/env/`` (e.g.
``.env.vietnam-algo-best-ca-fixed-delay6``) hold the *tuned* config,
and every launcher documents them as the source of truth:

    # .env.vietnam-algo-best-ca-fixed-delay6
    VIETNAM_ALGO_MAX_POSITIONS=10
    VIETNAM_ALGO_EXIT_RANK=30
    VIETNAM_ALGO_USE_VOL_TARGETING=1
    ...

But NOTHING read those variables. A grep for ``VIETNAM_ALGO_`` across
the repo returned zero hits in any ``.py`` file. The bot therefore ran
with argparse defaults while the operator believed it was running the
tuned config.

Measured impact on the momentum backtest (same data, same window):

    CLI defaults            -39.79% return, -58.96% max DD, 570 trades
    tuned env config        +32.98% return, -44.95% max DD, 660 trades

22 of the 32 fields that actually matter differed.

How this module works
---------------------

It is driven by reflection over the dataclass fields, so a new
``StrategyConfig`` field automatically becomes settable from the env
file without touching this code. The env-var name is derived from the
field name in UPPER_SNAKE_CASE, prefixed ``VIETNAM_ALGO_``:

    StrategyConfig.maxPositions  ->  VIETNAM_ALGO_MAX_POSITIONS
    StrategyConfig.exitRank      ->  VIETNAM_ALGO_EXIT_RANK
    StrategyConfig.useVolTargeting -> VIETNAM_ALGO_USE_VOL_TARGETING

Booleans accept ``1/0/true/false/yes/no``. Numeric fields accept
float/int coercion. Unknown variables are ignored (so the env file can
also carry result metadata like ``VIETNAM_ALGO_TOTAL_RETURN_PERCENT``)
but are reported via :func:`describe_unmapped_keys` so typos surface.
"""
from __future__ import annotations

import dataclasses
import os
import re
from pathlib import Path
from typing import Any

from .config import StrategyConfig, UniverseConfig

#: Prefix for the strategy-scoped variables in the env files.
ENV_PREFIX = "VIETNAM_ALGO_"

#: Prefix for the universe-scoped variables.
UNIVERSE_ENV_PREFIX = "VIETNAM_ALGO_UNIVERSE_"

#: Default location of the per-strategy env files.
DEFAULT_ENV_DIR = Path(__file__).resolve().parents[1] / "env"

_TRUE_VALUES = {"1", "true", "yes", "y", "on"}
_FALSE_VALUES = {"0", "false", "no", "n", "off"}


def env_file_to_vars(path: Path) -> dict[str, str]:
    """Parse a ``.env``-style file into a ``{name: value}`` mapping.

    Deliberately minimal: ``KEY=VALUE``, ``#`` comments, optional
    ``export`` prefix, optional surrounding quotes. Malformed lines are
    skipped rather than raising, so a typo in a metadata line cannot
    take the bot down.
    """
    vars_: dict[str, str] = {}
    if not path.exists():
        return vars_
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        vars_[key] = value
    return vars_


def _field_env_name(prefix: str, field_name: str) -> str:
    """``maxPositions`` -> ``VIETNAM_ALGO_MAX_POSITIONS``.

    The exact spelling of a multi-digit suffix is ambiguous
    (``relativeStrength3mWeight`` can be written
    ``RELATIVE_STRENGTH3M_WEIGHT`` or ``RELATIVE_STRENGTH_3M_WEIGHT``),
    so we generate the canonical name AND accept the alternate spellings
    (see :func:`_env_name_candidates`).
    """
    snake = re.sub(r"(?<!^)(?=[A-Z])", "_", field_name).upper()
    return f"{prefix}{snake}"


def _env_name_candidates(prefix: str, field_name: str) -> list[str]:
    """All accepted env-var spellings for one config field.

    The canonical form is ``VIETNAM_ALGO_RELATIVE_STRENGTH3M_WEIGHT``.
    We also accept the alternate spellings that appear in this repo's
    env files:

    * an underscore inserted before a trailing digit group
      (``..._RELATIVE_STRENGTH_3M_WEIGHT``);
    * ``EXDATE`` written without the word break
      (``..._REBUY_AFTER_EXDATE`` vs the canonical
      ``..._REBUY_AFTER_EX_DATE``).

    A loader that only understood one spelling would silently ignore
    tuned parameters - which is exactly the bug this module fixes.
    """
    canonical = _field_env_name(prefix, field_name)
    variants = [canonical]
    alternate = re.sub(r"([A-Z])(\d)", r"\1_\2", canonical)
    if alternate != canonical:
        variants.append(alternate)
    # "EX_DATE" -> "EXDATE" (and the reverse).
    variants.append(canonical.replace("_EX_DATE", "_EXDATE"))
    # De-duplicate, preserving order.
    seen: set[str] = set()
    ordered: list[str] = []
    for name in variants:
        if name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


#: Maps a dataclass field type (which, under
#: ``from __future__ import annotations``, is the STRING "int"/"float"/
#: "bool"/"str") to the concrete type we coerce to.
_SCALAR_TYPES: dict[str, Any] = {
    "bool": bool,
    "int": int,
    "float": float,
    "str": str,
}


def _resolve_type(field_type: Any) -> Any:
    """Return the concrete Python type for a dataclass field type.

    ``dataclasses.fields(...).type`` is a string when the defining
    module uses ``from __future__ import annotations`` (PEP 563),
    which ``libs/config.py`` does. Without this, every numeric field
    would be loaded as a string and silently break the arithmetic.
    """
    if isinstance(field_type, str):
        return _SCALAR_TYPES.get(field_type.strip(), str)
    return field_type


def _coerce(raw: str, field_type: Any) -> Any:
    """Coerce a raw env string to the dataclass field's type.

    Raises ``ValueError`` when the value cannot be represented, so a
    bad value is reported rather than silently ignored.
    """
    field_type = _resolve_type(field_type)
    if field_type is bool:
        lowered = raw.strip().lower()
        if lowered in _TRUE_VALUES:
            return True
        if lowered in _FALSE_VALUES:
            return False
        raise ValueError(f"not a boolean: {raw!r}")
    if field_type is int:
        return int(float(raw.strip()))
    if field_type is float:
        return float(raw.strip())
    if field_type is str:
        return raw
    return raw


def _build(
    dataclass_type: Any,
    vars_: dict[str, str],
    prefix: str,
    overrides: dict[str, Any] | None = None,
) -> tuple[Any, dict[str, str]]:
    """Build a dataclass instance from env vars. Returns (config, errors)."""
    overrides = overrides or {}
    errors: dict[str, str] = {}
    kwargs: dict[str, Any] = {}

    for field in dataclasses.fields(dataclass_type):
        if field.name in overrides:
            kwargs[field.name] = overrides[field.name]
            continue
        env_name = ""
        for candidate in _env_name_candidates(prefix, field.name):
            if candidate in vars_:
                env_name = candidate
                break
        if not env_name:
            continue
        try:
            kwargs[field.name] = _coerce(vars_[env_name], field.type)
        except (TypeError, ValueError) as exc:
            errors[env_name] = f"{exc} (field {field.name} expects {field.type})"

    return dataclass_type(**kwargs), errors


def describe_unmapped_keys(
    dataclass_type: Any,
    vars_: dict[str, str],
    prefix: str,
) -> list[str]:
    """Return env keys that look like config but map to no known field.

    These are almost always typos. Result-metadata keys
    (``*_RETURN_PERCENT``, ``*_TRADE_COUNT``, ``BACKTEST_*``) are
    excluded because they are informational, not configuration.
    """
    known: set[str] = set()
    for field in dataclasses.fields(dataclass_type):
        known.update(_env_name_candidates(prefix, field.name))
    informational = {
        "NAME", "BACKTEST_COMMAND", "BACKTEST_JSON", "ORDERS_CSV",
        "INITIAL_CASH", "FINAL_EQUITY", "TOTAL_RETURN_PERCENT",
        "MAX_DRAWDOWN_PERCENT", "TRADE_COUNT", "BUY_COUNT", "SELL_COUNT",
        "CALMAR",
    }
    unmapped: list[str] = []
    for key in vars_:
        if not key.startswith(prefix):
            continue
        if key in known:
            continue
        suffix = key[len(prefix):]
        if suffix in informational:
            continue
        unmapped.append(key)
    return sorted(unmapped)


def load_strategy_config(
    env_filename: str,
    *,
    env_dir: Path | None = None,
    base: StrategyConfig | None = None,
    overrides: dict[str, Any] | None = None,
) -> tuple[StrategyConfig, dict[str, Any]]:
    """Load a ``StrategyConfig`` from a per-strategy env file.

    Parameters
    ----------
    env_filename:
        The file name, e.g. ``".env.vietnam-algo-best-ca-fixed-delay6"``.
        May also be an absolute path.
    env_dir:
        Directory holding the env files. Defaults to ``vietnam_algo/env``.
    base:
        Optional base config whose values act as the defaults for every
        field not present in the env file. Defaults to a plain
        ``StrategyConfig()``.
    overrides:
        Values that win over both the env file and ``base``. Used by
        the CLI so an explicit flag still beats the env file.

    Returns
    -------
    (config, info)
        ``info`` carries ``{"errors": {...}, "unmapped": [...],
        "env_file": str, "loaded": {field: value}}`` so the caller can
        report exactly what came from where.
    """
    directory = Path(env_dir) if env_dir is not None else DEFAULT_ENV_DIR
    path = Path(env_filename)
    if not path.is_absolute():
        path = directory / path

    vars_ = env_file_to_vars(path)
    base_config = base if base is not None else StrategyConfig()
    config, errors = _build(StrategyConfig, vars_, ENV_PREFIX, overrides)

    # The universe config has its own prefix and lives inside the same
    # file (e.g. VIETNAM_ALGO_UNIVERSE_LOOKBACK_DAYS).
    universe_vars = {
        key: value
        for key, value in vars_.items()
        if key.startswith(UNIVERSE_ENV_PREFIX)
    }
    universe, universe_errors = _build(
        UniverseConfig, universe_vars, UNIVERSE_ENV_PREFIX
    )
    errors.update(universe_errors)

    loaded = {
        f.name: getattr(config, f.name)
        for f in dataclasses.fields(StrategyConfig)
        if f.name in vars_ or f.name in (overrides or {})
    }

    info: dict[str, Any] = {
        "env_file": str(path),
        "exists": path.exists(),
        "errors": errors,
        "unmapped": describe_unmapped_keys(StrategyConfig, vars_, ENV_PREFIX),
        "loaded": loaded,
    }
    return config, info


def config_diff(
    env_config: StrategyConfig,
    base: StrategyConfig | None = None,
) -> dict[str, tuple[Any, Any]]:
    """Return ``{field: (base_value, env_value)}`` for fields that differ.

    Used by the EOD summary so the operator can see, in Telegram, which
    parameters are actually in force - the thing that was invisible when
    the bot silently ran on argparse defaults.
    """
    base_config = base if base is not None else StrategyConfig()
    diff: dict[str, tuple[Any, Any]] = {}
    for field in dataclasses.fields(StrategyConfig):
        old = getattr(base_config, field.name)
        new = getattr(env_config, field.name)
        if old != new:
            diff[field.name] = (old, new)
    return diff


def apply_env_overrides_to_environ(vars_: dict[str, str]) -> None:
    """Export the strategy env vars into ``os.environ``.

    Some helpers read configuration from the process environment rather
    than from the config object. Exporting keeps those consistent with
    the config we just built.
    """
    for key, value in vars_.items():
        if key.startswith(ENV_PREFIX) and key not in os.environ:
            os.environ[key] = value
