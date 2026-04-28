import enum
from datetime import datetime, timezone, date

from sqlalchemy import Column, Integer, String, Float, DateTime, Date, Boolean
from core.database import Base


class SignalSource(str, enum.Enum):
    TRADINGVIEW = "tradingview"
    LOCAL = "local"


class TradeStatus(str, enum.Enum):
    PENDING = "pending"
    OPEN = "open"
    CLOSED_WIN = "closed_win"
    CLOSED_LOSS = "closed_loss"
    CLOSED_BE = "closed_be"
    REJECTED = "rejected"


class SignalRecord(Base):
    __tablename__ = "signal_records"
    id = Column(Integer, primary_key=True)
    alert_id = Column(String, unique=True, index=True)
    source = Column(String, default=SignalSource.TRADINGVIEW.value, index=True)
    received_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)
    symbol_root = Column(String, index=True)
    direction = Column(String)
    suggested_sl_ticks = Column(Integer, nullable=True)
    suggested_tp_ticks = Column(Integer, nullable=True)
    raw_payload = Column(String)
    status = Column(String, default="received")


class TradeHistory(Base):
    __tablename__ = "trade_history"
    id = Column(Integer, primary_key=True)
    signal_id = Column(Integer, nullable=True, index=True)
    broker_order_id = Column(Integer, nullable=True, index=True)
    broker_position_id = Column(Integer, nullable=True, index=True)
    contract_id = Column(String, index=True)
    symbol_root = Column(String, index=True)
    direction = Column(String)
    quantity = Column(Integer)
    entry_price = Column(Float, nullable=True)
    sl_ticks = Column(Integer, nullable=True)
    tp_ticks = Column(Integer, nullable=True)
    status = Column(String, default=TradeStatus.PENDING.value, index=True)
    entry_time = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    exit_time = Column(DateTime, nullable=True)
    exit_price = Column(Float, nullable=True)
    realized_pnl = Column(Float, nullable=True)
    fees = Column(Float, nullable=True)


class AccountState(Base):
    __tablename__ = "account_state"
    trading_date = Column(Date, primary_key=True)
    starting_balance = Column(Float)
    daily_realized_pnl = Column(Float, default=0.0)
    trades_taken = Column(Integer, default=0)
    is_locked_out = Column(Boolean, default=False)
    lockout_reason = Column(String, nullable=True)
