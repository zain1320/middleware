import os
import sys
import pytest
from unittest.mock import AsyncMock, MagicMock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("PROJECTX_USERNAME", "test@test.com")
os.environ.setdefault("PROJECTX_API_KEY", "test-key")
os.environ.setdefault("WEBHOOK_SECRET", "test-secret")
os.environ.setdefault("DRY_RUN", "true")

from core.database import Base
from core.config import Settings
import core.models  # noqa: F401 — register ORM models with Base.metadata


@pytest.fixture
def settings():
    return Settings(
        PROJECTX_USERNAME="test@test.com",
        PROJECTX_API_KEY="test-key",
        WEBHOOK_SECRET="test-secret",
        DRY_RUN=True,
        DATABASE_URL="sqlite:///:memory:",
        MAX_TRADES_PER_DAY=5,
        MAX_POSITION_SIZE=1,
        ACCOUNT_STARTING_BALANCE=50000.0,
        RISK_PER_TRADE_PCT=0.5,
        DAILY_LOSS_LIMIT=1000.0,
        MAX_DRAWDOWN=2000.0,
        DEFAULT_SL_TICKS=40,
        DEFAULT_TP_TICKS=80,
        DEFAULT_SYMBOL_ROOT="ENQ",
    )


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = Session()
    yield session
    session.close()


@pytest.fixture
def db_session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return Session
