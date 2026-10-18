"""Step 2 of 3: turn the verified Binance ZIP archives into one clean daily candle file.

Input : data/raw/crypto/{SYMBOL}/{SYMBOL}-1d-{YYYY-MM}.zip  (from collect_crypto_data.py)
Output: data/processed/crypto/crypto_daily_clean.csv

Key rules
---------
* Binance spot timestamps are epoch MILLISECONDS before 2025 and epoch
  MICROSECONDS from January 2025 onward. Each value is converted according
  to its own magnitude, so a mixed file would still be parsed correctly.
* Columns are read in Binance's documented order. A header row is detected
  (first field not numeric) so the first real candle is never discarded.
* Exact duplicate rows are dropped automatically. Conflicting duplicates
  (same asset and day, different values) stop the script for human review.
* Missing days are NEVER filled, forward-filled or zeroed. They are reported.
* Unusual price moves are NOT removed.

Usage (from the repository root):
    python src/clean_crypto_data.py
"""

from __future__ import annotations

import csv
import io
import sys
import zipfile
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = REPO_ROOT / "data" / "raw" / "crypto"
LOG_PATH = RAW_DIR / "collection_log.csv"
OUT_PATH = REPO_ROOT / "data" / "processed" / "crypto" / "crypto_daily_clean.csv"

SYMBOL_TO_ASSET = {"BTCUSDT": "BTC", "ETHUSDT": "ETH"}

# Official Binance kline column order
# https://github.com/binance/binance-public-data#klines
BINANCE_COLUMNS = [
    "open_time",
    "open",
    "high",
    "low",
    "close",
    "volume",                 # base asset (BTC / ETH)
    "close_time",
    "quote_asset_volume",     # USDT
    "number_of_trades",
    "taker_buy_base_asset_volume",
    "taker_buy_quote_asset_volume",
    "ignore",
]

OUTPUT_COLUMNS = [
    "asset",
    "symbol",
    "quote_currency",
    "candle_open_utc",
    "period_end_utc",
    "source_close_time_utc",
    "open",
    "high",
    "low",
    "close",
    "volume_base",
    "volume_quote",
    "trade_count",
    "source_file",
]

# Epoch values above this are microseconds (ms epoch for year 5000 is ~9.5e13).
MICROSECOND_THRESHOLD = 10**14


def epoch_to_utc(values: pd.Series) -> pd.Series:
    """Convert integer epoch values that may be in ms or µs to UTC timestamps."""
    values = values.astype("int64")
    is_micro = values >= MICROSECOND_THRESHOLD
    micros = values.where(is_micro, values * 1000)
    return pd.to_datetime(micros, unit="us", utc=True)


def read_archive(zip_path: Path) -> pd.DataFrame:
    with zipfile.ZipFile(zip_path) as archive:
        members = [n for n in archive.namelist() if n.lower().endswith(".csv")]
        if len(members) != 1:
            raise ValueError(f"{zip_path.name}: expected one CSV inside, found {members}")
        text = archive.read(members[0]).decode("utf-8")

    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if r]  # ignore blank lines
    if not rows:
        raise ValueError(f"{zip_path.name}: archive CSV is empty")

    header_present = not rows[0][0].strip().lstrip("-").isdigit()
    if header_present:
        rows = rows[1:]
    if any(len(r) != len(BINANCE_COLUMNS) for r in rows):
        raise ValueError(f"{zip_path.name}: unexpected number of columns")

    frame = pd.DataFrame(rows, columns=BINANCE_COLUMNS)
    frame["source_file"] = zip_path.name
    frame.attrs["header_present"] = header_present
    return frame


def build_clean(raw: pd.DataFrame, symbol: str) -> pd.DataFrame:
    out = pd.DataFrame()
    out["asset"] = [SYMBOL_TO_ASSET[symbol]] * len(raw)
    out["symbol"] = symbol
    out["quote_currency"] = "USDT"
    out["candle_open_utc"] = epoch_to_utc(raw["open_time"].astype("int64"))
    out["period_end_utc"] = out["candle_open_utc"] + pd.Timedelta(days=1)
    out["source_close_time_utc"] = epoch_to_utc(raw["close_time"].astype("int64"))
    for col in ["open", "high", "low", "close"]:
        out[col] = pd.to_numeric(raw[col], errors="raise")
    out["volume_base"] = pd.to_numeric(raw["volume"], errors="raise")
    out["volume_quote"] = pd.to_numeric(raw["quote_asset_volume"], errors="raise")
    out["trade_count"] = pd.to_numeric(raw["number_of_trades"], errors="raise").astype("int64")
    out["source_file"] = raw["source_file"].values
    return out


def main() -> int:
    if not LOG_PATH.exists():
        print("collection_log.csv not found. Run src/collect_crypto_data.py first.", file=sys.stderr)
        return 1
    log = pd.read_csv(LOG_PATH)
    unverified = log[~log["checksum_verified"].astype(bool)]
    if len(unverified):
        print("Some archives are not checksum-verified; refusing to clean:", file=sys.stderr)
        print(unverified[["symbol", "archive_month", "download_status"]].to_string(index=False), file=sys.stderr)
        return 1

    pieces = []
    headers_seen = []
    for _, entry in log.iterrows():
        zip_path = REPO_ROOT / entry["local_filename"]
        raw = read_archive(zip_path)
        if raw.attrs["header_present"]:
            headers_seen.append(zip_path.name)
        pieces.append(build_clean(raw, entry["symbol"]))
    clean = pd.concat(pieces, ignore_index=True)
    print(f"Read {len(log)} archives, {len(clean)} raw candle rows.")
    if headers_seen:
        print(f"Header row detected and skipped in {len(headers_seen)} file(s).")

    # --- Duplicates ------------------------------------------------------------
    key = ["asset", "candle_open_utc"]
    value_cols = [c for c in OUTPUT_COLUMNS if c != "source_file"]
    exact = clean.duplicated(subset=value_cols, keep="first")
    if exact.any():
        print(f"Dropping {int(exact.sum())} exact duplicate candle(s).")
        clean = clean[~exact]
    conflicting = clean[clean.duplicated(subset=key, keep=False)]
    if len(conflicting):
        print("CONFLICTING duplicates found — review manually, nothing written:", file=sys.stderr)
        print(conflicting.to_string(index=False), file=sys.stderr)
        return 1

    clean = clean.sort_values(key).reset_index(drop=True)

    # --- Flags (reported, never "fixed") ---------------------------------------
    problems = []
    if not (clean["candle_open_utc"] == clean["candle_open_utc"].dt.normalize()).all():
        problems.append("some candles do not open at 00:00 UTC")
    for asset, group in clean.groupby("asset"):
        full = pd.date_range(group["candle_open_utc"].min(), group["candle_open_utc"].max(), freq="D", tz="UTC")
        missing = full.difference(group["candle_open_utc"])
        if len(missing):
            problems.append(f"{asset}: {len(missing)} missing day(s): {[d.date().isoformat() for d in missing]}")
    bad_ohlc = clean[
        (clean["low"] > clean[["open", "close"]].min(axis=1))
        | (clean["high"] < clean[["open", "close"]].max(axis=1))
    ]
    if len(bad_ohlc):
        problems.append(f"{len(bad_ohlc)} candle(s) violate low <= open/close <= high")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    clean[OUTPUT_COLUMNS].to_csv(OUT_PATH, index=False, date_format="%Y-%m-%dT%H:%M:%S.%fZ")
    print(f"Wrote {len(clean)} rows to {OUT_PATH.relative_to(REPO_ROOT)}")
    print(clean.groupby("asset")["candle_open_utc"].agg(["count", "min", "max"]).to_string())

    if problems:
        print("\nFLAGGED for investigation (data was NOT altered):", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
