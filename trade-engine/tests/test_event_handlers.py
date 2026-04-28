import pytest
from datetime import datetime, timezone

from core.models import TradeHistory, TradeStatus
from engine.event_handlers import handle_user_order, handle_user_position


class TestHandleUserOrder:
    @pytest.mark.asyncio
    async def test_filled_order_updates_trade(self, db_session_factory):
        session = db_session_factory()
        trade = TradeHistory(
            broker_order_id=5001,
            signal_id=1,
            contract_id="CON.F.US.ENQ.H26",
            symbol_root="ENQ",
            direction="buy",
            quantity=1,
            sl_ticks=40,
            tp_ticks=80,
            status=TradeStatus.PENDING.value,
        )
        session.add(trade)
        session.commit()
        trade_id = trade.id
        session.close()

        payload = {
            "id": 5001,
            "status": 2,
            "filledPrice": 18500.25,
            "accountId": 99999,
            "contractId": "CON.F.US.ENQ.H26",
        }

        await handle_user_order(payload, db_session_factory)

        session = db_session_factory()
        try:
            updated = session.get(TradeHistory, trade_id)
            assert updated.entry_price == 18500.25
            assert updated.status == TradeStatus.OPEN.value
        finally:
            session.close()

    @pytest.mark.asyncio
    async def test_non_filled_order_ignored(self, db_session_factory):
        session = db_session_factory()
        trade = TradeHistory(
            broker_order_id=5002,
            signal_id=2,
            contract_id="CON.F.US.ENQ.H26",
            symbol_root="ENQ",
            direction="buy",
            quantity=1,
            status=TradeStatus.PENDING.value,
        )
        session.add(trade)
        session.commit()
        trade_id = trade.id
        session.close()

        payload = {
            "id": 5002,
            "status": 1,  # not filled
            "accountId": 99999,
            "contractId": "CON.F.US.ENQ.H26",
        }

        await handle_user_order(payload, db_session_factory)

        session = db_session_factory()
        try:
            unchanged = session.get(TradeHistory, trade_id)
            assert unchanged.status == TradeStatus.PENDING.value
            assert unchanged.entry_price is None
        finally:
            session.close()


class TestHandleUserPosition:
    @pytest.mark.asyncio
    async def test_size_zero_closes_trade(self, db_session_factory):
        session = db_session_factory()
        trade = TradeHistory(
            broker_order_id=6001,
            signal_id=3,
            contract_id="CON.F.US.ENQ.H26",
            symbol_root="ENQ",
            direction="buy",
            quantity=1,
            status=TradeStatus.OPEN.value,
            entry_price=18500.0,
        )
        session.add(trade)
        session.commit()
        trade_id = trade.id
        session.close()

        payload = {
            "accountId": 99999,
            "contractId": "CON.F.US.ENQ.H26",
            "size": 0,
        }

        await handle_user_position(payload, db_session_factory)

        session = db_session_factory()
        try:
            closed = session.get(TradeHistory, trade_id)
            assert closed.status in (
                TradeStatus.CLOSED_WIN.value,
                TradeStatus.CLOSED_LOSS.value,
                TradeStatus.CLOSED_BE.value,
            )
            assert closed.exit_time is not None
        finally:
            session.close()

    @pytest.mark.asyncio
    async def test_nonzero_size_does_not_close(self, db_session_factory):
        session = db_session_factory()
        trade = TradeHistory(
            broker_order_id=6002,
            signal_id=4,
            contract_id="CON.F.US.ENQ.H26",
            symbol_root="ENQ",
            direction="buy",
            quantity=1,
            status=TradeStatus.OPEN.value,
            entry_price=18500.0,
        )
        session.add(trade)
        session.commit()
        trade_id = trade.id
        session.close()

        payload = {
            "accountId": 99999,
            "contractId": "CON.F.US.ENQ.H26",
            "size": 1,
        }

        await handle_user_position(payload, db_session_factory)

        session = db_session_factory()
        try:
            unchanged = session.get(TradeHistory, trade_id)
            assert unchanged.status == TradeStatus.OPEN.value
        finally:
            session.close()
