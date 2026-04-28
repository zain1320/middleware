import pytest
from unittest.mock import AsyncMock, MagicMock
from datetime import datetime, timezone

from core.schemas import NormalizedSignal, CoordinatorResult
from core.models import SignalRecord, TradeHistory, TradeStatus
from risk.position_sizer import PositionSizer
from risk.risk_manager import RiskManager
from engine.coordinator import TradeCoordinator


def make_signal(
    alert_id="test-alert-1",
    direction="buy",
    symbol_root="ENQ",
    size=1,
    sl_ticks=40,
    tp_ticks=80,
):
    return NormalizedSignal(
        alert_id=alert_id,
        direction=direction,
        symbol_root=symbol_root,
        size=size,
        sl_ticks=sl_ticks,
        tp_ticks=tp_ticks,
        order_type=2,
        limit_price=None,
        stop_price=None,
        reverse=False,
        received_at=datetime.now(timezone.utc),
        raw={"action": direction},
    )


MOCK_CONTRACT = {
    "id": "CON.F.US.ENQ.H26",
    "tickSize": 0.25,
    "tickValue": 5.0,
    "activeContract": True,
    "symbolId": "F.US.ENQ",
}


@pytest.fixture
def mock_client():
    client = AsyncMock()
    client._dry_run = True
    client.place_bracket_market_order = AsyncMock(return_value={
        "success": True,
        "errorCode": 0,
        "errorMessage": None,
        "orderId": 12345,
    })
    client.close_position = AsyncMock(return_value={
        "success": True,
        "errorCode": 0,
        "errorMessage": None,
    })
    client.search_open_positions = AsyncMock(return_value=[])
    return client


@pytest.fixture
def mock_resolver():
    resolver = AsyncMock()
    resolver.resolve = AsyncMock(return_value=MOCK_CONTRACT)
    return resolver


@pytest.fixture
def coordinator(db_session_factory, mock_client, mock_resolver, settings):
    sizer = PositionSizer(starting_balance=50000, risk_pct=0.5, max_size=1)
    return TradeCoordinator(
        db_session_factory,
        client=mock_client,
        resolver=mock_resolver,
        sizer=sizer,
        risk_factory=lambda session: RiskManager(session, settings),
        settings=settings,
        account_id=99999,
    )


class TestCoordinatorBuySignal:
    @pytest.mark.asyncio
    async def test_buy_signal_accepted(self, coordinator, db_session_factory):
        signal = make_signal(direction="buy")
        result = await coordinator.process_signal(signal)

        assert result.accepted is True
        assert result.reason == "ok"
        assert result.signal_id is not None
        assert result.trade_id is not None
        assert result.broker_order_id == 12345
        assert result.quantity == 1

        session = db_session_factory()
        try:
            record = session.query(SignalRecord).filter_by(alert_id="test-alert-1").first()
            assert record is not None
            assert record.status == "accepted"

            trade = session.query(TradeHistory).filter_by(signal_id=record.id).first()
            assert trade is not None
            assert trade.status == TradeStatus.PENDING.value
            assert trade.broker_order_id == 12345
        finally:
            session.close()


class TestCoordinatorDuplicate:
    @pytest.mark.asyncio
    async def test_duplicate_alert_id_rejected(self, coordinator):
        signal = make_signal(alert_id="dup-1", direction="buy")
        result1 = await coordinator.process_signal(signal)
        assert result1.accepted is True

        signal2 = make_signal(alert_id="dup-1", direction="buy")
        result2 = await coordinator.process_signal(signal2)
        assert result2.accepted is False
        assert result2.reason == "duplicate"


class TestCoordinatorRiskGated:
    @pytest.mark.asyncio
    async def test_risk_gated_signal_rejected(self, db_session_factory, mock_client, mock_resolver, settings):
        settings.MAX_TRADES_PER_DAY = 0  # no trades allowed
        sizer = PositionSizer(starting_balance=50000, risk_pct=0.5, max_size=1)
        coord = TradeCoordinator(
            db_session_factory,
            client=mock_client,
            resolver=mock_resolver,
            sizer=sizer,
            risk_factory=lambda session: RiskManager(session, settings),
            settings=settings,
            account_id=99999,
        )

        signal = make_signal(alert_id="risk-gated-1", direction="buy")
        result = await coord.process_signal(signal)

        assert result.accepted is False
        assert result.reason == "max_trades_per_day"
        mock_client.place_bracket_market_order.assert_not_called()


class TestCoordinatorCloseSignal:
    @pytest.mark.asyncio
    async def test_close_signal_calls_close_position(self, coordinator, mock_client):
        signal = make_signal(alert_id="close-1", direction="close")
        result = await coordinator.process_signal(signal)

        assert result.accepted is True
        assert result.reason == "close_sent"
        mock_client.close_position.assert_called_once_with(
            account_id=99999,
            contract_id="CON.F.US.ENQ.H26",
        )
