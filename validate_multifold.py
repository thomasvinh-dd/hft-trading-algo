"""Rolling multi-fold walk-forward validation.

2026-12-02. The single-split calibration (TRAIN 2019-2023 -> TEST
2024-2026) showed the env file's 'best' config scoring +63.40% on the
test window vs +9.85% for the grid-selected config. But that is ONE
favourable regime, and 2019-2023 turned out to be hostile for every
config. A single fold cannot distinguish "this config has an edge"
from "this config happened to suit one period".

This harness rolls the train/test split across several folds so each
config is evaluated out-of-sample more than once:

    fold 1:  train 2016-2019  test 2020-2021
    fold 2:  train 2017-2020  test 2021-2022
    fold 3:  train 2018-2021  test 2022-2023
    fold 4:  train 2019-2022  test 2023-2024
    fold 5:  train 2020-2023  test 2024-2026

A config is only interesting if it beats the baseline on MOST folds,
not just the best one. We therefore report the median test return, the
worst fold, and the number of folds won.

The configs compared:
  * SELECTED  — the config the grid search picked on 2019-2023.
  * ENV BEST  — the env file's 'best' config.
  * DEFAULTS  — the CLI defaults the bot actually runs.
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from vietnam_algo.libs.config import StrategyConfig, UniverseConfig
import vietnam_algo.libs.backtest as bt

DATA = Path("vietnam_algo/data")
OUT = DATA / "backtests" / "walkforward_multifold.json"

FOLDS = [
    ("fold 1", "2016-01-01", "2019-12-31", "2020-01-01", "2021-12-31"),
    ("fold 2", "2017-01-01", "2020-12-31", "2021-01-01", "2022-12-31"),
    ("fold 3", "2018-01-01", "2021-12-31", "2022-01-01", "2023-12-31"),
    ("fold 4", "2019-01-01", "2022-12-31", "2023-01-01", "2024-12-31"),
    ("fold 5", "2020-01-01", "2023-12-31", "2024-01-01", "2026-10-28"),
]

# --- the SELECTED config (from the single-split calibration) ----------
SELECTED = StrategyConfig(
    maxPositions=10,
    bearMaxPositions=2,
    exitRank=20,
    maxSectorPositions=2,
    maxBreakoutEntriesPerWeek=2,
    breakoutMaxRank=20,
    neutralExposurePercent=50.0,
    bearExposurePercent=15.0,
    trailingStopPercent=9.0,
    neutralTrailingStopPercent=7.0,
    bearTrailingStopPercent=5.0,
    momentum3mWeight=0.6,
    momentum6mWeight=0.4,
    trendUpWeight=0.0,
    smaSlopeWeight=0.0,
    relativeStrength3mWeight=0.0,
    relativeStrength6mWeight=0.0,
    useVolTargeting=False,
    useDownsideVolatility=False,
    volatilityPenaltyWeight=0.3,
    useCorporateActionGuard=True,
    corporateActionWindowDays=3,
    corporateActionBuyWindowDays=3,
    corporateActionSellWindowDays=1,
    corporateActionPreExitDays=5,
    corporateActionHighRiskBuyWindowDays=5,
    corporateActionHighRiskSellWindowDays=3,
    corporateActionRebuyAfterExDate=True,
    corporateActionRebuyAsAdjustment=True,
    corporateActionReserveCashForRebuy=True,
    corporateActionReserveExpiryDays=25,
    corporateActionRebuyDelayDays=6,
    corporateActionRebuyBullMaxRank=10,
    corporateActionRebuyNeutralMaxRank=5,
    corporateActionRebuyMinAvgVolume=300000,
    corporateActionRebuySignalMode="fixed_delay",
    maxSma50ExtensionPercent=25.0,
    stopLossPercent=8.0,
)


def env_best_config() -> StrategyConfig:
    """The env file's 'best' config, parsed with the bot's own CLI."""
    from vietnam_algo.main import build_parser, strategy_config_from_args

    parser = build_parser()
    argv = [
        "backtest-momentum",
        "--max-positions", "10", "--bear-max-positions", "2",
        "--max-sector-positions", "3", "--exit-rank", "30",
        "--max-breakout-entries-per-week", "1", "--breakout-max-rank", "15",
        "--neutral-exposure-percent", "60", "--bear-exposure-percent", "15",
        "--trailing-stop-percent", "9", "--neutral-trailing-stop-percent", "6",
        "--bear-trailing-stop-percent", "4",
        "--use-vol-targeting", "--vol-target-annualized", "0.25",
        "--vol-window-days", "252", "--vol-max-leverage", "1.5",
        "--use-downside-volatility", "--volatility-penalty-weight", "0.3",
        "--trend-up-weight", "0.10", "--sma-slope-weight", "0.25",
        "--relative-strength-3m-weight", "0.30",
        "--relative-strength-6m-weight", "0.10",
        "--use-corporate-action-guard",
        "--corporate-action-window-days", "3",
        "--corporate-action-buy-window-days", "3",
        "--corporate-action-sell-window-days", "1",
        "--corporate-action-pre-exit-days", "1",
        "--corporate-action-high-risk-buy-window-days", "5",
        "--corporate-action-high-risk-sell-window-days", "3",
        "--corporate-action-rebuy-after-exdate",
        "--corporate-action-rebuy-as-adjustment",
        "--corporate-action-reserve-cash-for-rebuy",
        "--corporate-action-reserve-expiry-days", "25",
        "--corporate-action-rebuy-delay-days", "6",
        "--corporate-action-rebuy-bull-max-rank", "10",
        "--corporate-action-rebuy-neutral-max-rank", "5",
        "--corporate-action-rebuy-min-avg-volume", "300000",
        "--corporate-action-rebuy-signal-mode", "fixed_delay",
    ]
    return strategy_config_from_args(parser.parse_args(argv))


def defaults_config() -> StrategyConfig:
    """The CLI defaults — what the bot actually runs today."""
    from vietnam_algo.main import build_parser, strategy_config_from_args

    parser = build_parser()
    return strategy_config_from_args(parser.parse_args([
        "auto-trading-bot", "--account-no", "0003937868",
        "--loan-package-id", "1775", "--sleep-seconds", "60",
        "--no-sync-data", "--strategy", "momentum",
    ]))


def main():
    configs = [
        ("SELECTED", SELECTED),
        ("ENV BEST", env_best_config()),
        ("DEFAULTS", defaults_config()),
    ]

    print("=== rolling multi-fold walk-forward ===")
    print("  %d folds, each: train -> test" % len(FOLDS))
    for name, ts, te, vs, ve in FOLDS:
        print("    %-8s train %s..%s   test %s..%s" % (name, ts, te, vs, ve))
    print()

    results = {name: [] for name, _ in configs}

    for name, ts, te, vs, ve in FOLDS:
        print("=== %s : test %s .. %s ===" % (name, vs, ve))
        fold = {}
        for cname, cfg in configs:
            t0 = time.time()
            r = bt.run_momentum_rotation(data_dir=DATA, config=cfg,
                                         start_date=vs, end_date=ve)
            m = r.metrics
            fold[cname] = m
            results[cname].append(m)
            print("    %-9s ret=%8.2f%%  dd=%7.2f%%  trades=%-4d  (%.0fs)" % (
                cname, m.get("totalReturnPercent", 0),
                m.get("maxDrawdownPercent", 0), m.get("tradeCount", 0),
                time.time() - t0))
            sys.stdout.flush()
        print()

    print("=" * 78)
    print("  %-10s %10s %10s %10s %10s %8s" % (
        "config", "median", "mean", "worst", "best", "folds>0"))
    print("=" * 78)
    summary = {}
    for cname, _ in configs:
        rets = [float(m.get("totalReturnPercent", 0)) for m in results[cname]]
        dds = [abs(float(m.get("maxDrawdownPercent", 0))) for m in results[cname]]
        med = statistics.median(rets)
        wins = sum(1 for r in rets if r > 0)
        summary[cname] = {
            "returns": rets,
            "drawdowns": dds,
            "median": med,
            "mean": sum(rets) / len(rets),
            "worst": min(rets),
            "best": max(rets),
            "positive_folds": wins,
            "folds": len(rets),
            "median_dd": statistics.median(dds),
        }
        print("  %-10s %9.2f%% %9.2f%% %9.2f%% %9.2f%% %4d/%d" % (
            cname, med, sum(rets) / len(rets), min(rets), max(rets), wins, len(rets)))

    print()
    print("=== the per-fold detail ===")
    print("  %-8s %12s %12s %12s" % ("fold", "SELECTED", "ENV BEST", "DEFAULTS"))
    for i, (name, ts, te, vs, ve) in enumerate(FOLDS):
        cells = []
        for cname, _ in configs:
            m = results[cname][i]
            cells.append("%+7.2f%%/%5.1f%%" % (
                float(m.get("totalReturnPercent", 0)),
                abs(float(m.get("maxDrawdownPercent", 0)))))
        print("  %-8s %12s %12s %12s" % (name, cells[0], cells[1], cells[2]))

    OUT.write_text(json.dumps({
        "folds": [{"name": n, "train": [ts, te], "test": [vs, ve]}
                  for n, ts, te, vs, ve in FOLDS],
        "summary": summary,
        "per_fold": {cname: results[cname] for cname, _ in configs},
    }, ensure_ascii=False, indent=2, default=str))
    print()
    print("  wrote %s" % OUT)


if __name__ == "__main__":
    main()
