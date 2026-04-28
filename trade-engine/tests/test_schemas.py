import pytest
from datetime import datetime, timezone
from pydantic import ValidationError

from core.schemas import TradingViewWebhookPayload, NormalizedSignal, CoordinatorResult


class TestTradingViewWebhookPayload:
    def test_valid_payload_parses_with_default_order_type(self):
        payload = TradingViewWebhookPayload(
            secret="my-secret",
            action="buy",
            symbol="ENQ",
        )
        assert payload.secret == "my-secret"
        assert payload.action == "buy"
        assert payload.symbol == "ENQ"
        assert payload.order_type == 2

    def test_missing_secret_raises_validation_error(self):
        with pytest.raises(ValidationError):
            TradingViewWebhookPayload(action="buy")

    def test_action_hold_parses(self):
        payload = TradingViewWebhookPayload(
            secret="s",
            action="HOLD",
        )
        assert payload.action == "HOLD"

    def test_all_optional_fields(self):
        payload = TradingViewWebhookPayload(
            secret="s",
            action="sell",
            id="alert-123",
            symbol="MNQ",
            size=2,
            sl_ticks=30,
            tp_ticks=60,
            order_type=1,
            limit_price=18000.5,
            stop_price=None,
            reverse=True,
        )
        assert payload.id == "alert-123"
        assert payload.size == 2
        assert payload.sl_ticks == 30
        assert payload.tp_ticks == 60
        assert payload.order_type == 1
        assert payload.limit_price == 18000.5
        assert payload.reverse is True


class TestNormalizedSignal:
    def test_normalized_signal_all_fields(self):
        signal = NormalizedSignal(
            alert_id="test-123",
            direction="buy",
            symbol_root="ENQ",
            size=1,
            sl_ticks=40,
            tp_ticks=80,
            order_type=2,
            limit_price=None,
            stop_price=None,
            reverse=False,
            raw={"action": "buy"},
        )
        assert signal.alert_id == "test-123"
        assert signal.direction == "buy"
        assert signal.symbol_root == "ENQ"
        assert signal.size == 1
        assert signal.sl_ticks == 40
        assert signal.tp_ticks == 80
        assert signal.order_type == 2
        assert signal.reverse is False
        assert isinstance(signal.received_at, datetime)

    def test_normalized_signal_close_direction(self):
        signal = NormalizedSignal(
            alert_id="close-1",
            direction="close",
            symbol_root="MNQ",
            size=0,
            sl_ticks=None,
            tp_ticks=None,
            order_type=2,
            limit_price=None,
            stop_price=None,
            reverse=False,
        )
        assert signal.direction == "close"


class TestCoordinatorResult:
    def test_coordinator_result_roundtrip(self):
        result = CoordinatorResult(
            accepted=True,
            reason="ok",
            signal_id=1,
            trade_id=2,
            broker_order_id=12345,
            quantity=1,
        )
        data = result.model_dump()
        restored = CoordinatorResult(**data)
        assert restored.accepted is True
        assert restored.reason == "ok"
        assert restored.signal_id == 1
        assert restored.trade_id == 2
        assert restored.broker_order_id == 12345
        assert restored.quantity == 1

    def test_coordinator_result_minimal(self):
        result = CoordinatorResult(accepted=False, reason="duplicate")
        assert result.signal_id is None
        assert result.trade_id is None
        assert result.broker_order_id is None
        assert result.quantity is None
