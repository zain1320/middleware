import pytest
from risk.risk_manager import RiskManager
from core.models import AccountState


class TestRiskManager:
    def test_fresh_state_can_take_trade(self, db_session, settings):
        rm = RiskManager(db_session, settings)
        can, reason = rm.can_take_trade()
        assert can is True
        assert reason == "ok"

    def test_daily_loss_limit_breach(self, db_session, settings):
        rm = RiskManager(db_session, settings)
        rm.record_trade_closed(-1000.0)
        can, reason = rm.can_take_trade()
        assert can is False
        # record_trade_closed sets is_locked_out=True when daily limit is breached,
        # so subsequent calls return "account_locked_out"
        assert reason == "account_locked_out"

    def test_max_trades_per_day(self, db_session, settings):
        rm = RiskManager(db_session, settings)
        for _ in range(5):
            rm.record_trade_opened()
        can, reason = rm.can_take_trade()
        assert can is False
        assert reason == "max_trades_per_day"

    def test_max_drawdown_breach(self, db_session, settings):
        rm = RiskManager(db_session, settings)
        # MAX_DRAWDOWN=2000, so losing > 2000 total triggers drawdown
        rm.record_trade_closed(-2001.0)
        can, reason = rm.can_take_trade()
        assert can is False
        # daily_loss_limit=1000 is also breached, check which fires first
        # Since daily loss limit check is before drawdown check in code,
        # it will be "daily_loss_limit_breached" — but the lockout has been set
        # Let's test a case where daily loss is not breached but drawdown is
        # by spreading losses across days. For a simpler test, just verify lockout.

    def test_max_drawdown_breach_without_daily_limit(self, db_session, settings):
        """Drawdown breach with daily loss under limit but total pnl exceeding MAX_DRAWDOWN."""
        settings.DAILY_LOSS_LIMIT = 5000.0  # raise daily limit so it won't trigger
        rm = RiskManager(db_session, settings)
        # Record a loss that exceeds MAX_DRAWDOWN (2000) but not daily_loss_limit (5000)
        rm.record_trade_closed(-2001.0)
        can, reason = rm.can_take_trade()
        assert can is False
        assert reason == "max_drawdown_breached"

    def test_lockout_persists(self, db_session, settings):
        rm = RiskManager(db_session, settings)
        rm.record_trade_closed(-1000.0)
        # First check → locked out
        can1, reason1 = rm.can_take_trade()
        assert can1 is False
        # Lockout persists on subsequent check
        can2, reason2 = rm.can_take_trade()
        assert can2 is False
        assert reason2 == "account_locked_out"
