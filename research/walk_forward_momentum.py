"""Walk-forward validation for the momentum strategy on the live DNSE data.

Why this exists
---------------

The "gold" backtest numbers that circulate in this repo (+236.95% on
FiinTrade, +215.28% on the workstation) are NOT reproducible: the
2026-09-01 verification report
(``docs/2026-09-01-dnse-vs-fiintrade-backtest.md``) re-ran the same
config on the same FiinTrade data and got +38.49%. The baseline was
captured against a specific (now-gone) universe + corporate-action
snapshot, none of which is tagged in git.

So the only number that can decide "do we turn this on live?" is an
out-of-sample number measured on the data we will actually trade
against: the DNSE data currently on the VPS.

What this script does
---------------------

Runs the REAL backtest engine (``libs.backtest.run_momentum_rotation``)
repeatedly, each time truncating the price data to a cutoff date, and
reports the equity curve sliced into calendar-year folds.

Because the engine has no date-range parameter, the truncation is done
by writing a trimmed copy of the price directory into a temp dir and
pointing the backtest at it. This is slow (the full backtest is ~6.5
minutes) but it exercises the production code path exactly - no
re-implementation of the strategy, so the result cannot drift from
what the bot would do.

Usage
-----

    python3 research/walk_forward_momentum.py \
        --config-env vietnam_algo/env/.env.vietnam-algo-best-ca-fixed-delay6 \
        --cutoffs 2020-12-31 2021-12-31 2022-12-31 2023-12-31 2024-12-31 2025-12-31 \
        --out /tmp/opencode/walk_forward

Each cutoff produces a run whose equity curve is sliced by year; the
year-over-year returns are the out-of-sample evidence.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
def config_from_env_file(env_path: Path) -> Any:
    """Build a StrategyConfig from the per-strategy env file.

    2026-12-01: this used to be a SEPARATE hardcoded copy of the env
    -> config mapping. That was a trap: any new ``StrategyConfig``
    field was silently ignored by the sweep (the drawdown brake and
    the re-entry cooldown were both missing from it), so a sweep could
    measure a different strategy from the one the bot runs.

    It now delegates to ``libs.strategy_env.load_strategy_config`` -
    the SAME loader the bot uses - so the sweep always measures the
    config that will actually run.
    """
    from vietnam_algo.libs.strategy_env import load_strategy_config

    # The loader takes a file NAME plus a directory (or an absolute
    # path). Resolve to an absolute path so the caller's working
    # directory cannot change which file is read.
    resolved = Path(env_path).resolve()
    config, info = load_strategy_config(resolved)
    if info.get("errors"):
        raise ValueError(
            f"{resolved} has invalid values: {info['errors']}"
        )
    if info.get("unmapped"):
        print(
            f"[config] WARNING: unknown env keys in {resolved.name} "
            f"(ignored): {', '.join(info['unmapped'])}"
        )
    return config


# ---------------------------------------------------------------------------
# Data preparation
# ---------------------------------------------------------------------------
def build_trimmed_data(src_data_dir: Path, dst_data_dir: Path, cutoff: str) -> int:
    """Copy the data dir, truncating every price bar after ``cutoff``.

    Returns the number of bars removed.
    """
    if dst_data_dir.exists():
        shutil.rmtree(dst_data_dir)
    dst_data_dir.mkdir(parents=True)

    # Non-price files are cheap to copy verbatim.
    for name in ("corporate_action.json", "symbols.json", "market_holidays_vn.json"):
        src = src_data_dir / name
        if src.exists():
            shutil.copy2(src, dst_data_dir / name)

    for sub in ("universe",):
        src = src_data_dir / sub
        if src.exists():
            shutil.copytree(src, dst_data_dir / sub)

    prices_src = src_data_dir / "prices"
    prices_dst = dst_data_dir / "prices"
    prices_dst.mkdir(parents=True)

    removed = 0
    for path in sorted(prices_src.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        items = payload.get("items") or payload.get("bars") or []
        keep = []
        for item in items:
            stamp = str(item.get("time") or item.get("date") or "")[:10]
            if stamp and stamp > cutoff:
                removed += 1
                continue
            keep.append(item)
        payload["items"] = keep
        payload["bars"] = keep
        payload["count"] = len(keep)
        (prices_dst / path.name).write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
    return removed


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def slice_by_year(equity_curve: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Split an equity curve into calendar-year folds.

    Each year's return is measured from the LAST equity point of the
    previous year (so a year that starts with an open position is
    valued correctly) to the last equity point of that year.
    """
    folds: dict[str, dict[str, Any]] = {}
    prev_close: float | None = None
    for point in equity_curve:
        year = str(point.get("date", ""))[:4]
        equity = float(point.get("equity", 0.0))
        if year not in folds:
            folds[year] = {
                "start_equity": prev_close if prev_close is not None else equity,
                "end_equity": equity,
                "start_date": str(point.get("date", "")),
                "end_date": str(point.get("date", "")),
            }
        else:
            folds[year]["end_equity"] = equity
            folds[year]["end_date"] = str(point.get("date", ""))
        prev_close = equity

    for year, fold in folds.items():
        start = float(fold["start_equity"])
        end = float(fold["end_equity"])
        fold["return_pct"] = ((end / start) - 1.0) * 100.0 if start > 0 else 0.0
        # In-year max drawdown, computed on the year's own points.
        fold["max_drawdown_pct"] = _max_drawdown(equity_curve, year)
        folds[year] = fold
    return folds


def _max_drawdown(equity_curve: list[dict[str, Any]], year: str) -> float:
    peak = None
    worst = 0.0
    for point in equity_curve:
        if str(point.get("date", ""))[:4] != year:
            continue
        equity = float(point.get("equity", 0.0))
        if peak is None or equity > peak:
            peak = equity
        if peak and peak > 0:
            dd = (equity / peak - 1.0) * 100.0
            if dd < worst:
                worst = dd
    return worst


def benchmark_by_year(price_table: dict[str, dict[str, Any]], folds: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Equal-weight buy&hold benchmark per year, for context.

    Uses the same universe the strategy trades (the candidate table),
    rebalanced yearly: hold equal value in every symbol at the start of
    the year, then measure the portfolio value at year end.
    """
    by_year: dict[str, list[tuple[str, float, float]]] = {}
    for symbol, rows in price_table.items():
        if not rows:
            continue
        for stamp, bar in rows.items():
            by_year.setdefault(stamp[:4], []).append((symbol, float(bar.close), float(bar.open)))

    out: dict[str, dict[str, Any]] = {}
    for year, entries in sorted(by_year.items()):
        if year not in folds:
            continue
        # Year-start close and year-end close per symbol.
        first: dict[str, float] = {}
        last: dict[str, float] = {}
        for symbol, close, _open in entries:
            if symbol not in first:
                first[symbol] = close
            last[symbol] = close
        common = set(first) & set(last)
        if not common:
            continue
        total = 0.0
        for symbol in common:
            if first[symbol] > 0:
                total += last[symbol] / first[symbol]
        avg = total / len(common)
        out[year] = {"equal_weight_return_pct": (avg - 1.0) * 100.0, "symbols": len(common)}
    return out


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="vietnam_algo/data")
    parser.add_argument(
        "--config-env",
        default="vietnam_algo/env/.env.vietnam-algo-best-ca-fixed-delay6",
    )
    parser.add_argument("--cutoffs", nargs="+", required=True)
    parser.add_argument("--out", default="/tmp/opencode/walk_forward")
    parser.add_argument("--keep-trimmed", action="store_true")
    args = parser.parse_args(argv)

    repo = REPO_ROOT
    src_data_dir = (repo / args.data_dir).resolve()
    env_path = (repo / args.config_env).resolve()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg = config_from_env_file(env_path)
    print(f"Config from {env_path.name}:")
    print(f"  maxPositions={cfg.maxPositions} exitRank={cfg.exitRank}")
    print(f"  useVolTargeting={cfg.useVolTargeting} useDownsideVol={cfg.useDownsideVolatility}")
    print(f"  rs3m={cfg.relativeStrength3mWeight} rs6m={cfg.relativeStrength6mWeight}")
    print(f"  caGuard={cfg.useCorporateActionGuard} rebuyDelay={cfg.corporateActionRebuyDelayDays}")
    print(f"  initialCash={cfg.initialCash:,.0f}\n")

    from vietnam_algo.libs.backtest import run_momentum_rotation

    summary: dict[str, Any] = {"config_env": str(env_path), "cutoffs": {}}

    for cutoff in args.cutoffs:
        print(f"=== cutoff {cutoff} ===", flush=True)
        tmp_root = Path(tempfile.mkdtemp(prefix=f"wf_{cutoff}_", dir="/tmp/opencode"))
        tmp_data = tmp_root / "data"
        started = time.time()
        try:
            removed = build_trimmed_data(src_data_dir, tmp_data, cutoff)
            print(f"  trimmed {removed:,} bars after {cutoff} ({time.time()-started:.0f}s)", flush=True)

            run_started = time.time()
            result = run_momentum_rotation(tmp_data, "liquid_stocks", cfg)
            elapsed = time.time() - run_started
            print(f"  backtest done in {elapsed/60:.1f} min", flush=True)

            curve = list(result.equityCurve)
            folds = slice_by_year(curve)
            metrics = dict(result.metrics)

            payload = {
                "cutoff": cutoff,
                "elapsed_seconds": round(elapsed, 1),
                "metrics": metrics,
                "folds_by_year": folds,
            }
            (out_dir / f"cutoff_{cutoff}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8",
            )
            summary["cutoffs"][cutoff] = {
                "metrics": metrics,
                "folds_by_year": folds,
            }

            print(f"  totalReturn={metrics.get('totalReturnPercent')} "
                  f"maxDD={metrics.get('maxDrawdownPercent')} "
                  f"trades={metrics.get('tradeCount')}")
            for year, fold in sorted(folds.items()):
                print(f"    {year}: ret={fold['return_pct']:+8.2f}%  dd={fold['max_drawdown_pct']:+7.2f}%  "
                      f"({fold['start_date']} -> {fold['end_date']})")
        finally:
            if not args.keep_trimmed:
                shutil.rmtree(tmp_root, ignore_errors=True)

    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(f"\nWrote {out_dir/'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
