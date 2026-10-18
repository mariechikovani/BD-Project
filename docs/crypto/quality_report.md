# Crypto data quality report

Generated 2026-10-18 15:05 UTC by `src/create_crypto_targets.py`.

## Source limitation

Prices are Binance spot **BTCUSDT / ETHUSDT**, quoted in **USDT (Tether), not USD**, from a single exchange.
They are not a cross-exchange USD reference rate and must not be relabelled USD or mixed with another provider's prices.

## Row counts

| Dataset | Asset | Rows | Expected | First | Last |
|---|---|---|---|---|---|
| Clean candles | BTC | 1188 | 1188 | 2022-11-01 | 2026-01-31 |
| Clean candles | ETH | 1188 | 1188 | 2022-11-01 | 2026-01-31 |
| Target rows | BTC | 1096 | 1096 | 2023-01-01 | 2025-12-31 |
| Target rows | ETH | 1096 | 1096 | 2023-01-01 | 2025-12-31 |

## Automated checks — 37/37 passed

| Check | Result | Detail |
|---|---|---|
| Exactly two assets in clean candles | PASS | found ['BTC', 'ETH'] |
| Asset/symbol pairing is BTC-BTCUSDT and ETH-ETHUSDT | PASS |  |
| quote_currency is USDT everywhere | PASS |  |
| Unique (asset, candle_open_utc) | PASS |  |
| BTC: candles sorted by date | PASS |  |
| BTC: complete daily coverage 2022-11-01..2026-01-31 | PASS | 0 missing |
| BTC: 1188 candles | PASS | found 1188 |
| ETH: candles sorted by date | PASS |  |
| ETH: complete daily coverage 2022-11-01..2026-01-31 | PASS | 0 missing |
| ETH: 1188 candles | PASS | found 1188 |
| candle_open_utc at exactly 00:00 UTC | PASS |  |
| period_end_utc = candle_open_utc + 1 day | PASS |  |
| source close time is within the final second before period_end_utc (ms and µs eras) | PASS | gap range 0 days 00:00:00.000001 .. 0 days 00:00:00.001000 |
| All prices positive | PASS |  |
| Volumes and trade counts non-negative | PASS |  |
| low <= open <= high | PASS |  |
| low <= close <= high | PASS |  |
| Exactly two assets in targets | PASS |  |
| Unique (asset, prediction_time_utc) | PASS |  |
| BTC: 1096 target rows | PASS | found 1096 |
| ETH: 1096 target rows | PASS | found 1096 |
| Prediction times only 2023-01-01..2025-12-31 (no 2026 rows) | PASS |  |
| Prediction times at 00:00 UTC | PASS |  |
| target_end_1d_utc is exactly 1 calendar day(s) after prediction | PASS |  |
| target_end_1d_utc never precedes prediction | PASS |  |
| target_end_7d_utc is exactly 7 calendar day(s) after prediction | PASS |  |
| target_end_7d_utc never precedes prediction | PASS |  |
| target_end_30d_utc is exactly 30 calendar day(s) after prediction | PASS |  |
| target_end_30d_utc never precedes prediction | PASS |  |
| reference_price matches own-asset close of preceding candle | PASS |  |
| future_price_1d matches own-asset close (no cross-asset prices) | PASS |  |
| target_1d = future/reference - 1 (decimal, not %) | PASS |  |
| future_price_7d matches own-asset close (no cross-asset prices) | PASS |  |
| target_7d = future/reference - 1 (decimal, not %) | PASS |  |
| future_price_30d matches own-asset close (no cross-asset prices) | PASS |  |
| target_30d = future/reference - 1 (decimal, not %) | PASS |  |
| ETH reference prices are not BTC prices | PASS | 0.00% overlap |

## Missing targets

None. Every target for every asset and date was computed.

## Automatically checked target examples

Each endpoint candle is the candle that *ends* at prediction + h days, so it opens at prediction + h − 1 days.

**BTC, prediction at 2023-01-10 00:00 UTC** — reference = close of 2023-01-09 candle = 17178.26

| Horizon | Endpoint candle | Endpoint close | Calculation | Stored target | Match |
|---|---|---|---|---|---|
| 1d | 2023-01-10 | 17440.66 | 17440.66 / 17178.26 − 1 = 0.015275 | 0.015275 | ✅ |
| 7d | 2023-01-16 | 21185.65 | 21185.65 / 17178.26 − 1 = 0.233283 | 0.233283 | ✅ |
| 30d | 2023-02-08 | 22963.0 | 22963.0 / 17178.26 − 1 = 0.336748 | 0.336748 | ✅ |

**BTC, prediction at 2024-01-01 00:00 UTC** — reference = close of 2023-12-31 candle = 42283.58

| Horizon | Endpoint candle | Endpoint close | Calculation | Stored target | Match |
|---|---|---|---|---|---|
| 1d | 2024-01-01 | 44179.55 | 44179.55 / 42283.58 − 1 = 0.044839 | 0.044839 | ✅ |
| 7d | 2024-01-07 | 43929.02 | 43929.02 / 42283.58 − 1 = 0.038914 | 0.038914 | ✅ |
| 30d | 2024-01-30 | 42941.1 | 42941.1 / 42283.58 − 1 = 0.015550 | 0.015550 | ✅ |

**BTC, prediction at 2025-12-28 00:00 UTC** — reference = close of 2025-12-27 candle = 87877.01

| Horizon | Endpoint candle | Endpoint close | Calculation | Stored target | Match |
|---|---|---|---|---|---|
| 1d | 2025-12-28 | 87952.71 | 87952.71 / 87877.01 − 1 = 0.000861 | 0.000861 | ✅ |
| 7d | 2026-01-03 | 90628.01 | 90628.01 / 87877.01 − 1 = 0.031305 | 0.031305 | ✅ |
| 30d | 2026-01-26 | 88347.08 | 88347.08 / 87877.01 − 1 = 0.005349 | 0.005349 | ✅ |

**ETH, prediction at 2023-01-10 00:00 UTC** — reference = close of 2023-01-09 candle = 1320.39

| Horizon | Endpoint candle | Endpoint close | Calculation | Stored target | Match |
|---|---|---|---|---|---|
| 1d | 2023-01-10 | 1335.62 | 1335.62 / 1320.39 − 1 = 0.011534 | 0.011534 | ✅ |
| 7d | 2023-01-16 | 1576.94 | 1576.94 / 1320.39 − 1 = 0.194299 | 0.194299 | ✅ |
| 30d | 2023-02-08 | 1650.43 | 1650.43 / 1320.39 − 1 = 0.249956 | 0.249956 | ✅ |

**ETH, prediction at 2024-01-01 00:00 UTC** — reference = close of 2023-12-31 candle = 2281.87

| Horizon | Endpoint candle | Endpoint close | Calculation | Stored target | Match |
|---|---|---|---|---|---|
| 1d | 2024-01-01 | 2352.04 | 2352.04 / 2281.87 − 1 = 0.030751 | 0.030751 | ✅ |
| 7d | 2024-01-07 | 2221.42 | 2221.42 / 2281.87 − 1 = -0.026491 | -0.026491 | ✅ |
| 30d | 2024-01-30 | 2343.01 | 2343.01 / 2281.87 − 1 = 0.026794 | 0.026794 | ✅ |

**ETH, prediction at 2025-12-28 00:00 UTC** — reference = close of 2025-12-27 candle = 2949.05

| Horizon | Endpoint candle | Endpoint close | Calculation | Stored target | Match |
|---|---|---|---|---|---|
| 1d | 2025-12-28 | 2950.91 | 2950.91 / 2949.05 − 1 = 0.000631 | 0.000631 | ✅ |
| 7d | 2026-01-03 | 3127.11 | 3127.11 / 2949.05 − 1 = 0.060379 | 0.060379 | ✅ |
| 30d | 2026-01-26 | 2930.35 | 2930.35 / 2949.05 − 1 = -0.006341 | -0.006341 | ✅ |

## Reminders for users of this data

- `future_price_*` and `target_*` are outcomes. Never use them as model inputs.
- At boundary t, only candles with `period_end_utc <= t` are known. Today's high, low, volume are not.
- 2025 is the held-out final test year. These checks are structural only; do not use 2025 returns to choose models, features or horizons.
