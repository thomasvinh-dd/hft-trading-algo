"""Resolve the effective ``StrategyConfig`` for the auto-trading bot.

The bug this fixes
------------------

The bot built its ``StrategyConfig`` from ``strategy_config_from_args``
(CLI argparse defaults). The per-strategy env files under
``vietnam_algo/env/`` held the *tuned* parameters but nothing read
them - a repo-wide grep for ``VIETNAM_ALGO_`` in any ``.py`` file
returned zero hits.

So the momentum bot ran with ``maxPositions=5, exitRank=20,
useVolTargeting=False, useDownsideVolatility=False,
relativeStrength3mWeight=0.0, ...`` while the operator believed it was
running the tuned config (10 positions, rank 30, vol targeting on).

Measured on the momentum backtest, same data and window:

    argparse defaults      -39.79% return, -58.96% max DD, 570 trades
    tuned env config       +32.98% return, -44.95% max DD, 660 trades

Precedence
----------

1. An **explicit CLI flag** wins (an operator debugging a strategy
   wants ``--max-positions 3`` to take effect immediately).
2. Otherwise the **env file** value wins.
3. Otherwise the **dataclass default** wins.

Detecting "explicit CLI flag"
-----------------------------

argparse cannot tell "the user passed ``--max-positions 5``" from "the
user passed nothing and 5 is the default". We compare each parsed
value against the subparser's own default; a value that differs was
explicitly supplied. That is exact for every argument whose default is
not what the user would type, and conservative (falls back to the env
file) when they coincide.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

from .config import StrategyConfig
from .strategy_env import config_diff, load_strategy_config


def config_from_cli_args(args: argparse.Namespace) -> StrategyConfig:
    """Build a ``StrategyConfig`` from the parsed CLI arguments.

    This mirrors ``main.strategy_config_from_args`` but is implemented
    here so the resolver does not have to import ``main`` (which would
    be a circular import: ``main`` imports this module).

    The mapping is mechanical - argparse ``dest`` is the snake_case of
    the config field name - so we walk the dataclass fields and read
    ``args.<dest>`` when it exists.
    """
    import dataclasses

    kwargs: dict[str, Any] = {}
    for field in dataclasses.fields(StrategyConfig):
        dest = re.sub(r"(?<!^)(?=[A-Z])", "_", field.name).lower()
        if hasattr(args, dest):
            kwargs[field.name] = getattr(args, dest)
    return StrategyConfig(**kwargs)


def find_subparser(
    parser: argparse.ArgumentParser,
    command: str,
) -> argparse.ArgumentParser | None:
    """Return the sub-parser that owns ``command``, if any.

    argparse keeps the sub-parser registry on the internal
    ``_subparsers`` action. We need the SUB-parser because only it
    knows the defaults for its own arguments - the top-level parser
    returns ``None`` for ``get_default`` on those, which would make
    every argument look explicitly supplied.

    This uses a private attribute, so it is wrapped defensively: if a
    future argparse changes the layout, we return ``None`` and the
    caller falls back to "no explicit overrides detected", which is the
    safe direction (the env file wins).
    """
    try:
        group_actions = parser._subparsers._group_actions  # type: ignore[attr-defined]
    except AttributeError:
        return None
    for action in group_actions:
        choices = getattr(action, "choices", None)
        if not choices:
            continue
        found = choices.get(command)
        if found is not None:
            return found
    return None


def explicit_cli_overrides(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
    dest_map: dict[str, str],
) -> dict[str, Any]:
    """Return ``{field_name: value}`` for CLI flags that were set.

    ``dest_map`` maps a ``StrategyConfig`` field name to the argparse
    ``dest`` that carries it (e.g. ``"maxPositions" -> "max_positions"``).
    Only arguments that differ from the parser default are returned.

    IMPORTANT: ``parser`` must be the SUB-parser that owns these
    arguments. The top-level parser does not know the sub-parser's
    defaults (``get_default`` returns ``None`` there), which would
    make every argument look "explicitly set".
    """
    overrides: dict[str, Any] = {}
    for field_name, dest in dest_map.items():
        if not hasattr(args, dest):
            continue
        value = getattr(args, dest)
        default = parser.get_default(dest)
        if default is None and value is None:
            continue
        if value != default:
            overrides[field_name] = value
    return overrides


def strategy_config_dest_map() -> dict[str, str]:
    """Map ``StrategyConfig`` field names to argparse ``dest`` names.

    The CLI uses snake_case for the dest of every ``--kebab-case``
    option, so the mapping is mechanical. It is derived from the
    config dataclass rather than hand-written, which keeps it correct
    when fields are added.
    """
    import dataclasses
    import re

    mapping: dict[str, str] = {}
    for field in dataclasses.fields(StrategyConfig):
        snake = re.sub(r"(?<!^)(?=[A-Z])", "_", field.name).lower()
        mapping[field.name] = snake
    return mapping


def resolve_strategy_config(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
    *,
    strategy_name: str = "",
    env_filename: str = "",
    env_dir: Path | None = None,
    verbose: bool = True,
) -> tuple[StrategyConfig, dict[str, Any]]:
    """Return the effective config plus a report of what was loaded.

    The env file is looked up in this order:

    1. the ``env_filename`` passed in (the adapter's own
       ``env_filename`` attribute);
    2. ``.env.{strategy_name}`` - the per-strategy convention the
       registry documents.

    If neither exists we fall back to the CLI-only config, which keeps
    every other strategy working unchanged.
    """
    dest_map = strategy_config_dest_map()
    subparser = find_subparser(parser, getattr(args, "command", "") or "")
    if subparser is not None:
        parser = subparser
    overrides = explicit_cli_overrides(args, parser, dest_map)

    candidates: list[str] = []
    if env_filename:
        candidates.append(env_filename)
    if strategy_name:
        candidates.append(f".env.{strategy_name}")

    chosen: str | None = None
    for candidate in candidates:
        path = Path(candidate)
        if not path.is_absolute():
            base = Path(env_dir) if env_dir is not None else Path(__file__).resolve().parents[1] / "env"
            path = base / candidate
        if path.exists():
            chosen = str(path)
            break

    if chosen is None:
        # No env file for this strategy: behave exactly as before, i.e.
        # build the config from whatever the CLI produced.
        config = config_from_cli_args(args)
        report = {
            "source": "cli-only",
            "env_file": "",
            "overrides": overrides,
            "errors": {},
            "unmapped": [],
            "diff": {},
        }
        if verbose:
            print(
                f"[config] {strategy_name or 'strategy'}: no env file found; "
                "using CLI/default values"
            )
        return config, report

    env_config, info = load_strategy_config(
        chosen,
        env_dir=env_dir,
        base=StrategyConfig(),
        overrides=overrides,
    )

    diff = config_diff(env_config)
    report = {
        "source": "env-file",
        "env_file": chosen,
        "overrides": overrides,
        "errors": info.get("errors", {}),
        "unmapped": info.get("unmapped", []),
        "diff": diff,
    }

    if verbose:
        print(
            f"[config] {strategy_name or 'strategy'}: loaded {chosen} "
            f"({len(diff)} tuned field(s) differ from defaults)"
        )
        for name, (old, new) in sorted(diff.items()):
            print(f"[config]   {name}: {old!r} -> {new!r}")
        if overrides:
            print(
                f"[config]   {len(overrides)} explicit CLI override(s) win: "
                + ", ".join(sorted(overrides))
            )
        for key, message in (info.get("errors") or {}).items():
            print(f"[config] ERROR {key}: {message}")
        for key in info.get("unmapped") or []:
            print(f"[config] WARNING unknown env key (ignored): {key}")
    return env_config, report
