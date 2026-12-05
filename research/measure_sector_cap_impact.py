"""Measure the impact of the sector-position cap when sectors are unknown.

The bug
-------

``symbols.json`` has ``"sectorName": null`` for ALL 2,030 symbols
(fetched from the DNSE instruments endpoint, which does not carry
sector data). ``libs.backtest.symbol_sector_map`` therefore maps every
symbol to the literal string ``"unknown"``.

``maxSectorPositions`` is then applied to that single bucket: the
sector count for ``"unknown"`` equals the number of positions held, so
the cap binds at ``maxSectorPositions`` positions REGARDLESS of
``maxPositions``.

With the tuned config (``maxPositions=10``, ``maxSectorPositions=3``)
the book can never hold more than **3 positions**. ``maxPositions`` is
dead code. That directly explains the measured average exposure of
13-43% of equity and the strategy holding a fraction of the book
through strong rallies.

This script measures the exposure and the per-year returns with the
sector cap effectively removed, so the cost of the bug is visible in
numbers.

Usage
-----

    python3 research/measure_sector_cap_impact.py
"""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.walk_forward_momentum import config_from_env_file  # noqa: E402


def _exposure_by_year(curve: list[dict]) -> dict[str, float]:
    out: dict[str, list[float]] = {}
    for point in curve:
        year = str(point.get("date", ""))[:4]
        equity = float(point.get("equity", 0.0))
        positions_value = float(point.get("positionsValue", 0.0))
        if equity > 0:
            out.setdefault(year, []).append(positions_value / equity)
    return {year: sum(values) / len(values) for year, values in out.items()}


def main() -> int:
    from vietnam_algo.libs.backtest import run_momentum_rotation

    data_dir = REPO_ROOT / "vietnam_algo/data"
    env_path = REPO_ROOT / "vietnam_algo/env/.env.vietnam-algo-best-ca-fixed-delay6"
    base = config_from_env_file(env_path)

    print(f"base: maxPositions={base.maxPositions} "
          f"maxSectorPositions={base.maxSectorPositions} "
          f"exitRank={base.exitRank}")

    # Show the sector map is degenerate.
    from vietnam_algo.libs.backtest import symbol_sector_map
    from collections import Counter

    sectors = symbol_sector_map(data_dir)
    counts = Counter(sectors.values())
    print(f"sector map: {len(sectors)} symbols, {len(counts)} distinct sectors "
          f"-> {counts.most_common(3)}")
    if len(counts) == 1:
        print("  ** DEGENERATE: every symbol is in one bucket, so "
              "maxSectorPositions caps the WHOLE book **")

    print("\n=== RUNNING WITH THE SECTOR CAP (current behaviour) ===")
    print("(this takes a few minutes)")
    current = run_momentum_rotation(data_dir, "liquid_stocks", base)
    cur_exp = _exposure_by_year(current.equityCurve)
    cur_metrics = dict(current.metrics)

    print("=== RUNNING WITHOUT THE SECTOR CAP ===")
    print("(a high value removes the limit; 0 would block EVERY entry "
          "because the check is '>= maxSectorPositions')")
    no_sector = replace(base, maxSectorPositions=999)
    relaxed = run_momentum_rotation(data_dir, "liquid_stocks", no_sector)
    rel_exp = _exposure_by_year(relaxed.equityCurve)
    rel_metrics = dict(relaxed.metrics)

    print("\n=== RESULT ===")
    print(f"{'':28} {'withSectorCap':>14} {'noSectorCap':>13}")
    print(f"{'totalReturnPercent':28} {cur_metrics.get('totalReturnPercent'):>14.2f} "
          f"{rel_metrics.get('totalReturnPercent'):>13.2f}")
    print(f"{'maxDrawdownPercent':28} {cur_metrics.get('maxDrawdownPercent'):>14.2f} "
          f"{rel_metrics.get('maxDrawdownPercent'):>13.2f}")
    print(f"{'tradeCount':28} {cur_metrics.get('tradeCount'):>14} "
          f"{rel_metrics.get('tradeCount'):>13}")
    print()
    print(f"{'year':6} {'exp% cap':>9} {'exp% none':>10} {'delta':>8}")
    for year in sorted(cur_exp):
        c = cur_exp[year] * 100
        r = rel_exp.get(year, 0.0) * 100
        print(f"{year:6} {c:>8.1f}% {r:>9.1f}% {r - c:>+7.1f}pp")

    out = {
        "with_sector_cap": {
            "metrics": cur_metrics,
            "exposure_by_year": cur_exp,
        },
        "without_sector_cap": {
            "metrics": rel_metrics,
            "exposure_by_year": rel_exp,
        },
    }
    path = Path("/tmp/opencode/sector_cap_impact.json")
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"\nWrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
