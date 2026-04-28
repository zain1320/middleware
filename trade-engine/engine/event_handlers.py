import asyncio
import structlog
from datetime import datetime, timezone

from core.models import TradeHistory, TradeStatus, AccountState
from risk.risk_manager import RiskManager

logger = structlog.get_logger(__name__)


async def handle_user_order(payload: dict, db_session_factory) -> None:
    """If status == 2 (Filled) and customTag matches a TradeHistory alert,
    update entry_price = filledPrice, status -> open."""
    order_id = payload.get("id")
    status = payload.get("status")
    account_id = payload.get("accountId")
    contract_id = payload.get("contractId")

    log = logger.bind(
        event="GatewayUserOrder",
        account_id=account_id,
        contract_id=contract_id,
        order_id=order_id,
        status=status,
    )

    if status != 2:
        log.debug("order_status_ignored")
        return

    filled_price = payload.get("filledPrice")

    def _update(session):
        trade = (
            session.query(TradeHistory)
            .filter(TradeHistory.broker_order_id == order_id)
            .first()
        )
        if not trade:
            log.debug("no_matching_trade_for_order")
            return None
        trade.entry_price = filled_price
        trade.status = TradeStatus.OPEN.value
        session.commit()
        return trade.id

    session = db_session_factory()
    try:
        trade_id = await asyncio.to_thread(lambda: _update(session))
        if trade_id:
            log.info("order_filled", trade_id=trade_id, entry_price=filled_price)
    finally:
        await asyncio.to_thread(session.close)


async def handle_user_position(payload: dict, db_session_factory) -> None:
    """If size == 0, find matching TradeHistory by contractId + open status;
    mark it closed."""
    size = payload.get("size")
    account_id = payload.get("accountId")
    contract_id = payload.get("contractId")

    log = logger.bind(
        event="GatewayUserPosition",
        account_id=account_id,
        contract_id=contract_id,
        size=size,
    )

    if size != 0:
        log.debug("position_still_open")
        return

    def _close(session):
        trade = (
            session.query(TradeHistory)
            .filter(
                TradeHistory.contract_id == contract_id,
                TradeHistory.status == TradeStatus.OPEN.value,
            )
            .order_by(TradeHistory.entry_time.desc())
            .first()
        )
        if not trade:
            log.debug("no_open_trade_for_position")
            return None

        pnl = trade.realized_pnl
        if pnl is not None and pnl > 0:
            trade.status = TradeStatus.CLOSED_WIN.value
        elif pnl is not None and pnl < 0:
            trade.status = TradeStatus.CLOSED_LOSS.value
        else:
            trade.status = TradeStatus.CLOSED_BE.value

        trade.exit_time = datetime.now(timezone.utc)
        session.commit()
        return trade.id, trade.status

    session = db_session_factory()
    try:
        result = await asyncio.to_thread(lambda: _close(session))
        if result:
            trade_id, final_status = result
            log.info("position_closed", trade_id=trade_id, status=final_status)
    finally:
        await asyncio.to_thread(session.close)


async def handle_user_trade(payload: dict, db_session_factory, risk_factory) -> None:
    """Record fees, accumulate realized P&L. On position-closing trades,
    call risk.record_trade_closed(realized_pnl)."""
    account_id = payload.get("accountId")
    contract_id = payload.get("contractId")
    pnl = payload.get("profitAndLoss")
    fees = payload.get("fees")

    log = logger.bind(
        event="GatewayUserTrade",
        account_id=account_id,
        contract_id=contract_id,
        pnl=pnl,
        fees=fees,
    )

    if pnl is None:
        log.debug("trade_event_no_pnl")
        return

    def _update(session):
        trade = (
            session.query(TradeHistory)
            .filter(
                TradeHistory.contract_id == contract_id,
                TradeHistory.status.in_([
                    TradeStatus.OPEN.value,
                    TradeStatus.PENDING.value,
                ]),
            )
            .order_by(TradeHistory.entry_time.desc())
            .first()
        )
        if not trade:
            log.debug("no_matching_trade_for_pnl_update")
            return False

        trade.realized_pnl = (trade.realized_pnl or 0.0) + pnl
        if fees is not None:
            trade.fees = (trade.fees or 0.0) + fees
        session.flush()

        is_closing = trade.status == TradeStatus.OPEN.value
        if is_closing:
            risk: RiskManager = risk_factory(session)
            risk.record_trade_closed(trade.realized_pnl)

        session.commit()
        return is_closing

    session = db_session_factory()
    try:
        is_closing = await asyncio.to_thread(lambda: _update(session))
        if is_closing:
            log.info("trade_closed_pnl_recorded", realized_pnl=pnl)
        else:
            log.info("trade_pnl_updated", pnl=pnl)
    finally:
        await asyncio.to_thread(session.close)


async def handle_user_account(payload: dict) -> None:
    """Log balance updates."""
    account_id = payload.get("id") or payload.get("accountId")
    balance = payload.get("balance")
    contract_id = payload.get("contractId", "n/a")

    logger.info(
        "account_update",
        event="GatewayUserAccount",
        account_id=account_id,
        contract_id=contract_id,
        balance=balance,
    )
