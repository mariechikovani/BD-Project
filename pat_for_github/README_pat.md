# Pat: hourly market data and effect tests

Everything is in `pat/`. Settings (paths, column names, horizons, primary tests) live in `pat/config.py` only.

## Setup
```bash
pip install pandas pyarrow requests statsmodels scipy matplotlib
```
Run every command from the repo root (the folder that contains `pat/`).

## P1 — candles (do now, ~10–20 min, needs internet)
```bash
python -m pat.p1_download_candles
```
- Downloads Binance spot monthly 1h + 1m candles, BTCUSDT + ETHUSDT, Jan 2023 – Dec 2025.
- Every zip is checked against Binance's `.CHECKSUM` (SHA-256). A mismatch stops the run.
- Writes `data/processed/candles/{BTC,ETH}_{1h,1m}.parquet`, `results/pat/p1_manifest.csv` (hash per file) and `results/pat/p1_quality.csv` (rows, gaps, duplicates, bad prices, 1h vs 1m agreement).
- 2025 files use microsecond timestamps (Binance changed this on 1 Jan 2025); the script handles it.
- Binance had a few short outages, so a handful of missing 1m candles is normal; they are listed, not filled.
- Send Jade and Marie a message when this is done (J3 and M4 need it).

## Inputs from teammates
| File | From | Notes |
|---|---|---|
| `data/processed/text/sentiment-v2/sentiment_items.csv.gz` | Jade (branch `sentiment-v2`) | one row per item and asset; uses `published_at_utc`, `asset`, `source_group`, `price_commentary`, `score`, `finbert_score`, `twitter_score`, `label` |
| `data/processed/equity_hourly.parquet` (or .csv) | Avisa, A2 | `timestamp` (UTC hour), `spy_ret`, optional `us_open`. If missing, the scripts run without it and warn. |

Main sentiment = Jade's combined `score`; FinBERT, Twitter-model and label versions are robustness checks (`PRIMARY_SCORE` in config).
News activity = log(1 + number of items) per hour, because Reddit posts arrive in almost every hour.
Source types: reddit, telegram, news_official, official, price_commentary (musk_trump has too few items and only counts in "all").

## P2 — event study + Granger on 2023–2024 (~2 min)
```bash
python -m pat.p2_event_study
```
Outputs in `results/pat/`: `p2_regressions.csv`, `p2_hit_rates.csv`, `p2_granger.csv`, `p2_event_paths.csv`, `figures/event_paths_{BTC,ETH}.png` (for Marie's slides, M6).

## P3 — placebo + smallest detectable effect (~6–15 min)
```bash
python -m pat.p3_placebo_mde
```
Outputs `p3_placebo_mde.csv` (placebo p-value and MDE for every coefficient).

## P4 — Monday 16: freeze, then the one 2025 test
1. With the team, agree `PRIMARY_TESTS` in `config.py` (default: pooled sentiment → BTC and ETH returns at 1/4/24 h). To add a source type: `{"asset": "BTC", "outcome": "ret", "horizon": 4, "source": "news"}`.
2. `python -m pat.p4_holdout freeze` → commit `results/pat/frozen_method.json`.
3. `python -m pat.p4_holdout run` — once.

Locks: 2025 data cannot be loaded before the freeze; the run refuses if any script changed after the freeze; it refuses a second run (`--force "reason"` only after a crash, and the reason is logged).

## Testing without real data
```bash
python -m pat.make_synthetic --out /tmp/fake
PAT_FAKE=/tmp/fake python -m pat.p2_event_study      # same for p3, p4
```
The fake data has a planted effect (the "news" source moves returns over 4 h and every news hour raises volume) and a null source ("crypto_posts"). The pipeline finds the first and not the second.
