# Crypto outcomes: BTC and ETH daily candles and forward-return targets

This folder documents the cryptocurrency part of the project: Bitcoin and Ethereum daily prices and the three target columns (`target_1d`, `target_7d`, `target_30d`) that the team combines with equity and news-sentiment features.

## Reproduce everything

Requirements: Python 3.10+ and `pandas` (everything else is the standard library).

```bash
pip install pandas                       # skip if the project environment already has it
python src/collect_crypto_data.py        # 1. download + verify 78 ZIPs  -> data/raw/crypto/
python src/clean_crypto_data.py          # 2. parse + clean               -> crypto_daily_clean.csv
python src/create_crypto_targets.py      # 3. targets + checks + report    -> crypto_targets.csv, quality_report.md
python src/create_crypto_period_targets.py  # 4. weekly and bi-weekly        -> crypto_weekly_targets.csv, crypto_biweekly_targets.csv
```

Run from the repository root. Each script exits with a non-zero code and a clear message if anything is wrong, so do not continue to the next step after a failure.

| Step | Output |
|---|---|
| Collect | `data/raw/crypto/{BTCUSDT,ETHUSDT}/*.zip` (+ `.CHECKSUM`), `data/raw/crypto/collection_log.csv` |
| Clean | `data/processed/crypto/crypto_daily_clean.csv` |
| Targets | `data/processed/crypto/crypto_targets.csv`, `docs/crypto/quality_report.md` |
| Weekly / bi-weekly | `data/processed/crypto/crypto_weekly_targets.csv`, `data/processed/crypto/crypto_biweekly_targets.csv` |

Weekly boundaries are every Monday 00:00 UTC from 2023-01-09, bi-weekly every second Monday from 2023-01-16. Each row has the return over the past period (input) and over the next period (`target`, an outcome). `period` is `crosses_into_2025` when the target ends in 2025, so those rows are left out of both development and holdout.

The ZIP archives are **not committed** (see `.gitignore`); rerun step 1 to recreate them. The collection log records the exact URL, retrieval time and checksum result for every file.

## Source

| Setting | Value |
|---|---|
| Provider | Binance public historical data, `https://data.binance.vision` ([docs](https://github.com/binance/binance-public-data)) |
| Archive pattern | `https://data.binance.vision/data/spot/monthly/klines/{SYMBOL}/1d/{SYMBOL}-1d-{YYYY-MM}.zip` |
| Pairs | BTCUSDT, ETHUSDT (spot) |
| Interval | 1d |
| Raw period | 2022-11-01 to 2026-01-31 (39 months × 2 pairs = 78 files) |
| Study period | Prediction dates 2023-01-01 to 2025-12-31 |

**Limitation:** prices are in **USDT, not USD**, and come from **one exchange**. USDT usually trades very close to $1 but is not identical to it, and Binance prices can differ slightly from other venues. Do not relabel these as USD or mix them with another provider's prices.

Why download outside the study period: Nov–Dec 2022 gives earlier history for rolling features; Jan 2026 gives the future prices needed for late-2025 targets (the 30-day target for 2025-12-31 ends on 2026-01-30). No prediction rows are created outside 2023–2025.

## Timestamp rules

- Everything is UTC. Processed timestamps are written as ISO 8601 with a `Z` suffix.
- Binance spot files use **milliseconds** since epoch before January 2025 and **microseconds** from January 2025 onward. The cleaner converts each value according to its magnitude (≥ 10¹⁴ ⇒ microseconds), so both eras parse correctly. The `source_close_time_utc` check confirms it: the close time must fall in the last second before `period_end_utc` (…59.999 in the ms era, …59.999999 in the µs era).
- Some archives include a header row; the cleaner detects it so the first candle is never dropped.
- A daily candle opening at `2023-01-01T00:00Z` covers all of 1 January. Its high, low, close and volume are **only known at `period_end_utc` = `2023-01-02T00:00Z`**.

### What is known at a prediction boundary

At boundary t (00:00 UTC), you may use any candle with `period_end_utc <= t`. That includes yesterday's close, high and volume. Today's candle has not started trading yet, so none of its values are known.

## Target formulas

For each asset separately and each prediction boundary t:

```
P(t)           = close of the candle whose period_end_utc == t   (the candle that opened at t − 1 day)
target_h(t)    = P(t + h days) / P(t) − 1,     h ∈ {1, 7, 30}
```

Targets are decimals: 0.05 means +5%.

Worked example, prediction at **2023-01-10 00:00 UTC**:

| Item | Candle used |
|---|---|
| Reference price P(t) | close of the 2023-01-09 candle |
| 1-day endpoint | close of the 2023-01-10 candle (ends 2023-01-11) |
| 7-day endpoint | close of the 2023-01-16 candle (ends 2023-01-17) |
| 30-day endpoint | close of the 2023-02-08 candle (ends 2023-02-09) |

If P(t) = 20,000 and the 7-day endpoint = 21,000, then `target_7d = 21000 / 20000 − 1 = 0.05`.

Prices are matched by **exact timestamp within each asset**, not by shifting rows. A missing day therefore produces a blank target instead of a silently wrong one. Missing targets and their reasons are listed in `quality_report.md`.

The reference price is a boundary-price convention for analysis. It is not a claim that a trade could have executed at exactly that price.

## Rules for using these files

- `future_price_*` and `target_*` are **outcomes**. Never use them as model inputs.
- **2025 is the held-out test year.** Do not use 2025 returns to choose models, features or the best horizon.
- Missing candles are never filled, forward-filled or zeroed. Large price moves are never removed. Crypto trades every day, so a missing weekend is a data problem, not a market closure.
- `volume_base` is in BTC or ETH; `volume_quote` is in USDT. Don't mix them up.

## Checks

`create_crypto_targets.py` runs all of these and fails if any one does not pass. The latest results are in `quality_report.md`.

- Exactly two assets with the correct symbols; quote currency USDT.
- Unique `(asset, candle_open_utc)` and `(asset, prediction_time_utc)`.
- Dates sorted; complete daily coverage (1,188 candles and 1,096 target rows per asset).
- Timestamps at 00:00 UTC; `period_end_utc` = open + 1 day; source close time just before the boundary.
- Positive prices; non-negative volumes and trade counts; `low ≤ open ≤ high`, `low ≤ close ≤ high`.
- Target endpoints exactly 1, 7 and 30 days after prediction time, never before it.
- Every reference and future price independently re-looked-up from the same asset's candles (no BTC row uses an ETH price), and every target recomputed.
- No prediction rows outside 2023-01-01..2025-12-31.
- A hand-verification table for 2023-01-10, 2024-01-01 (year boundary) and 2025-12-28, per asset.
