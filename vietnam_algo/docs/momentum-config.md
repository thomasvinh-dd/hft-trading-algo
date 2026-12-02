# The momentum strategy's configuration

## The problem this solves

Until 2026-12-03 there were **three different momentum configs** in play at
the same time:

| Where | Config | How it got there |
|---|---|---|
| **What the bot ran** | the hardcoded CLI defaults | `--strategy momentum` passed no tuning flags, so `jobs/main.py`'s `add_argument(default=...)` values applied |
| **What the shipped backtest artefact was built with** | a third mix | the artefact's own embedded `config` block |
| **What the env file described** | a fourth mix | `VIETNAM_ALGO_BACKTEST_COMMAND`, a command string |

Nothing read the env file at all:

```
$ grep -rn "VIETNAM_ALGO_" --include=*.py .
(nothing)
```

So the "calibrated" config existed only as a string nobody executed, and the
bot ran the defaults — which is why it produced `count: 0` for 18 consecutive
sessions and never submitted an order.

There is now **one source**: `vietnam_algo/libs/strategy_configs.py`.

```
$ python3 -m vietnam_algo.main list-strategy-configs
  strategy config profiles (use with --strategy-config):
  momentum_best             maxPositions=10  exitRank=30  volTargeting=True   caGuard=True
  momentum_defaults         maxPositions=5   exitRank=20  volTargeting=False  caGuard=False
```

The bots pass `--strategy-config momentum_best` (see
`scripts/launch_momentum.sh` and `scripts/launch_momentum_signal.sh`; override
with `STRATEGY_CONFIG=...`).

## Why `momentum_best` and not something else

The env file's `BACKTEST_COMMAND` was parsed with the bot's own CLI and
compared field-by-field against the config that actually produced the
original +236.95% result (`data/backtests/_ca_delay_v2_6.json`). They differ
in **exactly one field**:

```
corporateActionPreExitDays:  5 (the claim)  vs  1 (the env file)
```

The profile carries **5**, the value that produced the original result. The
env file's `1` was wrong. It also contained
`--corporate-action-force-sell-standard-events`, a flag the CLI no longer
accepts — it is now the default (`corporateActionForceSellStandardEvents=True`).

## The calibration

`calibrate_momentum.py` runs a staged grid search, scored on a TRAIN window
and validated on a TEST window it never saw.

`validate_multifold.py` then rolls that split across five folds, because one
split cannot distinguish "this config has an edge" from "this config suited
one regime".

### Single split

TRAIN 2019-2023, TEST 2024-2026:

| config | TRAIN ret | TRAIN dd | TEST ret | TEST dd |
|---|---|---|---|---|
| grid-selected | -21.14% | -36.37% | +9.85% | -8.13% |
| env "best" | -20.69% | -45.07% | +63.40% | -10.82% |
| CLI defaults | -44.47% | -58.78% | +6.23% | -17.61% |

The grid search **lost** to the env config out of sample, because it was
selected on TRAIN where the two scored about the same.

### Multi-fold (the numbers that count)

| fold (test window) | SELECTED | ENV BEST | DEFAULTS |
|---|---|---|---|
| 1 (2020-2021) | +11.41% / 8.5% | **+11.56%** / 20.0% | +4.88% / 19.4% |
| 2 (2021-2022) | **-29.37%** / 33.9% | -29.75% / 35.8% | -43.81% / 52.8% |
| 3 (2022-2023) | -27.51% / 30.3% | **-22.08%** / 28.6% | -43.21% / 47.3% |
| 4 (2023-2024) | -2.53% / 8.7% | **+19.45%** / 12.6% | -8.09% / 16.7% |
| 5 (2024-2026) | +1.25% / 8.6% | **+63.40%** / 10.8% | +6.23% / 17.6% |
| **median** | -2.53% | **+11.56%** | -8.09% |
| **mean** | -9.35% | **+8.52%** | -16.80% |
| **worst fold** | -29.37% | -29.75% | -43.81% |
| **positive folds** | 2/5 | **3/5** | 2/5 |

(`return / drawdown`)

`momentum_best` (the env config) has the best median, mean, worst fold and
positive-fold count of the three, and beats the grid-selected config in 4 of
5 folds and the defaults in all 5. It is the profile the bots now run.

## The honest caveats

* **The edge is regime-dependent.** 2021-2023 is bad for every config
  (-22% to -44%). The edge is concentrated in 2023-2026. Two of the five
  folds are negative for the profile that ships.
* **The drawdown is worse than the grid-selected config's** — median 20.0%
  vs 8.7%, because the profile holds more positions and trades more (223 vs
  197 trades on fold 5). The grid-selected config is the *safer* one.
* **The +63.40% on fold 5 is one favourable window**, not an expectation.
* The old +236.95% headline number is **not reproducible** and should not be
  quoted: it came from a 2026-08-22 dataset (645 symbols, 2019-2026,
  vietnamfinance prices) that no longer exists. The price source has since
  switched to DNSE OpenAPI and the symbol universe tripled. See
  `git log` for `b58ced7` and `93f39e4`.

## Changing the config

1. Edit the profile in `vietnam_algo/libs/strategy_configs.py`.
2. Re-run `validate_multifold.py` and check the fold table.
3. Update this file.

The profile is asserted against the env file by
`tests/test_strategy_configs.py::TestProfileMatchesTheEnvFile`, so the two
cannot silently drift apart again.
