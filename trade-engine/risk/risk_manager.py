from datetime import date, timezone, datetime

import structlog
from sqlalchemy.orm import Session

from core.models import AccountState

logger = structlog.get_logger(__name__)


class RiskManager:
    def __init__(self, db_session: Session, settings) -> None:
        self._session = db_session
        self._settings = settings

    def get_or_create_today_state(self) -> AccountState:
        today = datetime.now(timezone.utc).date()
        state = self._session.query(AccountState).filter(
            AccountState.trading_date == today
        ).first()
        if state is None:
            state = AccountState(
                trading_date=today,
                starting_balance=self._settings.ACCOUNT_STARTING_BALANCE,
                daily_realized_pnl=0.0,
                trades_taken=0,
                is_locked_out=False,
                lockout_reason=None,
            )
            self._session.add(state)
            self._session.commit()
        return state

    def can_take_trade(self) -> tuple[bool, str]:
        state = self.get_or_create_today_state()

        if state.is_locked_out:
            return False, "account_locked_out"

        if state.trades_taken >= self._settings.MAX_TRADES_PER_DAY:
            return False, "max_trades_per_day"

        if state.daily_realized_pnl <= -self._settings.DAILY_LOSS_LIMIT:
            return False, "daily_loss_limit_breached"

        total_pnl = self.total_realized_pnl()
        if (state.starting_balance + total_pnl) < (state.starting_balance - self._settings.MAX_DRAWDOWN):
            return False, "max_drawdown_breached"

        return True, "ok"

    def record_trade_opened(self) -> None:
        state = self.get_or_create_today_state()
        state.trades_taken = (state.trades_taken or 0) + 1
        self._session.commit()
        logger.info("trade_opened", trades_taken=state.trades_taken)

    def record_trade_closed(self, realized_pnl: float) -> None:
        state = self.get_or_create_today_state()
        state.daily_realized_pnl = (state.daily_realized_pnl or 0.0) + realized_pnl
        self._session.commit()

        if state.daily_realized_pnl <= -self._settings.DAILY_LOSS_LIMIT:
            state.is_locked_out = True
            state.lockout_reason = "daily_loss_limit_breached"
            self._session.commit()
            logger.warning(
                "account_locked_out",
                reason="daily_loss_limit_breached",
                daily_pnl=state.daily_realized_pnl,
            )

        logger.info(
            "trade_closed",
            realized_pnl=realized_pnl,
            daily_pnl=state.daily_realized_pnl,
        )

    def total_realized_pnl(self) -> float:
        rows = self._session.query(AccountState.daily_realized_pnl).all()
        return sum(r[0] or 0.0 for r in rows)
