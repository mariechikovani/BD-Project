"""P1: download Binance spot 1h and 1m candles for BTC and ETH, 2023-2025, and check them.

Checks (same idea as Part 1):
  1. SHA-256 of every zip matches Binance's published .CHECKSUM file.
  2. Every expected candle is present once: no gaps, no duplicates.
  3. Prices are sane: low <= open, close <= high, all prices > 0, volume >= 0.
  4. 1h candles agree with 1m candles aggregated to the hour (close, high, low, volume).

Output:
  data/processed/candles/{BTC,ETH}_{1h,1m}.parquet
  results/pat/p1_manifest.csv      one row per zip: url, sha256, expected, ok
  results/pat/p1_quality.csv       one row per asset/interval: rows, gaps, duplicates, bad prices

Run:  python -m pat.p1_download_candles            (all)
      python -m pat.p1_download_candles --skip-1m  (hourly only, ~1 min)
Binance switched spot timestamps from milliseconds to microseconds on 2025-01-01; handled below.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import sys
import time
import zipfile

import numpy as np
import pandas as pd
import requests

from . import config as C

KLINE_COLS = ["open_time", "open", "high", "low", "close", "volume", "close_time",
              "quote_volume", "trades", "taker_buy_base", "taker_buy_quote", "ignore"]


def months():
    return pd.period_range(C.FIRST_MONTH, C.LAST_MONTH, freq="M").strftime("%Y-%m").tolist()


def fetch(url: str, tries: int = 4) -> bytes:
    for k in range(tries):
        try:
            r = requests.get(url, timeout=60)
            r.raise_for_status()
            return r.content
        except requests.RequestException as e:
            if k == tries - 1:
                raise
            print(f"  retry {k + 1} {url}: {e}")
            time.sleep(2 ** k)


def download_month(symbol: str, interval: str, month: str) -> dict:
    name = f"{symbol}-{interval}-{month}.zip"
    url = f"{C.BINANCE_BASE}/{symbol}/{interval}/{name}"
    out = C.RAW_DIR / symbol / interval / name
    out.parent.mkdir(parents=True, exist_ok=True)
    expected = fetch(url + ".CHECKSUM").decode().split()[0].strip().lower()
    if not out.exists() or hashlib.sha256(out.read_bytes()).hexdigest() != expected:
        out.write_bytes(fetch(url))
    got = hashlib.sha256(out.read_bytes()).hexdigest()
    return {"symbol": symbol, "interval": interval, "month": month, "url": url,
            "sha256": got, "expected": expected, "ok": got == expected, "path": str(out)}


def read_zip(path: str) -> pd.DataFrame:
    with zipfile.ZipFile(path) as z:
        raw = z.read(z.namelist()[0])
    first = raw[:200].decode(errors="ignore").lower()
    df = pd.read_csv(io.BytesIO(raw), header=0 if "open_time" in first else None)
    df = df.iloc[:, :12]
    df.columns = KLINE_COLS
    return df


def to_utc(ts: pd.Series) -> pd.Series:
    ts = ts.astype("int64")
    unit = np.where(ts > 10 ** 14, "us", "ms")          # microseconds from 2025 onward
    out = pd.Series(pd.NaT, index=ts.index, dtype="datetime64[ns, UTC]")
    for u in ("ms", "us"):
        m = unit == u
        if m.any():
            out[m] = pd.to_datetime(ts[m], unit=u, utc=True)
    return out


def clean(frames: list[pd.DataFrame]) -> pd.DataFrame:
    df = pd.concat(frames, ignore_index=True)
    df["timestamp"] = to_utc(df["open_time"])
    for c in ["open", "high", "low", "close", "volume", "quote_volume",
              "taker_buy_base", "taker_buy_quote"]:
        df[c] = df[c].astype(float)
    df["trades"] = df["trades"].astype("int64")
    return df.drop(columns=["open_time", "close_time", "ignore"]).sort_values("timestamp")


def quality(df: pd.DataFrame, asset: str, interval: str) -> dict:
    step = pd.Timedelta(interval.replace("m", "min"))
    full = pd.date_range(f"{C.FIRST_MONTH}-01", pd.Period(C.LAST_MONTH, "M").end_time.floor("D")
                         + pd.Timedelta(days=1), freq=step, tz="UTC", inclusive="left")
    dup = int(df["timestamp"].duplicated().sum())
    missing = full.difference(pd.DatetimeIndex(df["timestamp"]))
    bad = ((df["low"] > df[["open", "close"]].min(axis=1)) |
           (df["high"] < df[["open", "close"]].max(axis=1)) |
           (df[["open", "high", "low", "close"]] <= 0).any(axis=1) |
           (df["volume"] < 0))
    return {"asset": asset, "interval": interval, "rows": len(df), "expected_rows": len(full),
            "duplicates": dup, "missing": len(missing),
            "missing_first": str(missing[:5].tolist()), "bad_price_rows": int(bad.sum()),
            "first": str(df["timestamp"].min()), "last": str(df["timestamp"].max())}


def cross_check(h: pd.DataFrame, m: pd.DataFrame) -> dict:
    agg = (m.set_index("timestamp").resample("1h")
           .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}))
    j = h.set_index("timestamp")[["open", "high", "low", "close", "volume"]].join(agg, rsuffix="_m", how="inner")
    rel = {c: float((j[c] - j[f"{c}_m"]).abs().div(j[c].abs() + 1e-12).max()) for c in
           ["open", "high", "low", "close", "volume"]}
    return {f"max_rel_diff_{k}": v for k, v in rel.items()} | {"hours_compared": len(j)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-1m", action="store_true")
    a = ap.parse_args(argv)
    intervals = ["1h"] if a.skip_1m else C.INTERVALS
    C.CANDLE_DIR.mkdir(parents=True, exist_ok=True)
    C.RESULTS.mkdir(parents=True, exist_ok=True)

    manifest, qual, data = [], [], {}
    for asset, sym in C.SYMBOLS.items():
        for iv in intervals:
            print(f"{sym} {iv}")
            rows = [download_month(sym, iv, m) for m in months()]
            manifest += rows
            bad = [r["month"] for r in rows if not r["ok"]]
            if bad:
                sys.exit(f"CHECKSUM MISMATCH {sym} {iv}: {bad}. Delete those zips and rerun.")
            df = clean([read_zip(r["path"]) for r in rows])
            df = df.drop_duplicates("timestamp", keep="first")
            df.to_parquet(C.CANDLE_DIR / f"{asset}_{iv}.parquet", index=False)
            data[(asset, iv)] = df
            qual.append(quality(df, asset, iv))
        if (asset, "1m") in data:
            qual[-1] |= cross_check(data[(asset, "1h")], data[(asset, "1m")])

    pd.DataFrame(manifest).to_csv(C.RESULTS / "p1_manifest.csv", index=False)
    q = pd.DataFrame(qual)
    q.to_csv(C.RESULTS / "p1_quality.csv", index=False)
    print(q.to_string())
    print(f"\nAll {len(manifest)} checksums OK. Candles in {C.CANDLE_DIR}")


if __name__ == "__main__":
    main()
