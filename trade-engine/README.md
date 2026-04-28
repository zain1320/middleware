# TopstepX Trade Engine

> **COMPLIANCE WARNING**
>
> "All trading activity must originate from your personal device. The use of VPS, VPNs, or remote servers is strictly prohibited by Topstep's Terms of Use. Running automation on a VPS or similar service can result in account suspension or removal from the program. Orders made using third-party or custom-built API tools are not eligible for review, adjustment, or reversal by Topstep."
>
> Source: https://help.topstep.com/en/articles/11187768-topstepx-api-access

A locally-hosted Python middleware that receives TradingView webhook alerts and places atomic bracket orders (entry + stop-loss + take-profit) on your TopstepX practice/combine account via the ProjectX Gateway API.

## Features

- Webhook ingestion from TradingView with secret validation
- Atomic bracket orders (entry + SL + TP in a single API call)
- Real-time fill tracking via ProjectX SignalR User Hub
- Prop-firm risk controls (max trades/day, daily loss limit, max drawdown)
- Kill switch (create a file to halt all trading)
- Dry-run mode for safe testing
- Structured JSON logging

## Setup

### 1. Clone and create virtual environment

```bash
cd trade-engine
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -e ".[dev]"
```

### 3. Configure environment

```bash
cp .env.example .env
```

Edit `.env` with your credentials:

- `PROJECTX_USERNAME`: Your TopstepX email
- `PROJECTX_API_KEY`: Your API key from TopstepX dashboard
- `WEBHOOK_SECRET`: Generate with:
  ```bash
  python -c "import secrets; print(secrets.token_urlsafe(32))"
  ```

### 4. Run in dry-run mode (recommended first)

```bash
python main.py
```

With `DRY_RUN=true` (the default), no real orders are placed. Verify with:

```bash
curl http://127.0.0.1:8000/health
```

Expected response:

```json
{"ok": true, "dry_run": true, "kill_switch_active": false, "account_id": 99999, ...}
```

### 5. Test with a synthetic alert

```bash
curl -X POST http://127.0.0.1:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"secret":"YOUR_WEBHOOK_SECRET","action":"buy","symbol":"ENQ","size":1,"sl_ticks":40,"tp_ticks":80}'
```

## Cloudflare Tunnel

TradingView requires a public HTTPS URL for webhooks. Use Cloudflare Tunnel to expose your local engine:

### Install cloudflared

```bash
# macOS
brew install cloudflared

# Windows (winget)
winget install --id Cloudflare.cloudflared

# Or download from https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
```

### Start the tunnel

```bash
cloudflared tunnel --url http://127.0.0.1:8000
```

This prints a public URL like `https://abc123.trycloudflare.com`. Use this in TradingView:

**Webhook URL:** `https://abc123.trycloudflare.com/webhook`

## TradingView Alert Setup

In your TradingView alert dialog:

1. Enable the **Webhook URL** checkbox
2. Paste: `https://YOUR-TUNNEL-URL/webhook`
3. Set **Condition** to "Order fills only"
4. In the **Message** field, paste:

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

See [docs/tradingview-alert-setup.md](docs/tradingview-alert-setup.md) for full field reference.

## Tick Size / Tick Value Reference

Common futures contracts for SL/TP planning:

| Symbol | Name            | Tick Size | Tick Value | 40-tick SL |
|--------|-----------------|-----------|------------|------------|
| ES     | E-mini S&P 500  | 0.25      | $12.50     | $500       |
| NQ     | E-mini Nasdaq   | 0.25      | $5.00      | $200       |
| MES    | Micro S&P 500   | 0.25      | $1.25      | $50        |
| MNQ    | Micro Nasdaq    | 0.25      | $0.50      | $20        |
| MGC    | Micro Gold      | 0.10      | $1.00      | $40        |
| MCL    | Micro Crude Oil | 0.01      | $1.00      | $40        |
| RTY    | E-mini Russell  | 0.10      | $5.00      | $200       |
| CL     | Crude Oil       | 0.01      | $10.00     | $400       |
| GC     | Gold            | 0.10      | $10.00     | $400       |

Values sourced from `/api/Contract/available`. Verify against your account.

## Going Live Checklist

1. Set `DRY_RUN=false` in `.env`
2. Restart the engine: `python main.py`
3. Send a test alert with `size=1` to confirm a real order is placed
4. Check the TopstepX UI to verify SL/TP brackets are visible
5. Monitor `bridge.log` for any errors
6. Keep the engine running on your personal machine only

## Kill Switch

To immediately halt all incoming alerts:

```bash
# Activate
touch KILL_SWITCH      # macOS / Linux
type nul > KILL_SWITCH # Windows

# Deactivate
rm KILL_SWITCH          # macOS / Linux
del KILL_SWITCH         # Windows
```

While active, all webhook requests return HTTP 503. Already-open positions are not touched.

## Running Tests

```bash
pytest -q
```

All tests run with `DRY_RUN=true` and never contact the live API.

## Troubleshooting

| Problem | Solution |
|---------|----------|
| 401 on authentication | Verify `PROJECTX_USERNAME` and `PROJECTX_API_KEY` in `.env` |
| 429 rate limit errors | Check for runaway alerts in TradingView; reduce alert frequency |
| Tunnel URL changed | Update the webhook URL in TradingView alert settings |
| Kill switch stuck | Delete the `KILL_SWITCH` file from the project directory |
| SignalR disconnects | Check internet connection; the engine auto-reconnects up to 10 times |
| No fills recorded | Verify account has `canTrade=true`; check if market is open |

## Architecture

```
TradingView Alert → Cloudflare Tunnel → 127.0.0.1:8000 (FastAPI)
    → Webhook validation → Risk checks → Contract resolution
    → POST /api/Order/place (with brackets) → api.topstepx.com
    ← SignalR User Hub (fills, positions, trades) ← rtc.topstepx.com
```

## License

Private use only. Not for redistribution.
