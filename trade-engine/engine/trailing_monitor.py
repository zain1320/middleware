# Trailing stop monitor — v2 feature, not implemented in v1.
# See blueprint §6.12 for specification.
#
# When implemented, this module will:
# - Subscribe to Market Hub GatewayQuote for active position contracts
# - Maintain per-trade state machine: INITIAL → BE → TRAIL_0_5R → TRAIL_1R → CLOSE_AT_2R
# - Modify child stop orders at each transition
# - Close position at +2R
