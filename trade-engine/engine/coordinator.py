import asyncio
import json
import structlog
from sqlalchemy.exc import IntegrityError

from core.schemas import NormalizedSignal, CoordinatorResult
from core.models import SignalRecord, TradeHistory, TradeStatus
from execution.topstep_client import TopstepClient
from execution.contract_resolver import ContractResolver
from risk.position_sizer import PositionSizer
from risk.risk_manager import RiskManager

logger = structlog.get_logger(__name__)


class TradeCoordinator:
    def __init__(
        self,
        db_session_factory,
        *,
        client: TopstepClient,
        resolver: ContractResolver,
        sizer: PositionSizer,
        risk_factory,
        settings,
        account_id: int,
    ) -> None:
        self._db = db_session_factory
        self._client = client
        self._resolver = resolver
        self._sizer = sizer
        self._risk_factory = risk_factory
        self._settings = settings
        self._account_id = account_id

    async def process_signal(self, signal: NormalizedSignal) -> CoordinatorResult:
        log = logger.bind(
            alert_id=signal.alert_id,
            account_id=self._account_id,
        )

        # ── Step 1: Persist SignalRecord ──────────────────────────────
        def _persist_signal(session):
            record = SignalRecord(
                alert_id=signal.alert_id,
                source="tradingview",
                symbol_root=signal.symbol_root,
                direction=signal.direction,
                suggested_sl_ticks=signal.sl_ticks,
                suggested_tp_ticks=signal.tp_ticks,
                raw_payload=json.dumps(signal.raw),
                status="received",
            )
            session.add(record)
            session.flush()
            return record

        session = self._db()
        try:
            try:
                record = await asyncio.to_thread(lambda: _persist_signal(session))
                await asyncio.to_thread(session.commit)
            except IntegrityError:
                await asyncio.to_thread(session.rollback)
                log.warning("duplicate_signal")
                return CoordinatorResult(accepted=False, reason="duplicate")

            log = log.bind(signal_id=record.id)
            log.info("signal_persisted", direction=signal.direction)

            # ── Step 2: Handle close ──────────────────────────────────
            if signal.direction == "close":
                contract = await self._resolver.resolve(signal.symbol_root)
                log = log.bind(contract_id=contract["id"])
                log.info("closing_position", dry_run=self._client._dry_run)

                await self._client.close_position(
                    account_id=self._account_id,
                    contract_id=contract["id"],
                )

                await asyncio.to_thread(
                    lambda: self._update_signal_status(session, record, "accepted")
                )
                return CoordinatorResult(
                    accepted=True,
                    reason="close_sent",
                    signal_id=record.id,
                )

            # ── Step 3: Risk gate ─────────────────────────────────────
            risk: RiskManager = self._risk_factory(session)
            can, reason = await asyncio.to_thread(risk.can_take_trade)
            if not can:
                log.warning("risk_rejected", reason=reason)
                await asyncio.to_thread(
                    lambda: self._update_signal_status(session, record, "rejected")
                )
                return CoordinatorResult(
                    accepted=False,
                    reason=reason,
                    signal_id=record.id,
                )

            # ── Step 4: Resolve contract ──────────────────────────────
            contract = await self._resolver.resolve(signal.symbol_root)
            log = log.bind(contract_id=contract["id"])

            # ── Step 5: Reverse — close opposite position first ───────
            if signal.reverse:
                positions = await self._client.search_open_positions(self._account_id)
                for pos in positions:
                    if pos.get("contractId") == contract["id"]:
                        log.info("reverse_closing_opposite", dry_run=self._client._dry_run)
                        await self._client.close_position(
                            account_id=self._account_id,
                            contract_id=contract["id"],
                        )
                        await asyncio.sleep(2)
                        break

            # ── Step 6: Compute size ──────────────────────────────────
            sl_ticks = signal.sl_ticks or self._settings.DEFAULT_SL_TICKS
            tp_ticks = signal.tp_ticks or self._settings.DEFAULT_TP_TICKS

            computed_size = self._sizer.size(
                sl_ticks=sl_ticks,
                tick_value=contract["tickValue"],
            )
            size = computed_size
            if signal.size:
                size = min(size, signal.size)
            size = min(size, self._settings.MAX_POSITION_SIZE)

            if size == 0:
                log.warning("size_zero_rejected")
                await asyncio.to_thread(
                    lambda: self._update_signal_status(session, record, "rejected")
                )
                return CoordinatorResult(
                    accepted=False,
                    reason="size_zero",
                    signal_id=record.id,
                )

            # ── Step 7: Determine side ────────────────────────────────
            side = 0 if signal.direction == "buy" else 1

            # ── Step 8: Place bracket market order ────────────────────
            log.info(
                "placing_order",
                side=side,
                size=size,
                sl_ticks=sl_ticks,
                tp_ticks=tp_ticks,
                dry_run=self._client._dry_run,
            )

            response = await self._client.place_bracket_market_order(
                account_id=self._account_id,
                contract_id=contract["id"],
                side=side,
                size=size,
                sl_ticks=sl_ticks,
                tp_ticks=tp_ticks,
                custom_tag=signal.alert_id[:32],
            )

            # ── Step 9: Record TradeHistory ───────────────────────────
            def _insert_trade(session):
                trade = TradeHistory(
                    broker_order_id=response.get("orderId"),
                    signal_id=record.id,
                    contract_id=contract["id"],
                    symbol_root=signal.symbol_root,
                    direction=signal.direction,
                    quantity=size,
                    sl_ticks=sl_ticks,
                    tp_ticks=tp_ticks,
                    status=TradeStatus.PENDING.value,
                )
                session.add(trade)
                session.flush()
                return trade

            trade = await asyncio.to_thread(lambda: _insert_trade(session))

            # ── Step 10: Record trade opened in risk manager ──────────
            await asyncio.to_thread(risk.record_trade_opened)

            # ── Step 11: Mark signal accepted ─────────────────────────
            await asyncio.to_thread(
                lambda: self._update_signal_status(session, record, "accepted")
            )

            log.info(
                "order_placed",
                trade_id=trade.id,
                broker_order_id=response.get("orderId"),
                quantity=size,
                dry_run=self._client._dry_run,
            )

            return CoordinatorResult(
                accepted=True,
                reason="ok",
                signal_id=record.id,
                trade_id=trade.id,
                broker_order_id=response.get("orderId"),
                quantity=size,
            )

        except Exception:
            await asyncio.to_thread(session.rollback)
            raise
        finally:
            await asyncio.to_thread(session.close)

    @staticmethod
    def _update_signal_status(session, record: SignalRecord, status: str) -> None:
        record.status = status
        session.commit()

    async def sync_pending_trades(self) -> None:
        """Fallback loop to reconcile stuck PENDING trades if SignalR drops."""
        def _get_pending(session):
            return session.query(TradeHistory).filter(TradeHistory.status == TradeStatus.PENDING.value).all()

        session = self._db()
        try:
            pending_trades = await asyncio.to_thread(lambda: _get_pending(session))
            if not pending_trades:
                return

            try:
                open_orders = await self._client.search_open_orders(self._account_id)
            except Exception as e:
                logger.warning("sync_open_orders_failed", error=str(e))
                return
                
            open_order_ids = {o.get("id") for o in open_orders if "id" in o}
            
            changed = False
            for trade in pending_trades:
                if trade.broker_order_id and trade.broker_order_id not in open_order_ids:
                    logger.info("fallback_sync_detected_fill", trade_id=trade.id, order_id=trade.broker_order_id)
                    trade.status = TradeStatus.OPEN.value
                    changed = True
                    
            if changed:
                await asyncio.to_thread(session.commit)
        except Exception as e:
            await asyncio.to_thread(session.rollback)
            logger.error("sync_pending_trades_failed", error=str(e))
        finally:
            await asyncio.to_thread(session.close)
