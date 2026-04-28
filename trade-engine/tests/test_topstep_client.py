import pytest
import respx
import httpx

from execution.topstep_client import TopstepClient, AuthFailure


BASE_URL = "https://api.topstepx.com"


@pytest.fixture
def live_client():
    return TopstepClient(
        username="test@test.com",
        api_key="test-key",
        base_url=BASE_URL,
        dry_run=False,
    )


@pytest.fixture
def dry_client():
    return TopstepClient(
        username="test@test.com",
        api_key="test-key",
        base_url=BASE_URL,
        dry_run=True,
    )


class TestTopstepClientAuth:
    @respx.mock
    @pytest.mark.asyncio
    async def test_login_returns_token_and_uses_bearer(self, live_client):
        respx.post(f"{BASE_URL}/api/Auth/loginKey").mock(
            return_value=httpx.Response(200, json={
                "success": True,
                "errorCode": 0,
                "errorMessage": None,
                "token": "test-jwt-token-123",
            })
        )
        respx.post(f"{BASE_URL}/api/Account/search").mock(
            return_value=httpx.Response(200, json={
                "success": True,
                "errorCode": 0,
                "errorMessage": None,
                "accounts": [{"id": 1, "name": "Test", "canTrade": True}],
            })
        )

        token = await live_client.authenticate()
        assert token == "test-jwt-token-123"

        accounts = await live_client.search_accounts()
        req = respx.calls[-1].request
        assert req.headers["Authorization"] == "Bearer test-jwt-token-123"

    @respx.mock
    @pytest.mark.asyncio
    async def test_401_triggers_reauth_and_retry(self, live_client):
        # First login succeeds
        respx.post(f"{BASE_URL}/api/Auth/loginKey").mock(
            return_value=httpx.Response(200, json={
                "success": True,
                "errorCode": 0,
                "errorMessage": None,
                "token": "fresh-token",
            })
        )
        await live_client.authenticate()

        # First account search returns 401, then re-auth succeeds, then retry succeeds
        search_route = respx.post(f"{BASE_URL}/api/Account/search")
        search_route.side_effect = [
            httpx.Response(401),
            httpx.Response(200, json={
                "success": True,
                "errorCode": 0,
                "errorMessage": None,
                "accounts": [{"id": 1, "name": "Test", "canTrade": True}],
            }),
        ]

        result = await live_client.search_accounts()
        assert result == [{"id": 1, "name": "Test", "canTrade": True}]

    @respx.mock
    @pytest.mark.asyncio
    async def test_two_consecutive_401s_raises_auth_failure(self, live_client):
        respx.post(f"{BASE_URL}/api/Auth/loginKey").mock(
            return_value=httpx.Response(200, json={
                "success": True,
                "errorCode": 0,
                "errorMessage": None,
                "token": "a-token",
            })
        )
        await live_client.authenticate()

        respx.post(f"{BASE_URL}/api/Account/search").mock(
            return_value=httpx.Response(401)
        )

        with pytest.raises(AuthFailure):
            await live_client.search_accounts()


class TestTopstepClientOrderPlacement:
    @respx.mock
    @pytest.mark.asyncio
    async def test_place_bracket_market_order_body(self, live_client):
        respx.post(f"{BASE_URL}/api/Auth/loginKey").mock(
            return_value=httpx.Response(200, json={
                "success": True,
                "errorCode": 0,
                "errorMessage": None,
                "token": "jwt-token",
            })
        )
        await live_client.authenticate()

        order_route = respx.post(f"{BASE_URL}/api/Order/place").mock(
            return_value=httpx.Response(200, json={
                "success": True,
                "errorCode": 0,
                "errorMessage": None,
                "orderId": 99999,
            })
        )

        await live_client.place_bracket_market_order(
            account_id=123,
            contract_id="CON.F.US.ENQ.H26",
            side=0,
            size=1,
            sl_ticks=40,
            tp_ticks=80,
        )

        request = order_route.calls[0].request
        import json
        body = json.loads(request.content)

        assert body["type"] == 2
        assert body["side"] == 0
        assert body["size"] == 1
        assert body["accountId"] == 123
        assert body["contractId"] == "CON.F.US.ENQ.H26"
        assert body["stopLossBracket"] == {"ticks": 40, "type": 4}
        assert body["takeProfitBracket"] == {"ticks": 80, "type": 1}


class TestTopstepClientDryRun:
    @pytest.mark.asyncio
    async def test_dry_run_no_http_call(self, dry_client):
        with respx.mock:
            result = await dry_client.place_bracket_market_order(
                account_id=123,
                contract_id="CON.F.US.ENQ.H26",
                side=0,
                size=1,
                sl_ticks=40,
                tp_ticks=80,
            )
            assert "orderId" in result
            assert result["success"] is True
            assert len(respx.calls) == 0
