import time
import structlog

logger = structlog.get_logger(__name__)


class ContractNotFound(Exception):
    def __init__(self, symbol_root: str):
        self.symbol_root = symbol_root
        super().__init__(f"No active contract found for symbol root: {symbol_root}")


class ContractResolver:
    def __init__(self, client, ttl_seconds: int = 3600) -> None:
        self._client = client
        self._ttl = ttl_seconds
        self._cache: dict[str, tuple[dict, float]] = {}

    async def resolve(self, symbol_root: str) -> dict:
        root_upper = symbol_root.upper()
        now = time.time()

        cached = self._cache.get(root_upper)
        if cached is not None:
            contract, cached_at = cached
            if (now - cached_at) < self._ttl and contract.get("activeContract"):
                return contract

        contracts = await self._client.list_available_contracts()
        segment = f".{root_upper}."
        matches = [
            c for c in contracts
            if c.get("activeContract") and segment in c.get("id", "")
        ]

        if not matches:
            self._cache.pop(root_upper, None)
            raise ContractNotFound(root_upper)

        # Lexicographic sort on contract id — works for chronological ordering
        # when years are 2-digit and within the same decade.
        # Known limitation: breaks at decade boundaries (e.g. 2029 → 2030).
        matches.sort(key=lambda c: c["id"])
        selected = matches[0]

        logger.info(
            "contract_resolved",
            symbol_root=root_upper,
            contract_id=selected["id"],
            name=selected.get("name"),
        )
        self._cache[root_upper] = (selected, now)
        return selected
