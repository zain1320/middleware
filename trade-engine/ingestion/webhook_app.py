import os
import time
import secrets
import json

import structlog
from fastapi import FastAPI, Request, Response

from execution.topstep_client import ProjectXError
from core.schemas import TradingViewWebhookPayload, NormalizedSignal, CoordinatorResult

logger = structlog.get_logger(__name__)


def create_app(coordinator, settings, account_id: int) -> FastAPI:
    app = FastAPI(title="TopstepX Trade Engine", docs_url=None, redoc_url=None)

    _state = {"last_signal_at": None}

    @app.get("/health")
    async def health():
        realtime_connected = getattr(app.state, "realtime_connected", None)
        return {
            "ok": True,
            "dry_run": settings.DRY_RUN,
            "kill_switch_active": os.path.exists(settings.KILL_SWITCH_FILE),
            "last_signal_at": _state["last_signal_at"],
            "account_id": account_id,
            "realtime_connected": realtime_connected,
        }

    @app.post("/webhook")
    async def webhook(request: Request):

        try:
            raw_body = await request.body()
            body = json.loads(raw_body)
        except (json.JSONDecodeError, Exception):
            return Response(
                content=json.dumps({"accepted": False, "reason": "invalid_json"}),
                status_code=400,
                media_type="application/json",
            )

        try:
            payload = TradingViewWebhookPayload(**body)
        except Exception:
            return Response(
                content=json.dumps({"accepted": False, "reason": "schema_validation_error"}),
                status_code=400,
                media_type="application/json",
            )

        expected = settings.WEBHOOK_SECRET.get_secret_value()
        if not secrets.compare_digest(payload.secret, expected):
            logger.warning("webhook_auth_failed")
            return Response(
                content=json.dumps({"accepted": False, "reason": "unauthorized"}),
                status_code=401,
                media_type="application/json",
            )

        if os.path.exists(settings.KILL_SWITCH_FILE):
            logger.warning("kill_switch_active")
            return Response(
                content=json.dumps({"accepted": False, "reason": "kill_switch_active"}),
                status_code=503,
                media_type="application/json",
            )

        action = payload.action.lower()
        if action in ("close", "flat", "exit"):
            direction = "close"
        elif action in ("buy", "sell"):
            direction = action
        else:
            return Response(
                content=json.dumps({"accepted": False, "reason": f"unknown_action: {action}"}),
                status_code=400,
                media_type="application/json",
            )

        alert_id = payload.id if payload.id else f"{action}-{int(time.time() * 1000)}"

        signal = NormalizedSignal(
            alert_id=alert_id,
            direction=direction,
            symbol_root=payload.symbol or settings.DEFAULT_SYMBOL_ROOT,
            size=payload.size or settings.MAX_POSITION_SIZE,
            sl_ticks=payload.sl_ticks,
            tp_ticks=payload.tp_ticks,
            order_type=payload.order_type or 2,
            limit_price=payload.limit_price,
            stop_price=payload.stop_price,
            reverse=payload.reverse,
            raw=body,
        )

        _state["last_signal_at"] = signal.received_at.isoformat()

        logger.info(
            "webhook_received",
            alert_id=signal.alert_id,
            direction=signal.direction,
            symbol_root=signal.symbol_root,
        )

        try:
            result = await coordinator.process_signal(signal)
            return Response(
                content=result.model_dump_json(),
                status_code=200,
                media_type="application/json",
            )
        except ProjectXError as e:
            logger.error("projectx_error_on_signal", error=str(e), code=e.code)
            return Response(
                content=json.dumps({"accepted": False, "reason": f"broker_error: {e.message}"}),
                status_code=200,
                media_type="application/json",
            )
        except Exception as e:
            logger.exception("unexpected_error_on_signal")
            return Response(
                content=json.dumps({"accepted": False, "reason": "internal_error"}),
                status_code=500,
                media_type="application/json",
            )

    return app
