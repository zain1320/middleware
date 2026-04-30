import asyncio
import sys

import structlog
import uvicorn

from core.config import Settings
from core.database import init_db, get_session_factory
from core.logging_setup import setup_logging
from execution.topstep_client import TopstepClient
from execution.contract_resolver import ContractResolver
from execution.realtime_client import UserHubClient
from risk.position_sizer import PositionSizer
from risk.risk_manager import RiskManager
from engine.coordinator import TradeCoordinator
from engine.event_handlers import (
    handle_user_account,
    handle_user_order,
    handle_user_position,
    handle_user_trade,
)
from ingestion.webhook_app import create_app

logger = structlog.get_logger(__name__)


def pick_account(accounts: list[dict], name_filter: str, dry_run: bool = False) -> int:
    for acct in accounts:
        if not acct.get("canTrade"):
            continue
        if name_filter and not dry_run and name_filter not in acct.get("name", ""):
            continue
        return acct["id"]
    raise RuntimeError(
        f"No tradable account found (filter={name_filter!r}). "
        f"Available: {[a.get('name') for a in accounts]}"
    )


async def main() -> None:
    settings = Settings()  # type: ignore[call-arg]
    setup_logging(settings.LOG_LEVEL)

    logger.info("starting_trade_engine", dry_run=settings.DRY_RUN)

    init_db(settings.DATABASE_URL)
    session_factory = get_session_factory()

    client = TopstepClient(
        username=settings.PROJECTX_USERNAME,
        api_key=settings.PROJECTX_API_KEY.get_secret_value(),
        base_url=settings.PROJECTX_API_BASE,
        dry_run=settings.DRY_RUN,
    )

    token = await client.authenticate()
    logger.info(
        "authenticated",
        dry_run=settings.DRY_RUN,
        token_preview="***" if not settings.DRY_RUN else "dry-run-synthetic-token",
    )

    accounts = await client.search_accounts(only_active=True)
    account_id = pick_account(accounts, settings.ACCOUNT_NAME_FILTER, dry_run=settings.DRY_RUN)
    logger.info("account_selected", account_id=account_id)

    resolver = ContractResolver(client)
    sizer = PositionSizer(
        starting_balance=settings.ACCOUNT_STARTING_BALANCE,
        risk_pct=settings.RISK_PER_TRADE_PCT,
        max_size=settings.MAX_POSITION_SIZE,
    )

    def risk_factory(session):
        return RiskManager(session, settings)

    coordinator = TradeCoordinator(
        session_factory,
        client=client,
        resolver=resolver,
        sizer=sizer,
        risk_factory=risk_factory,
        settings=settings,
        account_id=account_id,
    )

    app = create_app(coordinator, settings, account_id)

    loop = asyncio.get_event_loop()

    async def on_order(payload):
        await handle_user_order(payload, session_factory)

    async def on_position(payload):
        await handle_user_position(payload, session_factory)

    async def on_trade(payload):
        await handle_user_trade(payload, session_factory, risk_factory)

    async def on_account(payload):
        await handle_user_account(payload)

    realtime = UserHubClient(
        hub_url=settings.PROJECTX_USER_HUB,
        token_provider=client.authenticate,
        account_id=account_id,
        on_account=on_account,
        on_order=on_order,
        on_position=on_position,
        on_trade=on_trade,
        loop=loop,
    )
    
    app.state.realtime_connected = True
    realtime.start()
    logger.info("realtime_hub_enabled")

    async def fallback_sync_loop():
        while True:
            await asyncio.sleep(10)
            await coordinator.sync_pending_trades()

    sync_task = loop.create_task(fallback_sync_loop())

    dry_run_label = " (DRY_RUN=true)" if settings.DRY_RUN else ""
    logger.info(f"Bridge ready{dry_run_label}", bind=f"{settings.BIND_HOST}:{settings.BIND_PORT}")

    config = uvicorn.Config(
        app,
        host=settings.BIND_HOST,
        port=settings.BIND_PORT,
        log_level=settings.LOG_LEVEL.lower(),
    )
    server = uvicorn.Server(config)

    try:
        await server.serve()
    finally:
        sync_task.cancel()
        if realtime is not None:
            realtime.stop()
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
