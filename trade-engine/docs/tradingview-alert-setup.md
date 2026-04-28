# TradingView Alert Setup

## Prerequisites

- TradingView **Pro** plan or higher (required for webhooks)
- Two-factor authentication (2FA) enabled on your TradingView account
- A running instance of the Trade Engine with a Cloudflare Tunnel URL

## Alert JSON Template

Paste the following into the **Message** field of your TradingView alert dialog:

```json
{
  "secret": "PASTE_YOUR_WEBHOOK_SECRET_HERE",
  "id": "{{strategy.order.id}}-{{time}}",
  "action": "{{strategy.order.action}}",
  "symbol": "ENQ",
  "size": 1,
  "sl_ticks": 40,
  "tp_ticks": 80
}
```

### Field Reference

| Field       | Required | Description |
|-------------|----------|-------------|
| `secret`    | Yes      | Must match `WEBHOOK_SECRET` in your `.env` file |
| `id`        | No       | Idempotency key. Use `{{strategy.order.id}}-{{time}}` to auto-generate unique IDs |
| `action`    | Yes      | `"buy"`, `"sell"`, `"close"`, `"flat"`, or `"exit"`. Use `{{strategy.order.action}}` for auto-fill |
| `symbol`    | No       | Symbol root: `"ENQ"`, `"MNQ"`, `"MES"`, `"MGC"`, etc. Defaults to `DEFAULT_SYMBOL_ROOT` |
| `size`      | No       | Number of contracts. Clamped to `MAX_POSITION_SIZE` |
| `sl_ticks`  | No       | Stop-loss in ticks from entry. Defaults to `DEFAULT_SL_TICKS` |
| `tp_ticks`  | No       | Take-profit in ticks from entry. Defaults to `DEFAULT_TP_TICKS` |
| `order_type`| No       | 1=Limit, 2=Market (default), 4=Stop |
| `limit_price`| No     | Required if `order_type` is 1 (Limit) |
| `stop_price`| No      | Required if `order_type` is 4 (Stop) |
| `reverse`   | No      | `true` to flatten opposite positions before entering |

## Webhook URL Setup

1. In TradingView, go to your alert settings
2. Enable the **Webhook URL** checkbox
3. Paste your Cloudflare Tunnel URL followed by `/webhook`:
   ```
   https://your-tunnel-id.trycloudflare.com/webhook
   ```
4. Set **Condition** to "Order fills only" (for strategy alerts)

## TradingView Placeholder Variables

These placeholders are replaced by TradingView at alert fire time:

- `{{strategy.order.action}}` → `"buy"` or `"sell"`
- `{{strategy.order.id}}` → unique order identifier
- `{{time}}` → alert timestamp
- `{{strategy.order.price}}` → order fill price
- `{{strategy.position_size}}` → current position size

## Important Notes

- TradingView webhooks have a **3-second timeout**. The engine is designed to respond well within this limit.
- TradingView sends webhooks from these IP addresses: `52.89.214.238`, `34.212.75.30`, `54.218.53.128`, `52.32.178.7`
- Only ports 80 and 443 are accepted in webhook URLs (Cloudflare Tunnel handles this)
- IPv6 is not supported by TradingView webhooks
