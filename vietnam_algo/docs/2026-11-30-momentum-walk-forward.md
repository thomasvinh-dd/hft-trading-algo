# Momentum Walk-Forward Validation — 2026-11-30

The number that decides whether the momentum strategy can trade live.

## TL;DR

**Verdict: the engineering bugs are fixed, but the strategy still has no
edge over the market. Do not turn on live momentum.**

Three defects were found and fixed during this review, and together they
roughly doubled the out-of-sample CAGR - from **+4.00%** to **+8.11%**.
But the decisive measurement is the one against a buy & hold benchmark:

| Metric | Out-of-sample (2020-2025), all fixes |
|---|---|
| CAGR | **+8.11%** (was +4.00% before the fixes) |
| Cumulative | +60.71% |
| Positive years | 4 / 6 |
| Worst year | **-29.44%** |
| Best year | +40.60% |
| Worst-year drawdown | **-32.56%** |
| **Mean excess vs equal-weight buy & hold** | **-31.38%/yr** |
| **Years with positive excess** | **1 / 6** |

The strategy is a long-only equity book with a momentum tilt. The tilt
does not add value on this data: the names it selects underperform the
market by **31% per year on average**.

### The three defects that were fixed

| # | Defect | Effect |
|---|---|---|
| 1 | **Sector-position limit capped the book at 3 positions** (`sectorName` is null for all 2,030 symbols, so `maxSectorPositions=3` applied to one bucket and made `maxPositions=10` dead code) | return +23.00% -> +38.50% on the full backtest; avg exposure 28% -> 60% |
| 2 | **Drawdown brake** (equity high-water mark, scale exposure at -15%, release at -8%) | 2022: -29.01% -> -16.40% |
| 3 | **Regime-exit re-entry recovery** (stop the "sell on the bear flip, buy back on the next flip" churn) | 2022: -16.40% -> -12.36%; churn cycles 73 -> 46 |

Cumulative effect on the walk-forward folds:

| Stage | CAGR | Worst year | Worst-year DD | Trades |
|---|---|---|---|---|
| brake only | +4.00% | -16.40% | -18.29% | 551 |
| + regime recovery | +5.25% | -12.36% | -17.79% | 485 |
| + sector-cap fix | +7.86% | -32.23% | -35.12% | 1341 |
| **+ regime recovery (all fixes)** | **+8.11%** | **-29.44%** | **-32.56%** | 1270 |

Note the trade-off: the sector fix makes the strategy hold more, which
raises the return but also re-widens the drawdown (the brake now has
more to protect). The worst year went from -16.40% to -29.44% because
the strategy is now actually invested in 2022 instead of sitting in
cash.

### Why it is still not live-ready

**+8.11% CAGR with a -32.56% worst-year drawdown is not a good trade.**
On the live ~22M VND account, -32.56% is a ~7M VND loss.

And the deeper problem is the benchmark: the strategy loses to a plain
equal-weighted buy & hold by **31% per year**, in **5 of 6 years**. A
long-only strategy that systematically underperforms the index is
adding risk without adding return.

The decomposition splits the gap into two parts:

| Cause | Magnitude | Status |
|---|---|---|
| Cash drag (invested only 13-43% of the time) | +10.96%/yr | **fixed** (sector cap) |
| **Selection (the picks did worse than the market)** | **-33.78%/yr** | **NOT fixed** |

The momentum signal itself has no demonstrable edge on this data.

### What would actually make it live-ready

In order of expected impact:

1. **Replace the momentum signal.** The current score is
   `0.6 x 63-day return + 0.4 x 126-day return`, minus a volatility
   penalty, plus trend/RS terms. It ranks names, but the ranking does
   not predict relative performance on this data. Candidates worth
   testing: absolute-trend filters (only hold names above their own
   long SMA), sector-relative momentum with REAL sector data, or a
   mean-reversion overlay for the range-bound years.
2. **Get real sector data.** The DNSE instruments endpoint has no
   sector field. `data/sectors.json` is the hook
   (`libs/sector_map.py` picks it up automatically). With real sectors,
   the concentration limit becomes meaningful and the
   sector-rotation strategies become testable.
3. **Re-tune with the fixes in place.** The Aug-2026 sweep optimised a
   strategy that was capped at 3 positions, with the wrong config, on
   different data. The optimum is almost certainly different now.
4. **Reconsider the objective.** If the goal is to beat the index, a
   long-only momentum tilt on a rising market needs to hold more of the
   book more of the time - or the comparison should be against a
   risk-matched benchmark, not an index.

### A note on what NOT to do

Do not simply raise the exposure cap or loosen the brake to "get the
numbers up". The -31%/yr excess return is the finding; a bigger
position size would just make the underperformance larger in absolute
terms.

---

## Why this is not the +236.95% config's fault, and not the data's fault either

Two findings from the same audit:

1. **The config was never being used.** The bot ran argparse defaults
   (-39.79%). Fixed (REVIEW item 40).
2. **DNSE prices are back-ADJUSTED, not raw.** Verified empirically over
   2,156 stock-dividend events: 1,304 show no price drop at the ex-date
   (adjusted) vs 96 that do (raw). Test cases: VIC 1:1 bonus
   2025-12-05 → ratio 1.07 (raw would be ~0.50); BID 100:21 bonus
   2024-12-23 → 0.6% gap (raw would be -17.4%).

So the price series are internally consistent, and the +32.98% in-sample
number is honest for this data. The walk-forward result above is the
honest out-of-sample number for it.

## What this means for the live decision

**Do not enable `--live-submit` on either momentum bot yet.**

Reasoning:

- **+5.79% CAGR is not enough** for a -45% drawdown. The risk-adjusted
  return is poor.
- The live account is **~22M VND** with a 100-share board lot. A
  -45% drawdown is -10M VND — a 45% loss of the account, with no
  recovery plan.
- The `market_bear_exit` rule is what makes 2022 so bad: the strategy
  exits on a bear regime, then the market bounces and it re-enters
  worse. The 2026 live signal shows exactly this pattern (3 exits on
  2026-11-27, all `market_bear_exit`).

### What would make it deployable

In rough order of expected impact:

1. **Cap the drawdown.** A regime filter that reduces exposure in a
   sustained bear (the config has `bearExposurePercent=15`, which is
   clearly not enough) or an equity-curve breaker that de-risks after a
   -15% drawdown. The drawdown is the binding constraint, not the
   return.
2. **Re-tune on the DNSE data** with the same walk-forward harness. The
   Aug sweep optimised against a different price basis and a different
   data window; the optimum on this data is probably different. Use
   walk-forward, not in-sample, to select.
3. **Reduce the universe filter aggressiveness** (`minAvgValue=20B`,
   `minAvgVolume=300k`) and see whether the 2022 damage comes from a
   few illiquid names or from the regime logic itself. The doc
   `2026-09-01-dnse-vs-fiintrade-backtest.md` suggests the universe was
   73-84 symbols on DNSE vs 645 in the baseline — a much smaller,
   more concentrated book.
4. **Only then** consider live, with a small cap and a stop-out.

## Reproducing

```bash
# ~45 min (6 cutoffs x ~6 min backtest)
python3 research/walk_forward_momentum.py \
    --cutoffs 2020-12-31 2021-12-31 2022-12-31 2023-12-31 2024-12-31 2025-12-31 \
    --out /tmp/opencode/walk_forward
```

The harness reads the same env file the bot now reads, so it measures
the config that will actually run.

## Related

- REVIEW.md item 40 — the config-wiring bug (fixed)
- REVIEW.md item 41 — the mixed price basis in `prices/` (fixed)
- REVIEW.md item 42 — the non-reproducible gold baseline
- `docs/2026-09-01-dnse-vs-fiintrade-backtest.md` — the original
  baseline-vs-DNSE comparison
- `docs/2026-09-01-dnse-raw-vs-adjusted-investigation.md` — the
  raw-vs-adjusted investigation
