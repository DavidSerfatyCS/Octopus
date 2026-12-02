# Expected results for samples/ (computed by hand)

Valuation date = latest date in prices.csv = 2026-12-01.

## Request 1 (stocks + crypto only)
- AAPL: 10 x 200.00 = 2,000.00
- BTC: 0.05 x 60,000.00 = 3,000.00
- Total: 5,000.00 -> stocks 40.00%, crypto 60.00%

## Request 2 (add deposits, monthly compound interest)
- Pikadon 1: 10,000 x (1 + 0.04/12)^6 = 10,201.67 (6 full months, 2026-06-01 -> 2026-12-01)
- Total: 15,201.67 -> stocks 13.16%, crypto 19.73%, deposits 67.11%
