import os
import json
import tempfile
import pytest
from unittest.mock import AsyncMock, MagicMock
from fastapi.testclient import TestClient

from core.schemas import CoordinatorResult
from core.config import Settings
from ingestion.webhook_app import create_app


@pytest.fixture
def mock_coordinator():
    coord = AsyncMock()
    coord.process_signal = AsyncMock(return_value=CoordinatorResult(
        accepted=True,
        reason="ok",
        signal_id=1,
        trade_id=1,
        broker_order_id=12345,
        quantity=1,
    ))
    return coord


@pytest.fixture
def app_client(mock_coordinator, settings):
    app = create_app(mock_coordinator, settings, account_id=99999)
    return TestClient(app)


class TestWebhookValid:
    def test_valid_post_returns_200(self, app_client, settings):
        payload = {
            "secret": settings.WEBHOOK_SECRET.get_secret_value(),
            "action": "buy",
            "symbol": "ENQ",
            "size": 1,
            "sl_ticks": 40,
            "tp_ticks": 80,
        }
        response = app_client.post("/webhook", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["accepted"] is True
        assert data["reason"] == "ok"


class TestWebhookBadSecret:
    def test_bad_secret_returns_401(self, app_client):
        payload = {
            "secret": "wrong-secret",
            "action": "buy",
        }
        response = app_client.post("/webhook", json=payload)
        assert response.status_code == 401


class TestWebhookKillSwitch:
    def test_kill_switch_returns_503(self, mock_coordinator, settings):
        with tempfile.NamedTemporaryFile(delete=False, suffix="_KILL_SWITCH") as f:
            kill_file = f.name

        try:
            settings.KILL_SWITCH_FILE = kill_file
            app = create_app(mock_coordinator, settings, account_id=99999)
            client = TestClient(app)

            payload = {
                "secret": settings.WEBHOOK_SECRET.get_secret_value(),
                "action": "buy",
            }
            response = client.post("/webhook", json=payload)
            assert response.status_code == 503
            data = response.json()
            assert data["accepted"] is False
            assert "kill_switch" in data["reason"]
        finally:
            os.unlink(kill_file)


class TestWebhookMalformed:
    def test_malformed_json_returns_400(self, app_client):
        response = app_client.post(
            "/webhook",
            content=b"not valid json {{{",
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code in (400, 422)
