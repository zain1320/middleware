"""SignalR User Hub client for real-time events from ProjectX Gateway."""

from __future__ import annotations

import asyncio
import threading
from typing import Awaitable, Callable

import structlog
from signalrcore.hub_connection_builder import HubConnectionBuilder

logger = structlog.get_logger(__name__)


class UserHubClient:
    """Connects to the ProjectX Gateway User Hub via WebSockets and dispatches
    real-time account, order, position, and trade events into the asyncio loop."""

    def __init__(
        self,
        *,
        hub_url: str,
        token_provider: Callable[[], Awaitable[str]],
        account_id: int,
        on_account: Callable[[dict], Awaitable[None]],
        on_order: Callable[[dict], Awaitable[None]],
        on_position: Callable[[dict], Awaitable[None]],
        on_trade: Callable[[dict], Awaitable[None]],
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        self._hub_url = hub_url
        self._token_provider = token_provider
        self._account_id = account_id
        self._on_account = on_account
        self._on_order = on_order
        self._on_position = on_position
        self._on_trade = on_trade
        self._loop = loop

        self._connected = False
        self._token_lock = threading.Lock()
        self._cached_token: str | None = None

        self._connection = (
            HubConnectionBuilder()
            .with_url(
                hub_url,
                options={
                    "access_token_factory": self._sync_token_factory,
                    "skip_negotiation": True,
                },
            )
            .with_automatic_reconnect(
                {
                    "type": "raw",
                    "keep_alive_interval": 10,
                    "reconnect_interval": 5,
                    "max_attempts": 10,
                }
            )
            .build()
        )

        self._register_handlers()

    @property
    def connected(self) -> bool:
        return self._connected

    def _sync_token_factory(self) -> str:
        """Return a JWT synchronously. If the cached token is missing or expired,
        trigger re-auth via the async token_provider on the event loop and block
        until it completes."""
        with self._token_lock:
            if self._cached_token is None:
                future = asyncio.run_coroutine_threadsafe(
                    self._token_provider(), self._loop
                )
                self._cached_token = future.result(timeout=30)
            return self._cached_token

    def _invalidate_token(self) -> None:
        with self._token_lock:
            self._cached_token = None

    def _register_handlers(self) -> None:
        self._connection.on("GatewayUserAccount", self._handle_account)
        self._connection.on("GatewayUserOrder", self._handle_order)
        self._connection.on("GatewayUserPosition", self._handle_position)
        self._connection.on("GatewayUserTrade", self._handle_trade)

        self._connection.on_open(self._on_connected)
        self._connection.on_close(self._on_disconnected)
        self._connection.on_reconnect(self._on_reconnected)
        self._connection.on_error(self._on_error)

    def _dispatch(
        self, callback: Callable[[dict], Awaitable[None]], payload: dict
    ) -> None:
        """Bridge from worker thread into the main asyncio event loop."""
        asyncio.run_coroutine_threadsafe(callback(payload), self._loop)

    def _handle_account(self, args: list) -> None:
        payload = args[0] if args else {}
        logger.debug("gateway_user_account_event", payload=payload)
        self._dispatch(self._on_account, payload)

    def _handle_order(self, args: list) -> None:
        payload = args[0] if args else {}
        logger.debug("gateway_user_order_event", payload=payload)
        self._dispatch(self._on_order, payload)

    def _handle_position(self, args: list) -> None:
        payload = args[0] if args else {}
        logger.debug("gateway_user_position_event", payload=payload)
        self._dispatch(self._on_position, payload)

    def _handle_trade(self, args: list) -> None:
        payload = args[0] if args else {}
        logger.debug("gateway_user_trade_event", payload=payload)
        self._dispatch(self._on_trade, payload)

    def _subscribe_all(self) -> None:
        """Invoke subscription methods on the hub."""
        logger.info("subscribing_to_hub", account_id=self._account_id)
        self._connection.send("SubscribeAccounts", [])
        self._connection.send("SubscribeOrders", [self._account_id])
        self._connection.send("SubscribePositions", [self._account_id])
        self._connection.send("SubscribeTrades", [self._account_id])

    def _on_connected(self) -> None:
        logger.info("user_hub_connected", url=self._hub_url)
        self._connected = True
        self._subscribe_all()

    def _on_disconnected(self) -> None:
        logger.info("user_hub_disconnected")
        self._connected = False

    def _on_reconnected(self) -> None:
        logger.info("user_hub_reconnected", url=self._hub_url)
        self._connected = True
        self._invalidate_token()
        self._subscribe_all()

    def _on_error(self, error) -> None:
        self._connected = False
        if "max_attempts" in str(error).lower() or "reconnect" in str(error).lower():
            logger.critical(
                "user_hub_reconnect_exhausted",
                error=str(error),
                max_attempts=10,
            )
        else:
            logger.error("user_hub_error", error=str(error))

    def start(self) -> None:
        """Open the WebSocket connection and begin receiving events."""
        logger.info("user_hub_starting", url=self._hub_url)
        self._connection.start()

    def stop(self) -> None:
        """Close the WebSocket connection gracefully."""
        logger.info("user_hub_stopping")
        self._connected = False
        self._connection.stop()
