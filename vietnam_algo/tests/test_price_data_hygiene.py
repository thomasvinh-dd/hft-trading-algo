"""Data-hygiene tests for the price directory.

The 2026-11-30 cleanup
-----------------------

The price directory carried 2,081 files of which 14 still came from the
legacy ``vietnamfinance.vn`` fetcher while the other 2,067 came from
the DNSE OpenAPI:

    BCG BCR C21 DAN DVT FUCTVGF3 NDF RCD RDP TAN TMW VE2 VE8 VTS

All 14 ended on 2026-08-13 (stale by ~3.5 months) and the DNSE
OpenAPI rejects every one of them:

    [1/14] BCG failed: DNSE GET /price/ohlc -> HTTP 400
            {"code":"BAD_REQUEST","message":"invalid symbol"}

They are delisted / no longer in DNSE's instrument list, so they
cannot be refreshed.

Impact on the backtest was ZERO, and this test locks that in: none of
the 14 appears in ``symbols.json``, and ``build_candidate_price_table``
iterates the METADATA, not the price directory, so a price file
without a metadata entry is never loaded. The candidate table was
1,988 symbols before the cleanup and 1,988 after.

The tests below guard the two properties that matter:
  1. every price file comes from one source (no mixed bases);
  2. every price file has a metadata entry (no orphan files).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from vietnam_algo.libs.universe import build_candidate_price_table, load_symbol_metadata

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
PRICES_DIR = DATA_DIR / "prices"

#: The legacy tickers removed on 2026-11-30. DNSE rejects all of them.
LEGACY_VIETNAMFINANCE_SYMBOLS = {
    "BCG", "BCR", "C21", "DAN", "DVT", "FUCTVGF3", "NDF",
    "RCD", "RDP", "TAN", "TMW", "VE2", "VE8", "VTS",
}

#: Price files with no ``symbols.json`` entry. These are the DNSE
#: warrants / rights (which ``symbols.json`` does not carry - it only
#: lists equities) plus six delisted tickers. None of them reaches the
#: candidate price table, so they cannot affect a backtest, but the set
#: is pinned so a NEW orphan is noticed.
KNOWN_ORPHAN_PRICE_FILES = {
    # Warrants / rights.
    "CACB2516", "CACB2608", "CACB2609",
    "CFPT2532", "CFPT2613", "CFPT2616",
    "CHDB2604", "CHDB2606",
    "CHPG2540", "CHPG2604", "CHPG2614", "CHPG2619", "CHPG2621",
    "CLPB2605",
    "CMBB2522", "CMBB2604",
    "CMSN2610", "CMSN2614",
    "CMWG2526", "CMWG2604",
    "CSHB2608", "CSHB2609", "CSHB2610",
    "CSSB2605", "CSSB2607",
    "CSTB2536", "CSTB2604", "CSTB2609", "CSTB2612", "CSTB2614",
    "CTCB2522", "CTCB2601",
    "CTPB2608",
    "CVHM2523", "CVHM2613",
    "CVIC2515", "CVIC2602", "CVIC2606",
    "CVJC2602", "CVJC2604",
    "CVNM2607", "CVNM2609",
    "CVPB2531", "CVPB2610", "CVPB2613",
    "CVRE2525", "CVRE2605",
    # Delisted / unlisted tickers.
    "DAG", "MHL", "NGC", "PID", "PSH", "SLD",
}


def _price_files() -> list[Path]:
    if not PRICES_DIR.exists():
        pytest.skip("price directory not present in this checkout")
    return sorted(PRICES_DIR.glob("*.json"))


def test_every_price_file_comes_from_the_same_source() -> None:
    """A mixed-source directory means mixed price bases.

    The 14 legacy files used absolute VND from vietnamfinance.vn while
    the DNSE files use the OpenAPI's kVND scaled by 1000 at parse time
    (``libs/data.py:parse_price_bars``). Mixing them means a symbol's
    history can change basis mid-series, which corrupts the momentum
    ratio - the exact failure mode documented in
    ``docs/2026-09-01-dnse-raw-vs-adjusted-investigation.md``.
    """
    files = _price_files()
    if not files:
        pytest.skip("no price files")

    sources: dict[str, list[str]] = {}
    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # pragma: no cover - corrupt file
            pytest.fail(f"{path.name} is not valid JSON: {exc}")
        source = str(payload.get("source", ""))
        sources.setdefault(source, []).append(path.stem)

    assert len(sources) == 1, (
        "the price directory mixes sources: "
        + "; ".join(
            f"{source} ({len(names)} files: {', '.join(sorted(names)[:6])})"
            for source, names in sorted(sources.items())
        )
    )


def test_no_legacy_vietnamfinance_price_files_remain() -> None:
    files = _price_files()
    if not files:
        pytest.skip("no price files")

    legacy = []
    for path in files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if "vietnamfinance" in str(payload.get("source", "")):
            legacy.append(path.stem)

    assert not legacy, (
        "legacy vietnamfinance.vn price files are back: "
        + ", ".join(sorted(legacy))
    )


def test_every_price_file_has_a_metadata_entry_or_is_a_known_orphan() -> None:
    """A price file with no metadata entry is never read by the backtest.

    ``build_candidate_price_table`` iterates ``symbols.json`` and loads
    the price file for each metadata entry, so a price file without a
    metadata entry cannot reach the strategy. It is harmless dead
    weight - but it is also a place where a stale, differently-based
    file could hide, which is why the set is pinned rather than left
    open-ended.

    The known orphans are:
      * 47 warrants / rights (``CACB2516``, ``CFPT2532``, ...) - DNSE
        lists these but ``symbols.json`` only carries equities;
      * 6 delisted or unlisted tickers (``DAG``, ``MHL``, ``NGC``,
        ``PID``, ``PSH``, ``SLD``).

    All of them are excluded from the candidate table, which the next
    test verifies.
    """
    files = _price_files()
    if not files:
        pytest.skip("no price files")

    metadata = load_symbol_metadata(DATA_DIR)
    orphans = sorted(
        path.stem for path in files if path.stem.upper() not in metadata
    )

    unexpected = sorted(set(orphans) - KNOWN_ORPHAN_PRICE_FILES)
    assert not unexpected, (
        "new price files with no symbols.json entry: "
        + ", ".join(unexpected)
        + ". If they are delisted, remove them; if they are new, sync "
          "symbols.json so the strategy can see them."
    )


def test_the_removed_legacy_symbols_are_not_tradable_on_dnse() -> None:
    """Document WHY the 14 were removed rather than refreshed.

    DNSE answers ``invalid symbol`` for all of them, so there is no
    DNSE-sourced history to replace the legacy files with. Keeping the
    legacy files would mean keeping a second price basis in the tree.
    """
    metadata = load_symbol_metadata(DATA_DIR)
    still_listed = sorted(
        symbol for symbol in LEGACY_VIETNAMFINANCE_SYMBOLS
        if symbol in metadata
    )
    assert not still_listed, (
        "these delisted tickers are back in symbols.json - re-check "
        "whether DNSE can serve them: " + ", ".join(still_listed)
    )


def test_candidate_price_table_does_not_grow_from_orphan_files() -> None:
    """The candidate table is driven by metadata, not by the directory."""
    if not PRICES_DIR.exists():
        pytest.skip("price directory not present in this checkout")

    table = build_candidate_price_table(DATA_DIR)
    metadata = load_symbol_metadata(DATA_DIR)

    # Every candidate has metadata; no orphan file sneaks in.
    for symbol in table:
        assert symbol in metadata, f"{symbol} is in the price table but not in symbols.json"

    # And the delisted tickers are absent.
    for symbol in LEGACY_VIETNAMFINANCE_SYMBOLS:
        assert symbol not in table


def test_price_files_are_not_empty() -> None:
    """An empty or bar-less price file silently drops a symbol."""
    files = _price_files()
    if not files:
        pytest.skip("no price files")

    empty: list[str] = []
    for path in files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        items = payload.get("items") or payload.get("bars") or []
        if not items:
            empty.append(path.stem)

    assert not empty, (
        "price files with no bars (the symbol is dropped from the "
        "universe): " + ", ".join(sorted(empty))
    )
