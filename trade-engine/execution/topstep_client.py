"""REST client for the ProjectX Gateway API (TopstepX)."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import httpx
import structlog

logger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class ProjectXError(Exception):
    def __init__(self, code: int, message: str | None):
        self.code = code
        self.message = message
        super().__init__(f"ProjectX error {code}: {message}")


class AuthFailure(ProjectXError):
    pass


class RateLimited(ProjectXError):
    pass


# ---------------------------------------------------------------------------
# Token-bucket rate limiter (in-memory)
# ---------------------------------------------------------------------------


class _TokenBucket:
    """Simple token-bucket: *capacity* tokens, refilling at *capacity* per *period* seconds."""

    def __init__(self, capacity: int = 200, period: float = 60.0) -> None:
        self._capacity = capacity
        self._tokens = float(capacity)
        self._period = period
        self._refill_rate = capacity / period
        self._last_refill = time.monotonic()

    def consume(self) -> bool:
        now = time.monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(self._capacity, self._tokens + elapsed * self._refill_rate)
        self._last_refill = now
        if self._tokens >= 1:
            self._tokens -= 1
            return True
        return False


# ---------------------------------------------------------------------------
# Dry-run synthetic data
# ---------------------------------------------------------------------------

_DRY_TOKEN = "dry-run-synthetic-token"

_DRY_ACCOUNT = {
    "id": 99999,
    "name": "DRY_RUN_ACCOUNT",
    "canTrade": True,
    "isVisible": True,
}

_DRY_CONTRACTS = [
    {"id": "CON.F.US.ENQ.H26", "name": "ENQH6", "description": "E-mini Nasdaq: Mar 2026", "tickSize": 0.25, "tickValue": 5.0, "activeContract": True, "symbolId": "F.US.ENQ"},
    {"id": "CON.F.US.MNQ.H26", "name": "MNQH6", "description": "Micro Nasdaq: Mar 2026", "tickSize": 0.25, "tickValue": 0.5, "activeContract": True, "symbolId": "F.US.MNQ"},
    {"id": "CON.F.US.EP.H26", "name": "ESH6", "description": "E-mini S&P 500: Mar 2026", "tickSize": 0.25, "tickValue": 12.5, "activeContract": True, "symbolId": "F.US.EP"},
    {"id": "CON.F.US.MES.H26", "name": "MESH6", "description": "Micro S&P 500: Mar 2026", "tickSize": 0.25, "tickValue": 1.25, "activeContract": True, "symbolId": "F.US.MES"},
    {"id": "CON.F.US.MGC.H26", "name": "MGCH6", "description": "Micro Gold: Mar 2026", "tickSize": 0.10, "tickValue": 1.0, "activeContract": True, "symbolId": "F.US.MGC"},
    {"id": "CON.F.US.MCL.H26", "name": "MCLH6", "description": "Micro Crude Oil: Mar 2026", "tickSize": 0.01, "tickValue": 1.0, "activeContract": True, "symbolId": "F.US.MCL"},
    {"id": "CON.F.US.RTY.H26", "name": "RTYH6", "description": "E-mini Russell: Mar 2026", "tickSize": 0.10, "tickValue": 5.0, "activeContract": True, "symbolId": "F.US.RTY"},
    {"id": "CON.F.US.GCE.H26", "name": "GCH6", "description": "Gold: Mar 2026", "tickSize": 0.10, "tickValue": 10.0, "activeContract": True, "symbolId": "F.US.GCE"},
    {"id": "CON.F.US.CLE.H26", "name": "CLH6", "description": "Crude Oil: Mar 2026", "tickSize": 0.01, "tickValue": 10.0, "activeContract": True, "symbolId": "F.US.CLE"},
]

_DRY_SUCCESS_ENVELOPE: dict = {"success": True, "errorCode": 0, "errorMessage": None}


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class TopstepClient:
    """Async REST client for the TopstepX (ProjectX Gateway) API."""

    def __init__(
        self,
        *,
        username: str,
        api_key: str,
        base_url: str = "https://api.topstepx.com",
        dry_run: bool = True,
    ) -> None:
        self._username = username
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._dry_run = dry_run

        self._token: str | None = None
        self._token_expiry: datetime | None = None

        self._bucket = _TokenBucket(capacity=200, period=60.0)
        self._http = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(10.0),
        )

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------

    async def authenticate(self) -> str:
        if self._dry_run:
            self._token = _DRY_TOKEN
            self._token_expiry = datetime.now(timezone.utc) + timedelta(hours=23)
            logger.info("dry_run.authenticate", token="<synthetic>")
            return self._token

        body = {"userName": self._username, "apiKey": self._api_key}
        data = await self._raw_post("/api/Auth/loginKey", body, auth=False)
        token: str = data["token"]
        self._token = token
        self._token_expiry = datetime.now(timezone.utc) + timedelta(hours=23)
        logger.info("authenticated", expiry=self._token_expiry.isoformat())
        return token

    async def ensure_token(self) -> str:
        if self._token and self._token_expiry and datetime.now(timezone.utc) < self._token_expiry:
            return self._token
        return await self.authenticate()

    # ------------------------------------------------------------------
    # Accounts
    # ------------------------------------------------------------------

    async def search_accounts(self, only_active: bool = True) -> list[dict]:
        if self._dry_run:
            logger.info("dry_run.search_accounts", only_active=only_active)
            return [_DRY_ACCOUNT.copy()]

        data = await self._request("/api/Account/search", {"onlyActiveAccounts": only_active})
        return data["accounts"]

    # ------------------------------------------------------------------
    # Contracts
    # ------------------------------------------------------------------

    async def list_available_contracts(self) -> list[dict]:
        if self._dry_run:
            logger.info("dry_run.list_available_contracts")
            return [c.copy() for c in _DRY_CONTRACTS]

        data = await self._request("/api/Contract/available", {"live": False})
        return data["contracts"]

    async def search_contracts(self, search_text: str, live: bool = False) -> list[dict]:
        if self._dry_run:
            logger.info("dry_run.search_contracts", search_text=search_text, live=live)
            return [c.copy() for c in _DRY_CONTRACTS if search_text.upper() in c["id"]]

        data = await self._request("/api/Contract/search", {"searchText": search_text, "live": live})
        return data["contracts"]

    # ------------------------------------------------------------------
    # Orders
    # ------------------------------------------------------------------

    async def place_bracket_market_order(
        self,
        *,
        account_id: int,
        contract_id: str,
        side: int,
        size: int,
        sl_ticks: int | None = None,
        tp_ticks: int | None = None,
        custom_tag: str | None = None,
    ) -> dict:
        body = self._build_order_body(
            account_id=account_id,
            contract_id=contract_id,
            order_type=2,  # Market
            side=side,
            size=size,
            limit_price=None,
            sl_ticks=sl_ticks,
            tp_ticks=tp_ticks,
            custom_tag=custom_tag,
        )
        if self._dry_run:
            return self._dry_order_response(body)

        data = await self._request("/api/Order/place", body)
        return data

    async def place_limit_order(
        self,
        *,
        account_id: int,
        contract_id: str,
        side: int,
        size: int,
        limit_price: float,
        sl_ticks: int | None = None,
        tp_ticks: int | None = None,
        custom_tag: str | None = None,
    ) -> dict:
        body = self._build_order_body(
            account_id=account_id,
            contract_id=contract_id,
            order_type=1,  # Limit
            side=side,
            size=size,
            limit_price=limit_price,
            sl_ticks=sl_ticks,
            tp_ticks=tp_ticks,
            custom_tag=custom_tag,
        )
        if self._dry_run:
            return self._dry_order_response(body)

        data = await self._request("/api/Order/place", body)
        return data

    async def modify_order(
        self,
        *,
        account_id: int,
        order_id: int,
        size: int | None = None,
        limit_price: float | None = None,
        stop_price: float | None = None,
        trail_price: float | None = None,
    ) -> dict:
        body: dict = {"accountId": account_id, "orderId": order_id}
        if size is not None:
            body["size"] = size
        body["limitPrice"] = limit_price
        body["stopPrice"] = stop_price
        body["trailPrice"] = trail_price

        if self._dry_run:
            logger.info("dry_run.modify_order", **body)
            return {**_DRY_SUCCESS_ENVELOPE, "orderId": order_id}

        data = await self._request("/api/Order/modify", body)
        return data

    async def cancel_order(self, *, account_id: int, order_id: int) -> dict:
        body = {"accountId": account_id, "orderId": order_id}

        if self._dry_run:
            logger.info("dry_run.cancel_order", **body)
            return {**_DRY_SUCCESS_ENVELOPE, "orderId": order_id}

        data = await self._request("/api/Order/cancel", body)
        return data

    async def search_open_orders(self, account_id: int) -> list[dict]:
        if self._dry_run:
            logger.info("dry_run.search_open_orders", account_id=account_id)
            return []

        data = await self._request("/api/Order/searchOpen", {"accountId": account_id})
        return data["orders"]

    # ------------------------------------------------------------------
    # Positions
    # ------------------------------------------------------------------

    async def search_open_positions(self, account_id: int) -> list[dict]:
        if self._dry_run:
            logger.info("dry_run.search_open_positions", account_id=account_id)
            return []

        data = await self._request("/api/Position/searchOpen", {"accountId": account_id})
        return data["positions"]

    async def close_position(self, *, account_id: int, contract_id: str) -> dict:
        body = {"accountId": account_id, "contractId": contract_id}

        if self._dry_run:
            logger.info("dry_run.close_position", **body)
            return {**_DRY_SUCCESS_ENVELOPE}

        data = await self._request("/api/Position/closeContract", body)
        return data

    async def partial_close_position(
        self,
        *,
        account_id: int,
        contract_id: str,
        size: int,
    ) -> dict:
        body = {"accountId": account_id, "contractId": contract_id, "size": size}

        if self._dry_run:
            logger.info("dry_run.partial_close_position", **body)
            return {**_DRY_SUCCESS_ENVELOPE}

        data = await self._request("/api/Position/partialCloseContract", body)
        return data

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_order_body(
        *,
        account_id: int,
        contract_id: str,
        order_type: int,
        side: int,
        size: int,
        limit_price: float | None,
        sl_ticks: int | None,
        tp_ticks: int | None,
        custom_tag: str | None,
    ) -> dict:
        body: dict = {
            "accountId": account_id,
            "contractId": contract_id,
            "type": order_type,
            "side": side,
            "size": size,
            "limitPrice": limit_price,
            "stopPrice": None,
            "trailPrice": None,
            "customTag": custom_tag,
            "stopLossBracket": None,
            "takeProfitBracket": None,
        }
        # Ticks are signed by direction from entry price:
        #   BUY  (side=0): SL is below entry (negative), TP is above (positive)
        #   SELL (side=1): SL is above entry (positive),  TP is below (negative)
        if side == 0:
            sl_sign, tp_sign = -1, 1
        else:
            sl_sign, tp_sign = 1, -1
        if sl_ticks is not None:
            body["stopLossBracket"] = {"ticks": abs(sl_ticks) * sl_sign, "type": 4}
        if tp_ticks is not None:
            body["takeProfitBracket"] = {"ticks": abs(tp_ticks) * tp_sign, "type": 1}
        return body

    def _dry_order_response(self, body: dict) -> dict:
        fake_id = int(time.time() * 1000)
        logger.info("dry_run.place_order", **body, fake_order_id=fake_id)
        return {**_DRY_SUCCESS_ENVELOPE, "orderId": fake_id}

    # ------------------------------------------------------------------
    # HTTP transport
    # ------------------------------------------------------------------

    async def _request(self, path: str, body: dict, *, _retried_auth: bool = False) -> dict:
        """Authenticated POST with auto-refresh on 401 and rate-limit handling."""
        token = await self.ensure_token()
        return await self._authed_post(path, body, token, _retried_auth=_retried_auth)

    async def _authed_post(
        self,
        path: str,
        body: dict,
        token: str,
        *,
        _retried_auth: bool = False,
        _retried_429: bool = False,
    ) -> dict:
        if not self._bucket.consume():
            raise RateLimited(429, "Client-side rate limit exhausted")

        headers = {"Authorization": f"Bearer {token}"}
        resp = await self._http.post(path, json=body, headers=headers)

        if resp.status_code == 401:
            if _retried_auth:
                raise AuthFailure(401, "Authentication failed after re-auth attempt")
            logger.warning("received_401_reauthing", path=path)
            new_token = await self.authenticate()
            return await self._authed_post(path, body, new_token, _retried_auth=True)

        if resp.status_code == 429:
            if _retried_429:
                raise RateLimited(429, "Rate limited after retry")
            logger.warning("received_429_retrying", path=path)
            await _async_sleep(1.0)
            return await self._authed_post(path, body, token, _retried_auth=_retried_auth, _retried_429=True)

        resp.raise_for_status()
        data: dict = resp.json()
        if not data.get("success"):
            raise ProjectXError(data.get("errorCode", -1), data.get("errorMessage"))
        return data

    async def close(self) -> None:
        """Close the underlying httpx client."""
        await self._http.aclose()

    async def _raw_post(self, path: str, body: dict, *, auth: bool = True) -> dict:
        """Low-level POST (used for login where no Bearer token exists yet)."""
        headers: dict[str, str] = {}
        if auth and self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        resp = await self._http.post(path, json=body, headers=headers)
        resp.raise_for_status()
        data: dict = resp.json()
        if not data.get("success"):
            raise ProjectXError(data.get("errorCode", -1), data.get("errorMessage"))
        return data


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

async def _async_sleep(seconds: float) -> None:
    """Asyncio sleep wrapper kept separate for easy mocking in tests."""
    import asyncio
    await asyncio.sleep(seconds)
