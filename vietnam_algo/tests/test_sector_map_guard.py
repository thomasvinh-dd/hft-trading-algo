"""Regression tests for the degenerate-sector-map defect.

The bug
-------

``symbols.json`` is fetched from the DNSE instruments endpoint, which
does not carry sector data - every one of the 2,030 records has
``"sectorName": null``.

``symbol_sector_map`` therefore mapped every symbol to the literal
string ``"unknown"``, and ``maxSectorPositions`` was then applied to
that ONE bucket:

    if sector_counts.get(sector, 0) >= config.maxSectorPositions:
        continue

``sector_counts["unknown"]`` is the number of positions held, so the
check became "are 3+ positions held?" - regardless of which symbol, and
regardless of ``maxPositions``.

With the tuned config (``maxPositions=10``, ``maxSectorPositions=3``)
the book could never hold more than **3 positions**, and
``maxPositions`` was dead code.

Measured impact (full backtest, same data):

    with the sector cap    +23.00% return, -32.20% max DD,  660 trades
    without the cap        +38.50% return, -40.53% max DD, 1586 trades
    average exposure 2020   28.4% -> 59.8%

All SIX backtest strategies were affected, and the sector-rotation
strategies had every symbol in one "top sector", so their sector logic
was meaningless.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from vietnam_algo.libs.sector_map import (
    UNKNOWN_SECTOR,
    load_sector_map,
    sector_limit_active,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "vietnam_algo/data"


# ---------------------------------------------------------------------------
# the map
# ---------------------------------------------------------------------------
def test_the_degenerate_map_is_not_usable() -> None:
    if not (DATA_DIR / "symbols.json").exists():
        pytest.skip("symbols.json not present in this checkout")

    sector_map = load_sector_map(DATA_DIR)
    assert sector_map.usable is False, (
        "the sector map reports itself usable even though every symbol "
        "is in one 'unknown' bucket"
    )
    assert sector_limit_active(sector_map) is False


def test_a_real_sector_map_is_usable(tmp_path: Path) -> None:
    """A map with named sectors must enable the limit."""
    (tmp_path / "symbols.json").write_text(
        json.dumps({
            "items": [
                {"ticker": "FPT", "sectorName": "Technology"},
                {"ticker": "VCB", "sectorName": "Banks"},
                {"ticker": "HPG", "sectorName": "Materials"},
            ],
        }),
        encoding="utf-8",
    )
    sector_map = load_sector_map(tmp_path)
    assert sector_map.usable is True
    assert sector_limit_active(sector_map) is True
    assert sector_map.get("fpt") == "Technology"


def test_an_override_file_supplies_real_sectors(tmp_path: Path) -> None:
    """Real sector data can be supplied without a code change."""
    (tmp_path / "symbols.json").write_text(
        json.dumps({
            "items": [
                {"ticker": "FPT", "sectorName": None},
                {"ticker": "VCB", "sectorName": None},
            ],
        }),
        encoding="utf-8",
    )
    (tmp_path / "sectors.json").write_text(
        json.dumps({"FPT": "Technology", "VCB": "Banks"}),
        encoding="utf-8",
    )
    sector_map = load_sector_map(tmp_path)
    assert sector_map.usable is True
    assert sector_map.get("FPT") == "Technology"
    assert sector_map.get("VCB") == "Banks"


def test_a_single_named_sector_is_still_not_usable(tmp_path: Path) -> None:
    """One sector means the limit would cap the whole book again."""
    (tmp_path / "symbols.json").write_text(
        json.dumps({
            "items": [
                {"ticker": "FPT", "sectorName": None},
                {"ticker": "VCB", "sectorName": None},
            ],
        }),
        encoding="utf-8",
    )
    (tmp_path / "sectors.json").write_text(
        json.dumps({"FPT": "Tech", "VCB": "Tech"}),
        encoding="utf-8",
    )
    sector_map = load_sector_map(tmp_path)
    assert sector_map.usable is False, (
        "a single sector would make the per-sector limit cap the whole book"
    )


def test_unknown_symbols_fall_back_to_the_unknown_bucket() -> None:
    sector_map = load_sector_map(DATA_DIR)
    assert sector_map.get("NOT_A_SYMBOL") == UNKNOWN_SECTOR


# ---------------------------------------------------------------------------
# the strategy code must respect the flag
# ---------------------------------------------------------------------------
def test_every_strategy_guards_the_sector_limit() -> None:
    """Each strategy that uses ``maxSectorPositions`` must gate it."""
    import inspect
    import re

    from vietnam_algo.libs import backtest

    source = inspect.getsource(backtest)
    # Every use of maxSectorPositions in an entry/exit gate must be
    # preceded by the sector_limit_active check on the same line.
    unguarded = []
    for line in source.splitlines():
        if "maxSectorPositions" in line and "sector_limit_active" not in line:
            # Allow the docstring/comment mentions.
            stripped = line.strip()
            if stripped.startswith("#") or stripped.startswith('"') or stripped.startswith("``"):
                continue
            if "maxSectorPositions: int" in stripped:
                continue
            unguarded.append(stripped)
    assert not unguarded, (
        "these maxSectorPositions checks are not guarded by "
        "sector_limit_active:\n  " + "\n  ".join(unguarded)
    )


def test_each_strategy_defines_the_flag() -> None:
    import inspect
    import re

    from vietnam_algo.libs import backtest

    source = inspect.getsource(backtest)
    functions = re.split(r"(?m)^def ", source)
    strategies = [
        part for part in functions
        if "maxSectorPositions" in part and part.startswith("run_")
    ]
    # Five strategies use the sector limit. ``run_market_regime_benchmark``
    # is a benchmark that holds the whole universe, so it has no
    # position cap at all.
    assert len(strategies) == 5, f"expected 5 strategies, found {len(strategies)}"
    for part in strategies:
        name = part.split("(")[0]
        assert "sector_limit_active = sector_limit_is_active(data_dir)" in part, (
            f"{name} uses maxSectorPositions but does not define the guard"
        )
