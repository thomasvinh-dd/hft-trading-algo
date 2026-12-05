"""Tests for per-strategy isolation in the shared order ledger.

The context
-----------

The autofin bot and the momentum bot trade the SAME DNSE account and
therefore share ONE ledger file (``data/live/order_ledger.json``).
That sharing is deliberate (one source of truth about which orders are
resting at the broker), but it needs three isolation mechanisms:

1. **The owner tag.** ``LedgerOrder.strategy`` records which bot
   created an order. The order monitor filters on it, so each bot only
   reports (and re-prices) its own orders. Added 2026-10-29 after the
   momentum bot reported the autofin bot's VOS BUY as its own fill.

2. **The dedup key.** ``ledger_key`` used to be
   ``(run_id, source_order_id, symbol, side)``. ``run_id`` is the trade
   date, so two bots placing the same symbol/side on the same day
   could collide - and a collision would make one bot's order look
   like the other's (skipped as "already submitted"). The strategy is
   now part of the key.

3. **The ambiguous-order gate.** ``unsafe_existing_orders`` used to
   filter only by ``run_id``, so an ambiguous order belonging to the
   autofin bot would block the momentum bot's ENTIRE submit run on the
   same date. That is the 2026-10-28 incident (one resting stop-loss
   blocked every later submit) reproduced across bots.

The bug that motivated (2) and (3)
----------------------------------

``_submit_autofin_deals_to_dnse`` HARDCODED ``strategy="autofin_signal"``
- even when the momentum_signal adapter used it. So a momentum order
would have been stamped as autofin's: the momentum bot would not have
monitored its own orders, and the autofin bot would have reported them
to the wrong Telegram chat.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from vietnam_algo.libs.daily_engine import execute_orders_with_ledger
from vietnam_algo.libs.order_ledger import (
    LedgerOrder,
    ledger_key,
    legacy_ledger_key,
    load_ledger,
    unsafe_existing_orders,
)
from vietnam_algo.libs.trading_engine import DnseOrder


def _order(symbol: str = "VOS", side: str = "NB", source_id: int = 4242) -> DnseOrder:
    return DnseOrder(
        symbol=symbol,
        side=side,
        quantity=300,
        price=11800,
        loanPackageId=1775,
        orderType="LO",
        sourceOrderId=source_id,
        sourceDate="2026-11-30",
        reason="test",
    )


def _client() -> MagicMock:
    client = MagicMock()
    client.place_stock_order.return_value = {"id": "dnse-1"}
    client.order_detail.return_value = {"id": "dnse-1", "orderStatus": "New"}
    return client


# ---------------------------------------------------------------------------
# 1. the dedup key
# ---------------------------------------------------------------------------
def test_ledger_key_is_scoped_per_strategy() -> None:
    """Two bots, same date, same symbol, same side -> different keys."""
    autofin = ledger_key("2026-11-30", 42, "VOS", "NB", "autofin_signal")
    momentum = ledger_key("2026-11-30", 42, "VOS", "NB", "momentum_signal")
    assert autofin != momentum


def test_ledger_key_without_a_strategy_keeps_the_legacy_form() -> None:
    """A row with no owner must still be findable by the old key."""
    assert (
        ledger_key("2026-11-30", 42, "VOS", "NB")
        == legacy_ledger_key("2026-11-30", 42, "VOS", "NB")
    )
    assert ledger_key("2026-11-30", 42, "VOS", "NB").startswith("2026-11-30:")


def test_ledger_key_is_case_insensitive_on_symbol_and_side() -> None:
    a = ledger_key("2026-11-30", 42, "vos", "nb", "autofin_signal")
    b = ledger_key("2026-11-30", 42, "VOS", "NB", "autofin_signal")
    assert a == b


# ---------------------------------------------------------------------------
# 2. the ambiguous-order gate
# ---------------------------------------------------------------------------
def _ambiguous(strategy: str) -> LedgerOrder:
    return LedgerOrder(
        runId="2026-11-30",
        sourceOrderId=1,
        sourceDate="2026-11-30",
        symbol="VOS",
        side="NB",
        quantity=100,
        price=10000,
        reason="x",
        status="submitting",
        strategy=strategy,
    )


def test_another_strategys_ambiguous_order_does_not_block_the_run() -> None:
    """The 2026-10-28 incident, but across bots."""
    ledger = {"k": _ambiguous("autofin_signal")}

    blocked_for_autofin = unsafe_existing_orders(ledger, "2026-11-30", "autofin_signal")
    assert len(blocked_for_autofin) == 1

    blocked_for_momentum = unsafe_existing_orders(ledger, "2026-11-30", "momentum_signal")
    assert blocked_for_momentum == [], (
        "an autofin order must not block the momentum bot's submit run"
    )


def test_own_ambiguous_order_still_blocks_the_run() -> None:
    ledger = {"k": _ambiguous("momentum_signal")}
    blocked = unsafe_existing_orders(ledger, "2026-11-30", "momentum_signal")
    assert len(blocked) == 1


def test_an_ownerless_ambiguous_order_blocks_every_strategy() -> None:
    """A legacy row (no owner tag) has an unknown fate, so it must block
    conservatively.
    """
    ledger = {"k": _ambiguous("")}
    assert len(unsafe_existing_orders(ledger, "2026-11-30", "autofin_signal")) == 1
    assert len(unsafe_existing_orders(ledger, "2026-11-30", "momentum_signal")) == 1


def test_ambiguous_orders_from_another_date_do_not_block() -> None:
    order = LedgerOrder(
        runId="2026-11-29",
        sourceOrderId=1,
        sourceDate="2026-11-29",
        symbol="VOS",
        side="NB",
        quantity=100,
        price=10000,
        reason="x",
        status="submitting",
        strategy="autofin_signal",
    )
    ledger = {"k": order}
    assert unsafe_existing_orders(ledger, "2026-11-30", "momentum_signal") == []


# ---------------------------------------------------------------------------
# 3. the owner tag on new rows
# ---------------------------------------------------------------------------
def test_new_rows_carry_the_owning_strategy(tmp_path: Path) -> None:
    execute_orders_with_ledger(
        client=_client(),
        account_no="0003937868",
        trading_token="tok",
        orders=[_order()],
        data_dir=tmp_path,
        run_id="2026-11-30",
        strategy="momentum_signal",
    )

    ledger = load_ledger(tmp_path)
    assert len(ledger) == 1
    row = next(iter(ledger.values()))
    assert row.strategy == "momentum_signal"
    assert row.symbol == "VOS"
    assert row.side == "NB"


def test_the_ledger_holds_one_row_per_strategy(tmp_path: Path) -> None:
    """Two strategies submitting the SAME order must both be recorded."""
    execute_orders_with_ledger(
        client=_client(),
        account_no="0003937868",
        trading_token="tok",
        orders=[_order()],
        data_dir=tmp_path,
        run_id="2026-11-30",
        strategy="autofin_signal",
    )
    execute_orders_with_ledger(
        client=_client(),
        account_no="0003937868",
        trading_token="tok",
        orders=[_order()],
        data_dir=tmp_path,
        run_id="2026-11-30",
        strategy="momentum_signal",
    )

    rows = list(load_ledger(tmp_path).values())
    # Two rows, one per strategy (the dict is keyed per strategy).
    strategies = {row.strategy for row in rows}
    assert strategies == {"autofin_signal", "momentum_signal"}
    assert len(rows) == 2


def test_the_same_strategy_dedups_its_own_repeat(tmp_path: Path) -> None:
    """Re-submitting the same order from the SAME strategy is skipped."""
    for _ in range(2):
        execute_orders_with_ledger(
            client=_client(),
            account_no="0003937868",
            trading_token="tok",
            orders=[_order()],
            data_dir=tmp_path,
            run_id="2026-11-30",
            strategy="momentum_signal",
        )

    rows = list(load_ledger(tmp_path).values())
    assert len(rows) == 1


def test_a_legacy_row_is_still_deduped(tmp_path: Path) -> None:
    """A row written before the owner tag existed must still be found."""
    import json

    live = tmp_path / "live"
    live.mkdir(parents=True)
    (live / "order_ledger.json").write_text(
        json.dumps({
            "updatedAt": "2026-11-30T00:00:00Z",
            "count": 1,
            "items": [{
                "runId": "2026-11-30",
                "sourceOrderId": 4242,
                "sourceDate": "2026-11-30",
                "symbol": "VOS",
                "side": "NB",
                "quantity": 300,
                "price": 11800,
                "reason": "legacy",
                "status": "filled",
            }],
        }),
        encoding="utf-8",
    )

    ledger = load_ledger(tmp_path)
    assert len(ledger) == 1
    row = next(iter(ledger.values()))
    assert row.strategy == ""
    assert row.status == "filled"


# ---------------------------------------------------------------------------
# 4. the hardcoded strategy in the submit helper
# ---------------------------------------------------------------------------
def test_submit_helper_no_longer_hardcodes_the_strategy() -> None:
    """``_submit_autofin_deals_to_dnse`` must forward the strategy.

    It used to pass a hardcoded autofin owner tag unconditionally, so
    a momentum order would have been stamped as autofin's.
    """
    import ast
    import inspect

    from vietnam_algo.bots.runner import _submit_autofin_deals_to_dnse

    source = inspect.getsource(_submit_autofin_deals_to_dnse)
    tree = ast.parse(source.lstrip())

    # Find the call to execute_orders_with_ledger and check the
    # ``strategy`` keyword it passes. Looking at the AST rather than the
    # text avoids matching the docstring, which explains the old bug.
    found = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = getattr(func, "attr", None) or getattr(func, "id", None)
        if name != "execute_orders_with_ledger":
            continue
        for keyword in node.keywords:
            if keyword.arg == "strategy":
                found = True
                assert not (isinstance(keyword.value, ast.Constant)
                            and keyword.value.value == "autofin_signal"), (
                    "the submit helper still hardcodes the strategy owner tag"
                )
                assert isinstance(keyword.value, ast.Name), (
                    "the submit helper must forward the strategy parameter"
                )
                assert keyword.value.id == "strategy"
    assert found, "no execute_orders_with_ledger call found in the submit helper"
