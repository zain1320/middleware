import math


class PositionSizer:
    def __init__(self, *, starting_balance: float, risk_pct: float, max_size: int) -> None:
        self._starting_balance = starting_balance
        self._risk_pct = risk_pct
        self._max_size = max_size

    def size(self, *, sl_ticks: int, tick_value: float) -> int:
        if sl_ticks <= 0 or tick_value <= 0:
            return 0
        risk_dollars = self._starting_balance * self._risk_pct / 100.0
        per_contract_risk = sl_ticks * tick_value
        if per_contract_risk == 0:
            return 0
        raw = math.floor(risk_dollars / per_contract_risk)
        if raw < 1:
            return 0
        return max(1, min(raw, self._max_size))
