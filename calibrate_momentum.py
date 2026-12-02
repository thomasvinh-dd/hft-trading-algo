"""Walk-forward calibration for the momentum strategy.

WHY THIS EXISTS
---------------
The strategy's headline number (+236.95%) was produced on 2026-08-22
against a 645-symbol, 2019-2026 price dataset. The price source has
since changed (vietnamfinance.vn -> DNSE OpenAPI) and the symbol
universe tripled, so that number is not reproducible. The config has
to be re-calibrated against the CURRENT data, and — more importantly —
validated OUT OF SAMPLE.

METHOD
------
Split the data into windows:

    TRAIN : 2019-01-01 .. 2023-12-31   (used to pick the config)
    TEST  : 2024-01-01 .. 2026-10-28   (never used to pick it)

A grid of candidate configs is scored on TRAIN. The best is then run
on TEST. If the TEST number is close to the TRAIN number, the edge is
real. If TEST collapses, the config was overfitted.

Because a full backtest takes ~6 minutes, the search is done in
stages over a coarse grid, and the candidates are ranked by a risk
adjusted score rather than raw return.

SCORE
-----
    score = return - 1.5 * |max_drawdown|

Raw return alone picks configs that win big and then lose everything;
penalising the drawdown keeps the search in the region a live trader
could actually hold.
"""
from __future__ import annotations

import itertools
import json
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from vietnam_algo.libs.config import StrategyConfig
import vietnam_algo.libs.backtest as bt

DATA = Path("vietnam_algo/data")
RESULTS = Path("vietnam_algo/data/backtests")

TRAIN_START, TRAIN_END = "2019-01-01", "2023-12-31"
TEST_START, TEST_END = "2024-01-01", "2026-10-28"

DRAWDOWN_PENALTY = 1.5


def score(metrics: dict) -> float:
    ret = float(metrics.get("totalReturnPercent", 0.0))
    dd = abs(float(metrics.get("maxDrawdownPercent", 0.0)))
    return ret - DRAWDOWN_PENALTY * dd


def run(cfg: StrategyConfig, start: str, end: str, label: str):
    t0 = time.time()
    r = bt.run_momentum_rotation(data_dir=DATA, config=cfg,
                                 start_date=start, end_date=end)
    m = r.metrics
    s = score(m)
    print("  %-46s ret=%8.2f%%  dd=%7.2f%%  score=%8.2f  trades=%-4d (%.0fs)" % (
        label, m.get("totalReturnPercent", 0), m.get("maxDrawdownPercent", 0),
        s, m.get("tradeCount", 0), time.time() - t0))
    sys.stdout.flush()
    return s, m, r


# ---------------------------------------------------------------------
# the candidate space
# ---------------------------------------------------------------------
# The knobs that the earlier analysis showed actually matter, grouped
# so each stage searches a manageable number of combinations.
#
# A TRAIN window run costs ~160s, so the whole grid is budgeted at
# roughly 20 runs (~55 min) plus the validation runs.
STAGES = [
    ("stage 1: signal shaping", {
        "momentum3mWeight": [0.6],
        "trendUpWeight": [0.0, 0.1],
        "smaSlopeWeight": [0.0, 0.25],
        "relativeStrength3mWeight": [0.0, 0.3],
    }),
    ("stage 2: risk overlay", {
        "useVolTargeting": [False, True],
        "useDownsideVolatility": [False, True],
        "volatilityPenaltyWeight": [0.3],
    }),
    ("stage 3: book shape", {
        "maxPositions": [5, 10],
        "bearMaxPositions": [2],
        "exitRank": [20, 30],
        "maxSectorPositions": [2, 3],
    }),
    ("stage 4: exposure + stops", {
        "neutralExposurePercent": [50.0, 60.0],
        "bearExposurePercent": [15.0, 20.0],
        "trailingStopPercent": [9.0, 10.0],
    }),
]

# The corporate-action guard, always on (it is the "best" config's
# setting and it is the safety-relevant one).
BASE = StrategyConfig(
    useCorporateActionGuard=True,
    corporateActionBuyWindowDays=3,
    corporateActionSellWindowDays=1,
    corporateActionPreExitDays=5,
    corporateActionRebuyAfterExDate=True,
    corporateActionRebuyAsAdjustment=True,
    corporateActionReserveCashForRebuy=True,
    corporateActionReserveExpiryDays=25,
    corporateActionRebuyDelayDays=6,
    corporateActionRebuyBullMaxRank=10,
    corporateActionRebuyNeutralMaxRank=5,
    corporateActionRebuyMinAvgVolume=300000,
    corporateActionRebuySignalMode="fixed_delay",
    relativeStrength3mWeight=0.3,
    relativeStrength6mWeight=0.1,
    volTargetAnnualized=0.25,
    volWindowDays=252,
    volMaxLeverage=1.5,
    maxSma50ExtensionPercent=25.0,
    stopLossPercent=8.0,
)


def main():
    print("=== walk-forward calibration ===")
    print("  TRAIN : %s .. %s" % (TRAIN_START, TRAIN_END))
    print("  TEST  : %s .. %s  (never used to pick the config)" % (TEST_START, TEST_END))
    print("  score = return - %.1f * |max_drawdown|" % DRAWDOWN_PENALTY)
    print()

    current = BASE
    best_score = None
    best_cfg = None
    history = []

    for stage_name, grid in STAGES:
        keys = list(grid)
        combos = list(itertools.product(*(grid[k] for k in keys)))
        print("=== %s : %d combination(s) ===" % (stage_name, len(combos)))
        stage_best = None
        for combo in combos:
            overrides = dict(zip(keys, combo))
            cfg = replace(current, **overrides)
            label = ", ".join("%s=%s" % (k, v) for k, v in overrides.items())
            s, m, _ = run(cfg, TRAIN_START, TRAIN_END, label)
            history.append({
                "stage": stage_name,
                "overrides": overrides,
                "train": m,
                "train_score": s,
            })
            if stage_best is None or s > stage_best[0]:
                stage_best = (s, overrides, m)
        if stage_best is None:
            continue
        best_score, best_cfg = stage_best[0], replace(current, **stage_best[1])
        current = best_cfg
        print("  -> keeping %s (train score %.2f)" % (
            ", ".join("%s=%s" % (k, v) for k, v in stage_best[1].items()), best_score))
        print()

    print("=== the selected config ===")
    print("  (train score %.2f)" % best_score)
    import dataclasses
    diff = {}
    for f in dataclasses.fields(StrategyConfig):
        a = getattr(BASE, f.name)
        b = getattr(current, f.name)
        if a != b:
            diff[f.name] = b
    for k, v in sorted(diff.items()):
        print("    %-46s %s" % (k, v))

    print()
    print("=== TRAIN (the window it was picked on) ===")
    run(current, TRAIN_START, TRAIN_END, "selected config")

    print()
    print("=== TEST (never used to pick it) ===")
    s, m, r = run(current, TEST_START, TEST_END, "selected config")

    print()
    print("=== the BASELINE for comparison ===")
    print("  (the 'best' config from the env file, on the same windows)")
    print("  and the CLI defaults the bot actually runs:")
    from vietnam_algo.main import build_parser, strategy_config_from_args
    parser = build_parser()
    env_cfg = strategy_config_from_args(parser.parse_args([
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
    ]))
    defaults = strategy_config_from_args(parser.parse_args([
        "auto-trading-bot", "--account-no", "0003937868",
        "--loan-package-id", "1775", "--sleep-seconds", "60",
        "--no-sync-data", "--strategy", "momentum",
    ]))
    for name, cfg in (("env 'best' config", env_cfg), ("CLI defaults", defaults)):
        for label, s0, e0 in (("TRAIN", TRAIN_START, TRAIN_END),
                              ("TEST ", TEST_START, TEST_END)):
            run(cfg, s0, e0, "%s on %s" % (name, label))

    print()
    print("=== the selected config, saved ===")
    out = RESULTS / "walkforward_selected.json"
    out.write_text(json.dumps({
        "train_window": [TRAIN_START, TRAIN_END],
        "test_window": [TEST_START, TEST_END],
        "selected_overrides": diff,
        "history": history,
    }, ensure_ascii=False, indent=2, default=str))
    print("  wrote %s" % out)


if __name__ == "__main__":
    main()
