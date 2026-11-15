"""Shared settings for Pat's part (hourly market data and effect tests).

Change paths here, not inside the scripts. Every script reads this file.
"""
from pathlib import Path

# ---------------------------------------------------------------- paths
ROOT = Path(__file__).resolve().parents[1]          # folder that contains pat/
DATA = ROOT / "data"
RAW_DIR = DATA / "raw" / "binance"                  # downloaded zips + .CHECKSUM files
CANDLE_DIR = DATA / "processed" / "candles"         # cleaned parquet candles
RESULTS = ROOT / "results" / "pat"                  # tables, figures, logs
FIG_DIR = RESULTS / "figures"

# Inputs from teammates (put the files here or change the paths)
SENTIMENT_FILE = DATA / "processed" / "text" / "sentiment-v2" / "sentiment_items.csv.gz"   # from Jade (J1)
EQUITY_FILE = DATA / "processed" / "equity_hourly.parquet"         # from Avisa (A2); .csv also accepted

# Test mode: PAT_FAKE=/tmp/fake points everything at data from make_synthetic.py
import os
if os.environ.get("PAT_FAKE"):
    _f = Path(os.environ["PAT_FAKE"])
    CANDLE_DIR, SENTIMENT_FILE, EQUITY_FILE = _f / "candles", _f / "sentiment_hourly.parquet", _f / "equity_hourly.parquet"
    RESULTS = _f / "results"
    FIG_DIR = RESULTS / "figures"

# ---------------------------------------------------------------- market data
SYMBOLS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT"}
INTERVALS = ["1h", "1m"]
FIRST_MONTH = "2023-01"
LAST_MONTH = "2025-12"
BINANCE_BASE = "https://data.binance.vision/data/spot/monthly/klines"

# ---------------------------------------------------------------- sample split
TRAIN_START = "2023-01-01"
TRAIN_END = "2025-01-01"        # exclusive: 2023-2024 is the development sample
HOLDOUT_START = "2025-01-01"
HOLDOUT_END = "2026-01-01"      # exclusive

# ---------------------------------------------------------------- sentiment file columns
# Jade's sentiment-v2 file: data/processed/text/sentiment-v2/sentiment_items.csv.gz
# (one row per item and asset; items about two assets already appear twice).
SENT_COLS = {
    "timestamp": "published_at_utc",   # UTC publication time
    "asset": "asset",                  # BTC / ETH / crypto_general (-> both)
    "source_group": "source_group",    # reddit / telegram / news_official / official / musk_trump
    "price_commentary": "price_commentary",
}
# Sentiment columns (continuous, -1..1). PRIMARY_SCORE is used in all main results;
# the others are robustness checks. "label" = Jade's positive/neutral/negative (+1/0/-1).
SCORE_COLS = {"score": "score", "finbert": "finbert_score", "twitter": "twitter_score", "label": "label"}
PRIMARY_SCORE = "score"
# Source types with fewer items than this in 2023-24 are only counted in "all".
MIN_SOURCE_ITEMS = 200

# Avisa's equity file: timestamp (UTC, start of the hour) and the latest S&P 500 ETF
# log return known at that hour. Edit if her names differ.
EQUITY_COLS = {"timestamp": "timestamp", "ret": "spy_ret", "us_open": "us_open"}

# ---------------------------------------------------------------- tests
HORIZONS = [1, 4, 24]           # hours after news
OUTCOMES = ["ret", "logrv", "logvol"]   # forward log return, log realised vol, log volume
PAST_RET_LAGS = [1, 4, 24]      # past-return controls (hours)
GRANGER_MAX_LAG = 24
N_PLACEBO = 1000
PLACEBO_SEED = 20261114
ALPHA = 0.05
POWER = 0.80
EVENT_WINDOW = 24               # +/- hours in the event-time figure

# Pre-registered primary hypotheses for the single 2025 holdout test.
# Written down before anyone looks at 2025. Do not edit after the freeze.
PRIMARY_TESTS = [
    {"asset": a, "outcome": "ret", "horizon": h, "source": "all"}
    for a in ["BTC", "ETH"] for h in HORIZONS
]
