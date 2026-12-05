from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class UniverseConfig:
    lookbackDays: int = 20
    minAvgValue: float = 20_000_000_000
    minAvgVolume: float = 300_000
    minPrice: float = 10_000
    minHistoryDays: int = 252
    maxSymbols: int = 100
    maxStaleDays: int = 30


@dataclass(frozen=True)
class StrategyConfig:
    initialCash: float = 1_000_000_000
    maxPositions: int = 5
    bearMaxPositions: int = 2
    boardLotSize: int = 100
    sellSettlementDays: int = 3
    rebalanceDays: int = 5
    return1mDays: int = 21
    return3mDays: int = 63
    return6mDays: int = 126
    return12mDays: int = 252
    skipRecentDays: int = 0
    momentum1mWeight: float = 0.0
    momentum3mWeight: float = 0.6
    momentum6mWeight: float = 0.4
    momentum12mWeight: float = 0.0
    useDownsideVolatility: bool = False
    volatilityDays: int = 20
    volatilityPenaltyWeight: float = 0.3
    trendUpDays: int = 60
    trendUpWeight: float = 0.0
    trendDrawdownDays: int = 120
    trendDrawdownPenaltyWeight: float = 0.0
    smaSlopeDays: int = 20
    smaSlopeWeight: float = 0.0
    volumeTrendDays: int = 60
    volumeTrendWeight: float = 0.0
    relativeStrength3mWeight: float = 0.0
    relativeStrength6mWeight: float = 0.0
    replaceRawMomentumWithRelative: bool = False
    smaFastDays: int = 50
    smaSlowDays: int = 100
    breakoutLookbackDays: int = 55
    breakoutVolumeDays: int = 20
    breakoutVolumeMultiplier: float = 1.5
    breakoutMaxRank: int = 20
    breakoutScoreBonus: float = 1.0
    maxBreakoutEntriesPerWeek: int = 2
    maxSectorPositions: int = 2
    maxSma50ExtensionPercent: float = 25.0
    marketSmaDays: int = 100
    marketBearSmaDays: int = 200
    marketExitRegime: int = 1
    neutralTrailingStopPercent: float = 7.0
    bearTrailingStopPercent: float = 5.0
    bullExposurePercent: float = 100.0
    neutralExposurePercent: float = 50.0
    bearExposurePercent: float = 20.0
    breakoutExitSmaDays: int = 20
    rsiWindow: int = 5
    pullbackRsiEntry: float = 30.0
    pullbackRsiExit: float = 55.0
    pullbackLookbackDays: int = 10
    pullbackMinPercent: float = 3.0
    pullbackMaxPercent: float = 12.0
    pullbackVolumeDays: int = 20
    pullbackPanicVolumeMultiplier: float = 2.5
    pullbackExitSmaDays: int = 20
    pullbackMaxHoldingDays: int = 10
    maxPullbackEntriesPerWeek: int = 3
    sectorReturn1mDays: int = 21
    sectorReturn3mDays: int = 63
    topSectors: int = 3
    topStocksPerSector: int = 3
    sectorExitRank: int = 5
    benchmarkTopSymbols: int = 20
    hybridTopSectors: int = 3
    hybridBreakoutRequired: int = 0
    exitRank: int = 20
    stopLossPercent: float = 8.0
    trailingStopPercent: float = 10.0
    feeRate: float = 0.0015
    slippageRate: float = 0.001
    useCorporateActionGuard: bool = False
    corporateActionWindowDays: int = 3
    corporateActionBuyWindowDays: int = 14
    corporateActionSellWindowDays: int = 3
    corporateActionRebuyAfterExDate: bool = True
    corporateActionPreExitDays: int = 5
    corporateActionPreExitSignalMode: str = "fixed_window"  # fixed_window | drop_from_high | below_ma | momentum_reversal | combined
    corporateActionPreExitSignalDropPct: float = 0.02
    corporateActionPreExitSignalMaPeriod: int = 5
    corporateActionPreExitSignalShortPeriod: int = 3
    corporateActionPreExitSignalLongPeriod: int = 8
    corporateActionPreExitSignalLookback: int = 14
    corporateActionHighRiskBuyWindowDays: int = 5
    corporateActionHighRiskSellWindowDays: int = 5
    corporateActionRebuyBullMaxRank: int = 10
    corporateActionRebuyNeutralMaxRank: int = 5
    corporateActionRebuyMinAvgVolume: float = 300_000
    corporateActionReserveCashForRebuy: bool = True
    corporateActionReserveExpiryDays: int = 25
    corporateActionForceSellStandardEvents: bool = True
    corporateActionRebuyAsAdjustment: bool = True
    corporateActionRebuyDelayDays: int = 0
    corporateActionRebuyDelayHighRiskOnly: bool = False
    corporateActionRebuySignalMode: str = "fixed_delay"  # fixed_delay | recovery | stabilization | new_high | ma_cross | no_new_low | combined | stabilization_or_no_new_low
    corporateActionRebuySignalRecoveryPct: float = 0.005
    corporateActionRebuySignalRangePct: float = 0.025
    corporateActionRebuySignalMaPeriod: int = 5
    corporateActionRebuySignalLookback: int = 3
    corporateActionRebuySignalMinDays: int = 0  # earliest post-ex day to consider
    corporateActionRebuySignalMaxDays: int = 10  # force rebuy if signal never fires
    corporateActionRebuySignalConfirmDays: int = 1  # require signal to be true for N consecutive days
    # 2026-11-30: equity-curve drawdown brake. The walk-forward
    # validation (docs/2026-11-30-momentum-walk-forward.md) showed the
    # tuned config losing -29.01% in 2022 and -44.95% peak-to-trough
    # out-of-sample - too much for the live ~22M VND account. The brake
    # scales exposure down once the account falls this far below its
    # high-water mark.
    #
    # ``drawdownBrakeTriggerPercent`` <= 0 DISABLES the brake (the
    # default, so existing behaviour is unchanged).
    drawdownBrakeTriggerPercent: float = 0.0
    # Release the brake once the drawdown recovers to this level. Must
    # be SMALLER than the trigger - the gap is the hysteresis.
    drawdownBrakeResetPercent: float = 10.0
    # Exposure multiplier while the brake is engaged (0.0 = no new
    # entries, 0.5 = half size).
    drawdownBrakeScaleMultiplier: float = 0.5
    # When True, the brake asks the caller to flatten the book rather
    # than merely scale down.
    drawdownBrakeStopOut: bool = False
    # 2026-12-01: re-entry cooldown after a REGIME exit.
    #
    # The churn: the strategy exits the whole book when the market
    # classifier flips to bear (``market_bear_exit``) and buys back in
    # when it flips back. Measured over the walk-forward folds:
    #
    #   * 96 exit -> re-entry cycles within 10 trading days = 15% of
    #     ALL trades, costing 20.2M VND in fees (14% of total fees);
    #   * 47 of those 96 follow a ``market_bear_exit``;
    #   * in 2022, 23 of the 29 cycles follow a bear exit.
    #
    # So the bear exit is not just a risk decision - it is the main
    # source of round-trip churn. This cooldown stops a symbol from
    # being re-bought for N trading days after a regime exit, which
    # removes the "sell on the flip, buy back on the next flip" cycle.
    #
    # 0 DISABLES the cooldown (the default, so existing behaviour is
    # unchanged until it is explicitly enabled).
    marketExitReentryCooldownDays: int = 0
    # Also require the regime to have RECOVERED before re-entering a
    # symbol that was exited by the regime rule. This is stronger than
    # a fixed cooldown: it stops the churn structurally rather than
    # just delaying it. When False, only the cooldown applies.
    marketExitRequireRegimeRecovery: bool = False
    universe: UniverseConfig = field(default_factory=UniverseConfig)
    usePointInTimeUniverse: bool = True
    useVolTargeting: bool = False
    volTargetAnnualized: float = 0.25
    volWindowDays: int = 120
    volMaxLeverage: float = 1.5
