# TopstepX Trade Engine — Build Blueprint

**Audience:** This document is written for a coding agent (Claude Code, Cursor, Codex, Aider, etc.) that will produce the codebase. Every API fact is quoted from the official ProjectX Gateway documentation with source URLs included for verification. **Do not invent endpoints, fields, or values that are not in this document. Do not "improve" the API contract. If something is missing, stop and ask.**

The user is in Ontario, Canada and will run this against a TopstepX practice / combine account.

---

## 0. How to use this blueprint

1. Read sections 1 → 4 in full before writing any code.
2. Follow the project layout in §5 exactly. File paths and module names are part of the contract.
3. For every external API call, the request body and field names must come from §3 verbatim. Cross-check by clicking the source URL printed above each table.
4. For every module in §6, implement the public interface as written. Match function signatures and types. Do not add public methods that are not specified.
5. Acceptance criteria in §11 must all pass before declaring the build complete. The unit-test list in §10 is mandatory, not aspirational.
6. When in doubt, prefer fewer features over more. The user wants a tight, auditable engine, not a framework.

---

## 1. Goal

Build a locally-hosted Python middleware that:

- Receives webhook alerts from a TradingView strategy (which emits standard buy/sell/close signals on bar close).
- Authenticates and places orders against the TopstepX practice account via the **ProjectX Gateway API** (host: `api.topstepx.com`).
- Uses **atomic bracket orders** (entry + stop-loss + take-profit submitted in a single request).
- Subscribes to the **ProjectX User Hub (SignalR)** for real-time order, position, and trade events — used to confirm fills, track P&L, and drive a position monitor.
- Enforces **prop-firm risk controls** (max trades/day, daily loss limit, max drawdown, per-trade size cap) before any order is sent.
- Exposes operational controls: kill switch, dry-run mode, structured logs, health endpoint.
- Is safe to leave running overnight on the user's personal machine (laptop or desktop).

The user will expose the service to TradingView via Cloudflare Tunnel. Hosting on VPS / VPN / remote server is **prohibited** by Topstep TOS — see §2.

---

## 2. Hard constraints (read before writing any code)

These are non-negotiable and shape the architecture.

### 2.1 Topstep Terms of Use
> "All trading activity must originate from your personal device. The use of VPS, VPNs, or remote servers is strictly prohibited by Topstep's Terms of Use. Running automation on a VPS or similar service can result in account suspension or removal from the program. Orders made using third-party or custom-built API tools are not eligible for review, adjustment, or reversal by Topstep."
> Source: https://help.topstep.com/en/articles/11187768-topstepx-api-access

Implications:
- Default HTTP server bind: `127.0.0.1`. **Never** default to `0.0.0.0`. The user will tunnel to it via Cloudflare or ngrok.
- Do **not** add Docker production-deployment configs, Kubernetes manifests, AWS/GCP/Render/Fly.io deployment scripts, or anything that implies remote hosting. A `Dockerfile` for **local development** is fine; a deployment guide for cloud is not.

### 2.2 No sandbox API
ProjectX has no sandbox environment. The practice/combine account *is* the safe target. Source: https://help.topstep.com/en/articles/11187768-topstepx-api-access

Implications:
- A `DRY_RUN` flag must short-circuit all order-placement and position-modification calls and return synthetic responses. Default `DRY_RUN=true` in `.env.example`.
- All tests must run with `DRY_RUN=true` and never depend on a live API.

### 2.3 Single source of truth for fills
The broker is authoritative. The local SQLite database is a **mirror**, not a source of truth.

Implications:
- Never mark a trade `closed` locally without observing the corresponding `GatewayUserPosition` (size → 0) or `GatewayUserOrder` (status → Filled/Cancelled) event from the User Hub, or having explicitly issued a successful close call.
- Never compute "current position size" from local state when answering a flatten command — query `/api/Position/searchOpen` first.

### 2.4 Strict prohibitions for the implementing agent

The previous build attempt failed because an agent confidently invented these. Do not repeat them:

- **Do not** invent any of these field names, headers, or endpoints. They do not exist:
  - `X-API-SECRET` header — there is no API secret in ProjectX auth.
  - `entryPrice`, `stopLoss`, `takeProfit` (camelCase, top-level) in order placement — see §3.5 for the real fields.
  - `quantity` field on order placement — the real field is `size`.
  - String values for `side`/`type` (e.g. `"BUY"`, `"BRACKET"`) — these are integer enums.
  - `/orders/bracket`, `/orders/stop-loss` — these endpoints do not exist.
  - `https://api.topstep.com` — wrong host. It is `https://api.topstepx.com`.
- **Do not** place stop-loss and take-profit as separate follow-up orders. Use the `stopLossBracket` and `takeProfitBracket` fields on `/api/Order/place` (§3.5). This is mandatory.
- **Do not** send absolute SL/TP prices on `/api/Order/place`. Brackets are specified in **ticks from entry**.
- **Do not** add a Discord ingestion path. The user uses TradingView only.
- **Do not** add 0.0.0.0 binds, public deployment configs, or VPS scripts.
- **Do not** use `host="0.0.0.0"` in `uvicorn.Config`. Use `127.0.0.1`.
- **Do not** silently retry on auth failure more than once. Two 401s in a row = stop and surface the error.

---

## 3. Verified API reference

Every fact in this section is copied from the ProjectX Gateway docs. Source URL is printed before each subsection. A coding agent **must** match these contracts exactly.

API base: `https://api.topstepx.com`
User Hub:    `https://rtc.topstepx.com/hubs/user`
Market Hub:  `https://rtc.topstepx.com/hubs/market`
Source: https://gateway.docs.projectx.com/docs/getting-started/connection-urls

All REST endpoints are **POST**, accept `Content-Type: application/json`, and return JSON. Authenticated endpoints require `Authorization: Bearer <jwt>`. The standard response envelope is:
```
{ "success": bool, "errorCode": int, "errorMessage": string|null, ... }
```

### 3.1 Authentication — Login with API Key
Source: https://gateway.docs.projectx.com/docs/getting-started/authenticate/authenticate-api-key

`POST /api/Auth/loginKey`

Request:
```json
{ "userName": "string", "apiKey": "string" }
```

Response:
```json
{ "token": "<jwt>", "success": true, "errorCode": 0, "errorMessage": null }
```

Token is valid for **24 hours**. Cache it. Refresh proactively at ~23h.

### 3.2 Validate Session
Source: https://gateway.docs.projectx.com/docs/getting-started/validate-session

`POST /api/Auth/validate`

Request: empty body, with `Authorization: Bearer <jwt>`.

Response:
```json
{ "success": true, "errorCode": 0, "errorMessage": null, "newToken": "<jwt>" }
```

### 3.3 Account — Search
Source: https://gateway.docs.projectx.com/docs/api-reference/account (verified via "Placing Your First Order" page: https://gateway.docs.projectx.com/docs/getting-started/placing-your-first-order)

`POST /api/Account/search`

Request:
```json
{ "onlyActiveAccounts": true }
```

Response:
```json
{
  "accounts": [
    { "id": 1, "name": "TEST_ACCOUNT_1", "canTrade": true, "isVisible": true }
  ],
  "success": true, "errorCode": 0, "errorMessage": null
}
```

### 3.4 Market Data — Available Contracts
Source: https://gateway.docs.projectx.com/docs/api-reference/market-data/available-contracts (verified via placing-your-first-order page)

`POST /api/Contract/available`

Request:
```json
{ "live": false }
```

Response:
```json
{
  "contracts": [
    {
      "id": "CON.F.US.BP6.U25",
      "name": "6BU5",
      "description": "British Pound (Globex): September 2025",
      "tickSize": 0.0001,
      "tickValue": 6.25,
      "activeContract": true,
      "symbolId": "F.US.BP6"
    }
  ],
  "success": true, "errorCode": 0, "errorMessage": null
}
```

`POST /api/Contract/search` — same response shape, up to 20 results.
Source: https://gateway.docs.projectx.com/docs/api-reference/market-data/search-contracts

Request:
```json
{ "searchText": "NQ", "live": false }
```

### 3.5 Orders — Place (with brackets)
Source: https://gateway.docs.projectx.com/docs/api-reference/order/order-place

`POST /api/Order/place`

Request fields:

| Name              | Type    | Required | Notes |
|-------------------|---------|----------|-------|
| `accountId`       | int     | yes      | From `/api/Account/search` |
| `contractId`      | string  | yes      | e.g. `CON.F.US.ENQ.U25` |
| `type`            | int     | yes      | OrderType enum, see below |
| `side`            | int     | yes      | OrderSide enum, see below |
| `size`            | int     | yes      | Number of contracts |
| `limitPrice`      | decimal | optional | For Limit (1) |
| `stopPrice`       | decimal | optional | For Stop (4) |
| `trailPrice`      | decimal | optional | For TrailingStop (5) |
| `customTag`       | string  | optional | Must be unique across the account |
| `stopLossBracket` | object  | optional | `{ "ticks": int, "type": int }` |
| `takeProfitBracket` | object | optional | `{ "ticks": int, "type": int }` |

**Bracket objects** are specified in **ticks from entry**, not absolute prices. To convert from a price-based stop to ticks: `ticks = round(abs(entryPrice - stopPrice) / contract.tickSize)`. Use `stopLossBracket.type = 4` (Stop) and `takeProfitBracket.type = 1` (Limit) by default.

**OrderType enum:**
- `1` = Limit
- `2` = Market
- `3` = StopLimit
- `4` = Stop
- `5` = TrailingStop
- `6` = JoinBid
- `7` = JoinAsk

**OrderSide enum:**
- `0` = Bid (buy)
- `1` = Ask (sell)

Source for enums: https://gateway.docs.projectx.com/docs/realtime/

Example request (market entry with brackets):
```json
{
  "accountId": 465,
  "contractId": "CON.F.US.DA6.M25",
  "type": 2,
  "side": 1,
  "size": 1,
  "limitPrice": null,
  "stopPrice": null,
  "trailPrice": null,
  "customTag": "tv-alert-12345",
  "stopLossBracket": { "ticks": 10, "type": 4 },
  "takeProfitBracket": { "ticks": 20, "type": 1 }
}
```

Response:
```json
{ "orderId": 9056, "success": true, "errorCode": 0, "errorMessage": null }
```

### 3.6 Orders — Modify
Source: https://gateway.docs.projectx.com/docs/api-reference/order/order-modify

`POST /api/Order/modify`

Request:
```json
{
  "accountId": 465,
  "orderId": 26974,
  "size": 1,
  "limitPrice": null,
  "stopPrice": 1604,
  "trailPrice": null
}
```

Response: `{ "success": true, "errorCode": 0, "errorMessage": null }`

The `orderId` here is the integer ID returned by `/api/Order/place` *or* discovered via `/api/Order/searchOpen`. **When modifying a stop-loss bracket, the agent must first locate the child stop order** (see §3.7), not the entry order ID.

### 3.7 Orders — Search Open
Source: https://gateway.docs.projectx.com/docs/api-reference/order/order-search-open

`POST /api/Order/searchOpen`

Request: `{ "accountId": 212 }`

Response:
```json
{
  "orders": [
    {
      "id": 26970,
      "accountId": 212,
      "contractId": "CON.F.US.EP.M25",
      "creationTimestamp": "2025-04-21T19:45:52.105808+00:00",
      "updateTimestamp": "2025-04-21T19:45:52.105808+00:00",
      "status": 1,
      "type": 4,
      "side": 1,
      "size": 1,
      "limitPrice": null,
      "stopPrice": 5138.000000000,
      "filledPrice": null
    }
  ],
  "success": true, "errorCode": 0, "errorMessage": null
}
```

**OrderStatus enum:** `0=None, 1=Open, 2=Filled, 3=Cancelled, 4=Expired, 5=Rejected, 6=Pending`

### 3.8 Orders — Cancel
Source: https://gateway.docs.projectx.com/docs/api-reference/order/order-cancel

`POST /api/Order/cancel`

Request: `{ "accountId": 465, "orderId": 26974 }`

### 3.9 Positions — Search Open
Source: https://gateway.docs.projectx.com/docs/api-reference/positions/search-open-positions

`POST /api/Position/searchOpen`

Request: `{ "accountId": 536 }`

Response:
```json
{
  "positions": [
    {
      "id": 6124,
      "accountId": 536,
      "contractId": "CON.F.US.GMET.J25",
      "creationTimestamp": "2025-04-21T19:52:32.175721+00:00",
      "type": 1,
      "size": 2,
      "averagePrice": 1575.750000000
    }
  ],
  "success": true, "errorCode": 0, "errorMessage": null
}
```

**PositionType enum:** `0=Undefined, 1=Long, 2=Short`

### 3.10 Positions — Close (full)
Source: https://gateway.docs.projectx.com/docs/api-reference/positions/close-positions

`POST /api/Position/closeContract`

Request:
```json
{ "accountId": 536, "contractId": "CON.F.US.GMET.J25" }
```

Response: `{ "success": true, "errorCode": 0, "errorMessage": null }`

This is the correct way to flatten a position. Do **not** simulate it by placing an opposite market order unless `closeContract` is unavailable (it is not unavailable — use it).

### 3.11 Positions — Partial Close
Source: https://gateway.docs.projectx.com/docs/api-reference/positions/close-positions-partial

`POST /api/Position/partialCloseContract`

Request: `{ "accountId": 536, "contractId": "...", "size": 1 }`

### 3.12 Realtime — User Hub (SignalR)
Source: https://gateway.docs.projectx.com/docs/realtime/

URL: `https://rtc.topstepx.com/hubs/user?access_token=<jwt>`

Transport: WebSockets only (`skipNegotiation: true`).

**Invocations (client → server):**
- `SubscribeAccounts` (no args)
- `SubscribeOrders(accountId: int)`
- `SubscribePositions(accountId: int)`
- `SubscribeTrades(accountId: int)`
- Corresponding `Unsubscribe*` methods.

**Events (server → client):**
- `GatewayUserAccount` → `{ id, name, balance, canTrade, isVisible, simulated }`
- `GatewayUserOrder` → order object including `status`, `fillVolume`, `filledPrice`, `customTag`
- `GatewayUserPosition` → `{ id, accountId, contractId, creationTimestamp, type, size, averagePrice }`
- `GatewayUserTrade` → `{ id, accountId, contractId, creationTimestamp, price, profitAndLoss, fees, side, size, voided, orderId }`

A position with `size: 0` (in a `GatewayUserPosition` event) means the position has been closed.

### 3.13 Realtime — Market Hub
Source: https://gateway.docs.projectx.com/docs/realtime/

URL: `https://rtc.topstepx.com/hubs/market?access_token=<jwt>`

**Invocations:**
- `SubscribeContractQuotes(contractId)`
- `SubscribeContractTrades(contractId)`
- `SubscribeContractMarketDepth(contractId)`

**Events:**
- `GatewayQuote(contractId, payload)` — `{ symbol, lastPrice, bestBid, bestAsk, ... }`
- `GatewayTrade(contractId, payload)`
- `GatewayDepth(contractId, payload)`

### 3.14 Rate limits
Source: https://gateway.docs.projectx.com/docs/getting-started/rate-limits

- `POST /api/History/retrieveBars`: **50 requests / 30 seconds**
- All other endpoints: **200 requests / 60 seconds**
- Exceeding returns HTTP 429.

### 3.15 TradingView webhook constraints
Source: https://www.tradingview.com/support/solutions/43000529348-how-to-configure-webhook-alerts/

- Source IPs to allowlist: `52.89.214.238`, `34.212.75.30`, `54.218.53.128`, `52.32.178.7`
- Only ports 80 and 443 accepted in webhook URLs.
- 3-second timeout — webhook handler **must** respond in well under 3 seconds.
- No IPv6.
- TradingView account requires 2FA + Pro plan or higher to use webhooks.

---

## 4. Architecture overview

```
TradingView Strategy Alert
         │ POST JSON (≤3s budget)
         ▼
Cloudflare Tunnel  ──►  127.0.0.1:8000 (FastAPI)
                               │
                               ▼
                        ingestion/webhook_app.py
                          ├─ verify shared secret
                          ├─ check kill switch
                          ├─ dedupe by alert id
                          └─ enqueue NormalizedSignal
                               │
                               ▼
                        engine/coordinator.py
                          ├─ persist SignalRecord
                          ├─ risk check (RiskManager)
                          ├─ size (PositionSizer)
                          ├─ resolve contract (ContractResolver)
                          └─ place_bracket(...) on TopstepClient
                               │
                               ▼
                        execution/topstep_client.py
                          ├─ POST /api/Auth/loginKey (cached)
                          └─ POST /api/Order/place (with brackets)
                               │
                               ▼                ▲
                       api.topstepx.com         │ fills, position changes,
                                                │ trade P&L
                               │                │
                               ▼                │
                       rtc.topstepx.com  ──►  execution/realtime_client.py
                       (User Hub WebSocket)     │
                                                ▼
                                        engine/event_handlers.py
                                          ├─ update TradeHistory
                                          ├─ update AccountState (daily P&L)
                                          └─ trigger trailing logic
```

Threading model:
- **One asyncio event loop** runs FastAPI (uvicorn), the realtime client, and the trailing monitor concurrently.
- The `signalrcore` library uses a worker thread under the hood — bridge events into the asyncio loop with `loop.call_soon_threadsafe`.
- Database access is synchronous SQLAlchemy. Run DB writes in `asyncio.to_thread(...)` to avoid blocking the event loop.

---

## 5. Project layout

```
trade-engine/
├── pyproject.toml
├── README.md
├── .env.example
├── .gitignore
├── KILL_SWITCH.example          # touch KILL_SWITCH (no extension) to halt
├── main.py                      # entrypoint; runs uvicorn + realtime + monitor
├── core/
│   ├── __init__.py
│   ├── config.py                # pydantic-settings Settings
│   ├── database.py              # SQLAlchemy engine/session/Base
│   ├── models.py                # ORM tables
│   ├── schemas.py               # pydantic schemas (NormalizedSignal, etc.)
│   └── logging_setup.py         # structured logging config
├── ingestion/
│   ├── __init__.py
│   └── webhook_app.py           # FastAPI app + /webhook + /health
├── execution/
│   ├── __init__.py
│   ├── topstep_client.py        # REST client (auth, orders, positions)
│   ├── contract_resolver.py     # symbol root → active contractId, with cache
│   └── realtime_client.py       # SignalR User Hub client
├── risk/
│   ├── __init__.py
│   ├── risk_manager.py          # daily/drawdown/trade-count gates
│   └── position_sizer.py        # tick-based sizing
├── engine/
│   ├── __init__.py
│   ├── coordinator.py           # signal → order pipeline
│   ├── event_handlers.py        # consumes GatewayUser* events → updates DB
│   └── trailing_monitor.py      # Option C trailing logic (optional v2)
├── tests/
│   ├── conftest.py
│   ├── test_schemas.py
│   ├── test_webhook_app.py
│   ├── test_position_sizer.py
│   ├── test_risk_manager.py
│   ├── test_contract_resolver.py
│   ├── test_topstep_client.py   # uses respx to mock httpx
│   ├── test_coordinator.py
│   └── test_event_handlers.py
└── docs/
    └── tradingview-alert-setup.md
```

---

## 6. Module specifications

### 6.1 `core/config.py`

Use `pydantic-settings` (not raw `os.getenv`). Provide a `Settings` class loaded from `.env`:

```python
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ProjectX / TopstepX (verified field names — do not rename)
    PROJECTX_USERNAME: str
    PROJECTX_API_KEY: SecretStr
    PROJECTX_API_BASE: str = "https://api.topstepx.com"
    PROJECTX_USER_HUB: str = "https://rtc.topstepx.com/hubs/user"
    PROJECTX_MARKET_HUB: str = "https://rtc.topstepx.com/hubs/market"
    ACCOUNT_NAME_FILTER: str = ""   # substring match; "" means first canTrade=true

    # Webhook auth
    WEBHOOK_SECRET: SecretStr
    BIND_HOST: str = "127.0.0.1"
    BIND_PORT: int = 8000

    # Risk (Topstep $50K combine defaults)
    ACCOUNT_STARTING_BALANCE: float = 50000.0
    PROFIT_TARGET: float = 3000.0
    MAX_DRAWDOWN: float = 2000.0
    DAILY_LOSS_LIMIT: float = 1000.0
    RISK_PER_TRADE_PCT: float = 0.5
    MAX_TRADES_PER_DAY: int = 5
    MAX_POSITION_SIZE: int = 1

    # Defaults applied when alert omits values
    DEFAULT_SYMBOL_ROOT: str = "ENQ"
    DEFAULT_SL_TICKS: int = 40
    DEFAULT_TP_TICKS: int = 80

    # Operational
    DRY_RUN: bool = True
    KILL_SWITCH_FILE: str = "KILL_SWITCH"
    DATABASE_URL: str = "sqlite:///./trade_engine.db"
    LOG_LEVEL: str = "INFO"

settings = Settings()  # type: ignore[call-arg]
```

`.env.example` must mirror these with placeholder values and inline comments, and ship with `DRY_RUN=true`.

### 6.2 `core/models.py`

Three tables. Critical fix vs the previous attempt: **string defaults must be enum `.value`, not the enum member.**

```python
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
    alert_id = Column(String, unique=True, index=True)         # idempotency key
    source = Column(String, default=SignalSource.TRADINGVIEW.value, index=True)
    received_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)
    symbol_root = Column(String, index=True)
    direction = Column(String)              # "buy" | "sell" | "close"
    suggested_sl_ticks = Column(Integer, nullable=True)
    suggested_tp_ticks = Column(Integer, nullable=True)
    raw_payload = Column(String)            # JSON-serialized
    status = Column(String, default="received")  # received|accepted|rejected|duplicate

class TradeHistory(Base):
    __tablename__ = "trade_history"
    id = Column(Integer, primary_key=True)
    signal_id = Column(Integer, nullable=True, index=True)
    broker_order_id = Column(Integer, nullable=True, index=True)  # entry order id
    broker_position_id = Column(Integer, nullable=True, index=True)
    contract_id = Column(String, index=True)
    symbol_root = Column(String, index=True)
    direction = Column(String)              # "buy" | "sell"
    quantity = Column(Integer)
    entry_price = Column(Float, nullable=True)
    sl_ticks = Column(Integer, nullable=True)
    tp_ticks = Column(Integer, nullable=True)
    status = Column(String, default=TradeStatus.PENDING.value, index=True)
    entry_time = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    exit_time = Column(DateTime, nullable=True)
    exit_price = Column(Float, nullable=True)
    realized_pnl = Column(Float, nullable=True)   # in dollars
    fees = Column(Float, nullable=True)

class AccountState(Base):
    __tablename__ = "account_state"
    trading_date = Column(Date, primary_key=True)  # one row per UTC trading day
    starting_balance = Column(Float)
    daily_realized_pnl = Column(Float, default=0.0)
    trades_taken = Column(Integer, default=0)
    is_locked_out = Column(Boolean, default=False)
    lockout_reason = Column(String, nullable=True)
```

### 6.3 `core/schemas.py`

Pydantic v2 schemas. Add a `direction` field that accepts `buy|sell|close` (case-insensitive).

```python
from typing import Literal, Any
from datetime import datetime, timezone
from pydantic import BaseModel, Field, field_validator

class TradingViewWebhookPayload(BaseModel):
    secret: str
    id: str | None = None
    action: str               # "buy" | "sell" | "close" | "flat" | "exit"
    symbol: str | None = None
    size: int | None = None
    sl_ticks: int | None = None
    tp_ticks: int | None = None
    order_type: int | None = 2     # default Market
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
```

### 6.4 `execution/topstep_client.py`

This is **the** file. Every previous attempt got this wrong. Implement against §3 verbatim.

Public interface:

```python
class TopstepClient:
    def __init__(self, *, username: str, api_key: str, base_url: str, dry_run: bool = True) -> None: ...

    async def authenticate(self) -> str:
        """POST /api/Auth/loginKey. Returns JWT, caches expiry at now+23h."""

    async def ensure_token(self) -> str:
        """Returns cached JWT, re-auths if missing or within 1h of expiry."""

    async def search_accounts(self, only_active: bool = True) -> list[dict]:
        """POST /api/Account/search."""

    async def list_available_contracts(self) -> list[dict]:
        """POST /api/Contract/available with {live: false}."""

    async def search_contracts(self, search_text: str, live: bool = False) -> list[dict]:
        """POST /api/Contract/search."""

    async def place_bracket_market_order(
        self,
        *,
        account_id: int,
        contract_id: str,
        side: int,                  # 0=buy, 1=sell
        size: int,
        sl_ticks: int | None = None,
        tp_ticks: int | None = None,
        custom_tag: str | None = None,
    ) -> dict:
        """POST /api/Order/place with type=2 and brackets in ticks. Returns full response."""

    async def place_limit_order(self, ...) -> dict: ...
    async def modify_order(self, *, account_id: int, order_id: int, ...) -> dict: ...
    async def cancel_order(self, *, account_id: int, order_id: int) -> dict: ...
    async def search_open_orders(self, account_id: int) -> list[dict]: ...
    async def search_open_positions(self, account_id: int) -> list[dict]: ...
    async def close_position(self, *, account_id: int, contract_id: str) -> dict: ...
    async def partial_close_position(self, *, account_id: int, contract_id: str, size: int) -> dict: ...
```

Implementation requirements:
1. Use `httpx.AsyncClient` with a 10-second timeout. Reuse a single client instance for the lifetime of `TopstepClient`.
2. Serialize calls so a 401 triggers re-auth exactly once and the original call is retried exactly once. Two consecutive 401s → raise `AuthFailure`.
3. On every request, after parsing JSON, if `success != true`, raise `ProjectXError(errorCode, errorMessage)`.
4. **Dry-run mode** (`dry_run=True`): every method must short-circuit before the HTTP call and return a synthetic-but-shape-compatible response. For order placement, generate a fake `orderId` with `int(time.time() * 1000)`. Log every dry-run call at INFO with the full payload that would have been sent.
5. Honor rate limits: a simple in-memory token bucket (200 tokens, refill 200/60s) shared across all non-`/History/retrieveBars` calls is sufficient. On 429, sleep 1s and retry once; on second 429, raise `RateLimited`.
6. Never log the JWT or API key. Mask credentials in any error output.

Custom exceptions in this module:
```python
class ProjectXError(Exception):
    def __init__(self, code: int, message: str | None): ...
class AuthFailure(ProjectXError): ...
class RateLimited(ProjectXError): ...
```

### 6.5 `execution/contract_resolver.py`

```python
class ContractResolver:
    def __init__(self, client: TopstepClient, ttl_seconds: int = 3600): ...

    async def resolve(self, symbol_root: str) -> dict:
        """
        Returns the active front-month contract for a root symbol.
        Output keys (verified): id, name, description, tickSize, tickValue, activeContract, symbolId.
        Raises ContractNotFound if no active contract matches.
        """
```

Algorithm:
1. Check in-memory cache; if hit and within TTL, return.
2. Call `client.list_available_contracts()`.
3. Filter `activeContract == true` AND `id` contains `f".{symbol_root.upper()}."` as a segment.
4. If multiple match (e.g. quarterly + serial), pick the one whose `id` sorts lowest (lexicographic on `CON.F.US.<ROOT>.<MONTH><YY>` works for chronological ordering when years are 2-digit and within the same decade — flag this in a comment as a known limitation).
5. Cache and return.
6. Cache must be invalidated if the cached contract has `activeContract: false` on a fresh fetch.

### 6.6 `risk/position_sizer.py`

```python
class PositionSizer:
    def __init__(self, *, starting_balance: float, risk_pct: float, max_size: int) -> None: ...

    def size(
        self,
        *,
        sl_ticks: int,
        tick_value: float,    # dollars per tick per contract, from contract metadata
    ) -> int:
        """
        risk_dollars = starting_balance * risk_pct / 100
        per_contract_risk = sl_ticks * tick_value
        if per_contract_risk == 0: return 0
        size = floor(risk_dollars / per_contract_risk)
        return max(1, min(size, max_size)) if size >= 1 else 0
        """
```

Tests must verify: ENQ ($5/tick) with 40-tick stop at $50K balance and 0.5% risk = $250 / ($5 * 40) = 1.25 → 1 contract. MNQ ($0.50/tick) same setup → 12.5 → capped to `MAX_POSITION_SIZE`.

### 6.7 `risk/risk_manager.py`

```python
class RiskManager:
    def __init__(self, db_session, settings): ...

    def get_or_create_today_state(self) -> AccountState:
        """One AccountState row per UTC date. Resets daily_realized_pnl on new date."""

    def can_take_trade(self) -> tuple[bool, str]:
        """
        Returns (True, "ok") or (False, reason).
        Reasons:
          - "kill_switch_active"  (caller passes this in; risk manager doesn't read filesystem)
          - "max_trades_per_day"
          - "daily_loss_limit_breached"
          - "max_drawdown_breached"
          - "account_locked_out"
        """

    def record_trade_opened(self) -> None: ...
    def record_trade_closed(self, realized_pnl: float) -> None:
        """Update daily_realized_pnl. If exceeds DAILY_LOSS_LIMIT, set is_locked_out."""

    def total_realized_pnl(self) -> float: ...
```

Drawdown calculation: `MAX_DRAWDOWN` is breached if `(starting_balance + total_realized_pnl) < (starting_balance - MAX_DRAWDOWN)`. Rolling/trailing drawdown logic is out of scope for v1.

### 6.8 `engine/coordinator.py`

```python
class TradeCoordinator:
    def __init__(self, db_session, *, client: TopstepClient, resolver: ContractResolver,
                 sizer: PositionSizer, risk: RiskManager, settings) -> None: ...

    async def process_signal(self, signal: NormalizedSignal) -> CoordinatorResult: ...
```

`process_signal` flow:
1. Persist `SignalRecord` (atomically; abort if `alert_id` already exists → return `accepted=False, reason="duplicate"`).
2. If `signal.direction == "close"`:
   - Resolve contract.
   - Call `client.close_position(...)`.
   - Mark signal `accepted`.
   - Return.
3. Risk gate: `can, reason = risk.can_take_trade()`. If not `can`, mark signal `rejected` with reason, return.
4. Resolve contract (`ContractResolver.resolve(signal.symbol_root)`).
5. If `signal.reverse` and an opposite position exists for this contract → `client.close_position(...)` first, await position-flat event up to 2 seconds, then continue.
6. Compute size: `sizer.size(sl_ticks=signal.sl_ticks or DEFAULT_SL_TICKS, tick_value=contract.tickValue)`. Clamp to `signal.size` if user-specified. If size == 0 → reject signal.
7. Call `client.place_bracket_market_order(...)` with `customTag=signal.alert_id[:32]`.
8. Insert `TradeHistory` with `broker_order_id` from response, `status=PENDING`, `quantity=size`, `sl_ticks`, `tp_ticks`.
9. `risk.record_trade_opened()`.
10. Return `CoordinatorResult(accepted=True, ...)`.

Total handler time budget: **<1.5 seconds** in non-dry-run mode, to stay well under TradingView's 3s cancel.

### 6.9 `ingestion/webhook_app.py`

FastAPI app with two endpoints:

- `GET /health` → `{ok: true, dry_run, kill_switch_active, last_signal_at, account_id}`
- `POST /webhook` → accepts `TradingViewWebhookPayload`, validates, returns `CoordinatorResult` JSON.

Behavior:
1. Read raw body. Parse as JSON. On parse error → 400.
2. Validate against `TradingViewWebhookPayload` schema. On schema error → 400.
3. Compare `payload.secret` to `settings.WEBHOOK_SECRET.get_secret_value()`. Mismatch → 401. Use constant-time comparison (`secrets.compare_digest`).
4. If `os.path.exists(settings.KILL_SWITCH_FILE)` → 503 with body `{accepted: false, reason: "kill_switch_active"}`.
5. Build `alert_id`: `payload.id` if provided, else `f"{payload.action}-{int(time.time()*1000)}"`.
6. Construct `NormalizedSignal` and call `coordinator.process_signal(...)`.
7. Return the `CoordinatorResult` as JSON. **Always return within 2 seconds** even if execution is in progress; if needed, fire-and-forget the coordinator call after persisting the SignalRecord (configurable; default is synchronous because order placement is fast enough).

Optional but recommended: an IP allowlist middleware that defaults to allowing TradingView's four IPs (§3.15) plus `127.0.0.1`. Disabled if `BIND_HOST=127.0.0.1` and the user is going through a tunnel (the tunnel rewrites source IPs). Make this configurable via `ENFORCE_TV_IP_ALLOWLIST: bool = False`.

### 6.10 `execution/realtime_client.py`

Use `signalrcore` (`pip install signalrcore`).

```python
class UserHubClient:
    def __init__(self, *, hub_url: str, token_provider: Callable[[], Awaitable[str]],
                 account_id: int, on_account, on_order, on_position, on_trade,
                 loop: asyncio.AbstractEventLoop) -> None: ...

    def start(self) -> None: ...
    def stop(self) -> None: ...
```

Implementation:
1. Build connection via `HubConnectionBuilder().with_url(hub_url, options={"access_token_factory": <sync wrapper around token_provider>, "skip_negotiation": True}).with_automatic_reconnect({"type": "raw", "keep_alive_interval": 10, "reconnect_interval": 5, "max_attempts": 10}).build()`.
2. Register handlers for `GatewayUserAccount`, `GatewayUserOrder`, `GatewayUserPosition`, `GatewayUserTrade`.
3. **Bridge to asyncio:** each handler is invoked on a worker thread. It must call `asyncio.run_coroutine_threadsafe(callback(payload), self.loop)` to dispatch into the main event loop. **Do not** call async DB code directly from the handler thread.
4. On (re)connect, invoke `SubscribeAccounts`, `SubscribeOrders(account_id)`, `SubscribePositions(account_id)`, `SubscribeTrades(account_id)`. Re-invoke on every reconnect.
5. `access_token_factory` returns the JWT string synchronously; if the cached token is missing/expired, the wrapper triggers a re-auth via `asyncio.run_coroutine_threadsafe`.

### 6.11 `engine/event_handlers.py`

Pure functions / coroutines that take a parsed event payload and a DB session, and update local state:

```python
async def handle_user_order(payload: dict, db_session_factory) -> None:
    """If status == 2 (Filled) and customTag matches a TradeHistory.signal_id alert,
    update entry_price = filledPrice, status -> open."""

async def handle_user_position(payload: dict, db_session_factory) -> None:
    """If size == 0, find matching TradeHistory by contractId+broker_position_id+open;
    close it. Compute realized_pnl from sum of recent GatewayUserTrade.profitAndLoss for
    this contract (or use the cumulative pnl tracked elsewhere)."""

async def handle_user_trade(payload: dict, db_session_factory, risk: RiskManager) -> None:
    """Record fees, accumulate realized P&L for the day. On position close, call
    risk.record_trade_closed(realized_pnl)."""

async def handle_user_account(payload: dict, ...) -> None:
    """Optional: log balance updates."""
```

Constraints:
- All DB work via `await asyncio.to_thread(...)`.
- All log lines include `account_id`, `contract_id`, and event type.

### 6.12 `engine/trailing_monitor.py` (v2 — optional for first release)

Skip in v1 unless explicitly requested. If implemented:
- Subscribe to Market Hub `GatewayQuote` for active position contracts only.
- Maintain a per-trade state machine: `INITIAL → BE → TRAIL_0_5R → TRAIL_1R → CLOSE_AT_2R`.
- At each transition, call `client.modify_order(...)` on the **child stop order** (looked up via `search_open_orders` and matched on contract+side+stop type) — not the entry order.
- At +2R, call `client.close_position(...)`.

### 6.13 `main.py`

```python
async def main() -> None:
    setup_logging(settings.LOG_LEVEL)
    init_db()
    client = TopstepClient(username=settings.PROJECTX_USERNAME,
                           api_key=settings.PROJECTX_API_KEY.get_secret_value(),
                           base_url=settings.PROJECTX_API_BASE,
                           dry_run=settings.DRY_RUN)
    await client.authenticate()
    accounts = await client.search_accounts(only_active=True)
    account_id = pick_account(accounts, settings.ACCOUNT_NAME_FILTER)

    resolver = ContractResolver(client)
    sizer = PositionSizer(...)
    db_factory = lambda: SessionLocal()
    risk = RiskManager(...)   # created per request inside coordinator
    coordinator = ...

    app.state.coordinator = coordinator
    app.state.account_id = account_id
    app.state.client = client

    realtime = UserHubClient(...)
    realtime.start()

    config = uvicorn.Config(app, host=settings.BIND_HOST, port=settings.BIND_PORT, log_level=settings.LOG_LEVEL.lower())
    server = uvicorn.Server(config)
    await server.serve()

if __name__ == "__main__":
    asyncio.run(main())
```

---

## 7. Webhook contract (user → engine)

The TradingView alert message body is JSON. **The user controls this string in TradingView's alert dialog**, not the strategy script. Document this in `docs/tradingview-alert-setup.md`.

Required fields:
- `secret`: matches `WEBHOOK_SECRET` in `.env`
- `action`: `"buy"` | `"sell"` | `"close"` | `"flat"` | `"exit"`

Optional fields (with engine-side defaults):
- `id`: idempotency key. Recommended TradingView template: `{{strategy.order.id}}-{{time}}`.
- `symbol`: symbol root (`"ENQ"`, `"MNQ"`, `"MES"`, `"MGC"`, etc.). Defaults to `DEFAULT_SYMBOL_ROOT`.
- `size`: integer; clamped to `MAX_POSITION_SIZE`.
- `sl_ticks`, `tp_ticks`: integers; defaults from settings.
- `order_type`: 1=Limit, 2=Market (default), 4=Stop.
- `limit_price`, `stop_price`: required if `order_type` is 1 or 4.
- `reverse`: boolean; if true, flatten any opposite position before entering.

Example alert message in TradingView:
```json
{
  "secret": "PASTE_WEBHOOK_SECRET",
  "id": "{{strategy.order.id}}-{{time}}",
  "action": "{{strategy.order.action}}",
  "symbol": "ENQ",
  "size": 1,
  "sl_ticks": 40,
  "tp_ticks": 80
}
```

`{{strategy.order.action}}` is replaced by TradingView with `"buy"` or `"sell"` at fire time.

---

## 8. End-to-end flow walkthrough

For acceptance testing, the following sequence must work in dry-run mode:

1. User starts `python main.py` with `DRY_RUN=true`. Logs show: "Authenticated to ProjectX (dry-run synthetic token)", "Selected account id=N name=...", "Resolved ENQ → CON.F.US.ENQ.X##".
2. `GET /health` returns `{ok: true, dry_run: true, kill_switch_active: false, account_id: N}`.
3. User POSTs a synthetic alert: `{"secret":"...","action":"buy","symbol":"ENQ","size":1,"sl_ticks":40,"tp_ticks":80}`.
4. Logs show: signal persisted (id=1), risk checks passed, contract resolved, "DRY-RUN place_bracket_market_order accountId=N contractId=... type=2 side=0 size=1 sl_bracket={ticks:40,type:4} tp_bracket={ticks:80,type:1} customTag=buy-...", trade history row inserted (id=1, status=pending).
5. Response: `{accepted: true, signal_id: 1, trade_id: 1, broker_order_id: <synthetic>, quantity: 1, reason: "ok"}` within 200ms.
6. Duplicate POST with the same `id` → `{accepted: false, reason: "duplicate"}`.
7. POST with bad secret → 401.
8. `touch KILL_SWITCH; POST /webhook` → 503 with `kill_switch_active`.
9. Configure ten consecutive synthetic buys → 6th is rejected with `max_trades_per_day` (assuming `MAX_TRADES_PER_DAY=5`).

---

## 9. Operational behaviour

### 9.1 Logging
Use `structlog` or stdlib `logging` configured for JSON-line output to both `bridge.log` (rotating, 10MB × 5) and stderr. Every order-related log must include: `alert_id`, `account_id`, `contract_id`, `dry_run`. Never log the API key, JWT, or `secret`.

### 9.2 Kill switch
Presence of file `KILL_SWITCH` (no extension, in CWD or path from `KILL_SWITCH_FILE` setting) → all incoming alerts return 503. Already-open positions are not touched.

### 9.3 Reconnects
SignalR auto-reconnect with up to 10 attempts at 5s intervals. After exhaustion, log CRITICAL and continue serving REST — do not exit. Health endpoint must report `realtime_connected: bool`.

### 9.4 Token refresh
The `TopstepClient.ensure_token` re-auths whenever cached token age > 23h. The realtime client's `access_token_factory` reads the same cache, so SignalR reconnects use the fresh token automatically.

### 9.5 Performance budget
- Webhook handler total: ≤2.0s end-to-end (TradingView's hard cancel is 3s).
- `place_bracket_market_order` round-trip in production: typically 80–250ms — well within budget.

---

## 10. Test plan (mandatory)

Use `pytest` + `pytest-asyncio` + `respx` (httpx mocking).

### 10.1 Schema tests (`test_schemas.py`)
- Valid payload parses; default `order_type=2` applied.
- Missing `secret` → ValidationError.
- `action="HOLD"` parses (it's a string), but coordinator must reject downstream.

### 10.2 Position sizer (`test_position_sizer.py`)
- ENQ ($5 tick), 40-tick SL, $50K, 0.5% → 1 contract.
- MNQ ($0.50 tick), 40-tick SL, $50K, 0.5% → 12 raw → clamped to `MAX_POSITION_SIZE=1`.
- 0-tick SL → 0 contracts (don't divide by zero).

### 10.3 Risk manager (`test_risk_manager.py`)
- Fresh state → `can_take_trade` returns `(True, "ok")`.
- After `record_trade_closed(-1000.0)` with `DAILY_LOSS_LIMIT=1000` → `(False, "daily_loss_limit_breached")`.
- After 5 `record_trade_opened()` calls with `MAX_TRADES_PER_DAY=5` → 6th `can_take_trade` returns `(False, "max_trades_per_day")`.
- New UTC date → state resets.

### 10.4 Contract resolver (`test_contract_resolver.py`)
Mock client returning two ENQ contracts (`U25` and `Z25` both active, but Z25 has `activeContract=false`). Resolver returns U25.

### 10.5 Topstep client (`test_topstep_client.py`)
Use `respx` to mock `api.topstepx.com`:
- Login returns token. Subsequent call uses `Authorization: Bearer <token>`.
- 401 on any call → triggers re-auth and retry once.
- Two consecutive 401s → raises `AuthFailure`.
- Successful `place_bracket_market_order(side=0, size=1, sl_ticks=40, tp_ticks=80)` produces the request body shown in §3.5 example (verify `type=2`, `side=0`, `size=1`, `stopLossBracket={"ticks":40,"type":4}`, `takeProfitBracket={"ticks":80,"type":1}`).
- Dry-run mode: no HTTP call is made, returns shape-compatible synthetic response.

### 10.6 Coordinator (`test_coordinator.py`)
End-to-end with mocked client and resolver:
- Buy signal → SignalRecord persisted with `status=accepted`, TradeHistory row inserted, CoordinatorResult.accepted=True.
- Duplicate alert_id → CoordinatorResult.accepted=False, reason=duplicate.
- Risk-gated signal → SignalRecord status=rejected with proper reason; no order call.
- Close signal with no open position → calls `close_position` anyway (broker handles); CoordinatorResult.accepted=True, no TradeHistory row.

### 10.7 Webhook (`test_webhook_app.py`)
With FastAPI `TestClient`:
- Valid POST → 200 with CoordinatorResult.
- Bad secret → 401.
- Kill switch present → 503.
- Malformed JSON → 400.

### 10.8 Event handlers (`test_event_handlers.py`)
- `GatewayUserOrder` with status=2 and matching customTag → updates TradeHistory.entry_price and status.
- `GatewayUserPosition` with size=0 → marks corresponding TradeHistory closed.

All tests must pass with `pytest -q` and **complete in under 10 seconds total**.

---

## 11. Acceptance criteria (the build is "done" only when all of these are true)

1. `python -c "import main"` succeeds with no import errors.
2. `pytest -q` passes all tests in §10.
3. With `DRY_RUN=true`, `python main.py` starts, logs "Bridge ready (DRY_RUN=true)", and `GET http://127.0.0.1:8000/health` returns `{ok: true, dry_run: true, ...}` within 5 seconds.
4. The synthetic buy in §8 step 4 produces the exact log line described.
5. `grep -RE "(api\.topstep\.com|X-API-SECRET|orders/bracket|orders/stop-loss)" .` returns **zero matches** outside of `docs/`.
6. `grep -RE "host\s*=\s*[\"']0\.0\.0\.0[\"']" .` returns **zero matches**.
7. The `place_bracket_market_order` request body, when captured via respx mock, matches §3.5 byte-for-byte (modulo float formatting and the `customTag` value).
8. SQLAlchemy column defaults for `status` use `.value` (string), not the enum member.
9. README documents Cloudflare Tunnel setup with `cloudflared tunnel --url http://127.0.0.1:8000`, plus the TradingView alert JSON template from §7.
10. `.env.example` has all variables from `Settings` with `DRY_RUN=true` as the default.
11. No mention of Discord, VPS, or 0.0.0.0 anywhere in code or docs.
12. The agent does not add any feature that is not specified in this blueprint without first asking.

---

## 12. README requirements

The generated `README.md` must include:

1. The compliance warning from §2.1 verbatim, in a callout at the top.
2. Setup steps: clone, venv, `pip install`, copy `.env.example` to `.env`, generate webhook secret with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
3. How to run with `DRY_RUN=true` and verify with curl.
4. Cloudflare Tunnel quickstart (`brew install cloudflared`; `cloudflared tunnel --url http://127.0.0.1:8000`).
5. The TradingView alert template from §7, with explicit instructions: paste into the alert dialog's "Message" field, paste the tunnel URL + `/webhook` into the "Webhook URL" field, set Condition to "Order fills only".
6. Tick-size / tick-value reference table for: ES, NQ, MES, MNQ, MGC, MCL, RTY, CL, GC. Source: each contract's `tickSize` and `tickValue` come from `/api/Contract/available` — but document the common ones for SL/TP planning.
7. Going-live checklist (set `DRY_RUN=false`, confirm one trade with size=1, check broker-side SL/TP brackets are visible in TopstepX UI).
8. Kill switch instructions (`touch KILL_SWITCH`).
9. Troubleshooting: 401 on auth → check username/key; 429 → check for runaway alerts; tunnel URL changed → update TradingView.

---

## 13. References (the agent should re-fetch these if any contract is unclear)

- ProjectX Gateway docs root: https://gateway.docs.projectx.com/docs/intro
- Authenticate: https://gateway.docs.projectx.com/docs/getting-started/authenticate/authenticate-api-key
- Validate: https://gateway.docs.projectx.com/docs/getting-started/validate-session
- Connection URLs: https://gateway.docs.projectx.com/docs/getting-started/connection-urls
- Rate limits: https://gateway.docs.projectx.com/docs/getting-started/rate-limits
- Place order: https://gateway.docs.projectx.com/docs/api-reference/order/order-place
- Modify order: https://gateway.docs.projectx.com/docs/api-reference/order/order-modify
- Cancel order: https://gateway.docs.projectx.com/docs/api-reference/order/order-cancel
- Search open orders: https://gateway.docs.projectx.com/docs/api-reference/order/order-search-open
- Search contracts: https://gateway.docs.projectx.com/docs/api-reference/market-data/search-contracts
- Available contracts: https://gateway.docs.projectx.com/docs/api-reference/market-data/available-contracts
- Search open positions: https://gateway.docs.projectx.com/docs/api-reference/positions/search-open-positions
- Close position: https://gateway.docs.projectx.com/docs/api-reference/positions/close-positions
- Realtime hub: https://gateway.docs.projectx.com/docs/realtime/
- Topstep TOS for API: https://help.topstep.com/en/articles/11187768-topstepx-api-access
- TradingView webhooks: https://www.tradingview.com/support/solutions/43000529348-how-to-configure-webhook-alerts/
- signalrcore Python lib: https://github.com/mandrewcito/signalrcore
- httpx: https://www.python-httpx.org/
- respx (httpx mocking): https://lundberg.github.io/respx/

---

## 14. Open questions the agent should ask before starting (if not answered here)

- Confirm the user's TopstepX combine size ($50K is assumed for default risk parameters).
- Confirm whether v1 should include `engine/trailing_monitor.py` (default: skip).
- Confirm the initial symbol root (default: `ENQ` micro Nasdaq).

If none of these block initial scaffolding, proceed with the documented defaults.

---

**End of blueprint.** When complete, the deliverable is the project tree from §5 plus a passing `pytest -q`. The user will iterate from there.