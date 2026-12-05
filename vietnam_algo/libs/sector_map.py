"""Sector metadata for the strategy engine.

The bug this fixes
------------------

``symbols.json`` is fetched from the DNSE instruments endpoint, which
does NOT carry sector data: every one of the 2,030 records has
``"sectorName": null``.

``libs.backtest.symbol_sector_map`` therefore mapped every symbol to
the literal string ``"unknown"``. That single degenerate bucket then
interacted with ``maxSectorPositions`` like this:

    if sector_counts.get(sector, 0) >= config.maxSectorPositions:
        continue

``sector_counts["unknown"]`` is the number of positions held, so the
check became "are 3+ positions held?" — regardless of which symbol or
what ``maxPositions`` said. With the tuned config
(``maxPositions=10``, ``maxSectorPositions=3``) the book could never
hold more than **3 positions**, and ``maxPositions`` was dead code.

Measured impact (full backtest, same data):

    with the sector cap    +23.00% return, -32.20% max DD,  660 trades
    without the cap        +38.50% return, -40.53% max DD, 1586 trades
    average exposure       28.4% -> 59.8% (2020)

The same defect silently capped ALL SIX backtest strategies, and the
sector-rotation strategies (``run_sector_momentum``,
``run_hybrid_momentum_breakout_sector``) had every symbol in one
"top sector", so their sector logic was meaningless.

The fix
-------

The sector LIMIT must only apply when the sector data is real. This
module provides:

* :func:`sector_map` - the symbol -> sector map, plus a flag saying
  whether the data is usable;
* :func:`sector_limit_active` - False when the data is degenerate, so
  callers skip the limit instead of applying it to one bucket.

:func:`load_sector_map` also accepts an override file so real sector
data can be supplied later without a code change.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

#: The bucket name used when a symbol has no sector. Every symbol that
#: shares this name is counted as ONE sector, which is why the limit
#: must be disabled when this is the only bucket present.
UNKNOWN_SECTOR = "unknown"

#: Optional file with real sector data, mapping ticker -> sector name.
#: Format: ``{"FPT": "Technology", "VCB": "Banks", ...}``
DEFAULT_SECTOR_OVERRIDE = Path(__file__).resolve().parents[1] / "data" / "sectors.json"


@dataclass(frozen=True)
class SectorMap:
    """The symbol -> sector mapping and whether it can be trusted."""

    #: symbol -> sector name
    by_symbol: dict[str, str]
    #: True when the map has REAL sector data (more than one bucket and
    #: at least one symbol with a named sector).
    usable: bool
    #: Where the data came from, for the log line.
    source: str = ""

    def get(self, symbol: str) -> str:
        return self.by_symbol.get(symbol.upper(), UNKNOWN_SECTOR)


def load_sector_map(
    data_dir: Path,
    override_path: Path | None = None,
) -> SectorMap:
    """Build the sector map for the universe.

    Order of precedence:

    1. ``data_dir/sectors.json`` - an explicit override file;
    2. ``vietnam_algo/data/sectors.json`` - the repo-level override;
    3. ``symbols.json``'s ``sectorName`` field (currently always null).

    A map is ``usable`` only when it has at least two distinct sectors
    AND at least one symbol with a real (non-``"unknown"``) name. That
    is the condition under which a per-sector limit means anything.
    """
    metadata = load_symbol_metadata(data_dir)
    by_symbol: dict[str, str] = {
        symbol: str(item.get("sectorName") or UNKNOWN_SECTOR)
        for symbol, item in metadata.items()
    }
    source = "symbols.json"

    for candidate in (
        (override_path if override_path is not None else data_dir / "sectors.json"),
        DEFAULT_SECTOR_OVERRIDE,
    ):
        if candidate and Path(candidate).exists():
            try:
                payload = json.loads(Path(candidate).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            raw = payload.get("sectors") if isinstance(payload, dict) else None
            if not isinstance(raw, dict):
                raw = payload if isinstance(payload, dict) else {}
            named = {
                str(k).upper(): str(v)
                for k, v in raw.items()
                if str(v).strip() and str(v).strip() != UNKNOWN_SECTOR
            }
            if named:
                for symbol, sector in named.items():
                    by_symbol[symbol] = sector
                source = str(candidate)
                break

    named_count = sum(
        1 for sector in by_symbol.values() if sector != UNKNOWN_SECTOR
    )
    distinct = len(set(by_symbol.values()))
    usable = named_count > 0 and distinct > 1

    return SectorMap(by_symbol=by_symbol, usable=usable, source=source)


def sector_limit_active(sector_map: SectorMap) -> bool:
    """Should the per-sector position limit be applied?

    False when the sector data is degenerate. Applying a per-sector
    limit to a single ``"unknown"`` bucket caps the WHOLE book, which
    is what silently reduced this strategy to 3 positions.
    """
    return sector_map.usable


def load_symbol_metadata(data_dir: Path) -> dict[str, dict[str, object]]:
    """The symbol metadata (``symbols.json``) keyed by ticker."""
    from .data import read_json

    payload = read_json(Path(data_dir) / "symbols.json")
    return {
        str(item["ticker"]).upper(): item
        for item in payload.get("items", [])
        if item.get("ticker")
    }
