from typing import Literal, Any
from datetime import datetime, timezone

from pydantic import BaseModel, Field


class TradingViewWebhookPayload(BaseModel):
    secret: str
    id: str | None = None
    action: str
    symbol: str | None = None
    size: int | None = None
    sl_ticks: int | None = None
    tp_ticks: int | None = None
    order_type: int | None = 2
    limit_price: float | None = None
    stop_price: float | None = None
    reverse: bool = False


class NormalizedSignal(BaseModel):
    alert_id: str
    direction: Literal["buy", "sell", "close"]
    symbol_root: str
    size: int
    sl_ticks: int | None
    tp_ticks: int | None
    order_type: int
    limit_price: float | None
    stop_price: float | None
    reverse: bool
    received_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw: dict[str, Any] = Field(default_factory=dict)


class CoordinatorResult(BaseModel):
    accepted: bool
    reason: str
    signal_id: int | None = None
    trade_id: int | None = None
    broker_order_id: int | None = None
    quantity: int | None = None
