import pytest
from risk.position_sizer import PositionSizer


class TestPositionSizer:
    def test_enq_40tick_sl_50k_balance(self):
        sizer = PositionSizer(starting_balance=50000, risk_pct=0.5, max_size=1)
        result = sizer.size(sl_ticks=40, tick_value=5.0)
        # risk_dollars = 50000 * 0.5 / 100 = 250
        # per_contract_risk = 40 * 5 = 200
        # raw = floor(250 / 200) = floor(1.25) = 1
        # min(1, max_size=1) = 1
        assert result == 1

    def test_mnq_40tick_sl_50k_clamped_to_max_size(self):
        sizer = PositionSizer(starting_balance=50000, risk_pct=0.5, max_size=1)
        result = sizer.size(sl_ticks=40, tick_value=0.50)
        # risk_dollars = 250
        # per_contract_risk = 40 * 0.50 = 20
        # raw = floor(250 / 20) = floor(12.5) = 12
        # min(12, max_size=1) = 1
        assert result == 1

    def test_zero_tick_sl_returns_zero(self):
        sizer = PositionSizer(starting_balance=50000, risk_pct=0.5, max_size=1)
        result = sizer.size(sl_ticks=0, tick_value=5.0)
        assert result == 0

    def test_large_max_size_mnq(self):
        sizer = PositionSizer(starting_balance=50000, risk_pct=0.5, max_size=20)
        result = sizer.size(sl_ticks=40, tick_value=0.50)
        # risk_dollars = 250
        # per_contract_risk = 20
        # raw = floor(12.5) = 12
        # min(12, 20) = 12
        assert result == 12
