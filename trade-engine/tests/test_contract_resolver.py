import pytest
from unittest.mock import AsyncMock

from execution.contract_resolver import ContractResolver, ContractNotFound


@pytest.fixture
def mock_client():
    client = AsyncMock()
    client.list_available_contracts = AsyncMock(return_value=[
        {
            "id": "CON.F.US.ENQ.U25",
            "name": "ENQU5",
            "description": "E-mini Nasdaq Sep 2025",
            "tickSize": 0.25,
            "tickValue": 5.0,
            "activeContract": True,
            "symbolId": "F.US.ENQ",
        },
        {
            "id": "CON.F.US.ENQ.Z25",
            "name": "ENQZ5",
            "description": "E-mini Nasdaq Dec 2025",
            "tickSize": 0.25,
            "tickValue": 5.0,
            "activeContract": False,
            "symbolId": "F.US.ENQ",
        },
    ])
    return client


class TestContractResolver:
    @pytest.mark.asyncio
    async def test_resolves_active_contract(self, mock_client):
        resolver = ContractResolver(mock_client, ttl_seconds=3600)
        result = await resolver.resolve("ENQ")
        assert result["id"] == "CON.F.US.ENQ.U25"
        assert result["activeContract"] is True

    @pytest.mark.asyncio
    async def test_cache_hit_second_call(self, mock_client):
        resolver = ContractResolver(mock_client, ttl_seconds=3600)
        await resolver.resolve("ENQ")
        await resolver.resolve("ENQ")
        # Client should only be called once due to caching
        assert mock_client.list_available_contracts.call_count == 1

    @pytest.mark.asyncio
    async def test_no_matching_contract_raises(self):
        client = AsyncMock()
        client.list_available_contracts = AsyncMock(return_value=[
            {
                "id": "CON.F.US.MES.H26",
                "name": "MESH6",
                "description": "Micro E-mini S&P March 2026",
                "tickSize": 0.25,
                "tickValue": 1.25,
                "activeContract": True,
                "symbolId": "F.US.MES",
            },
        ])
        resolver = ContractResolver(client, ttl_seconds=3600)
        with pytest.raises(ContractNotFound):
            await resolver.resolve("ENQ")
