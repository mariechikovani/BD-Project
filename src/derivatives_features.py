"""
    python src/derivatives_features.py

Daily, weekly and bi-weekly features from Binance perpetual futures
(downloaded by src/collect_derivatives_data.py).

For a boundary t and window length L (1, 7 or 14 days), only data stamped before t is used:

- funding_rate_last:      the last funding rate set at or before t.
- funding_rate_mean:      the mean funding rate set in (t - L, t].
- open_interest_usd:      open interest (USDT value) in the last 5-minute snapshot before t.
- open_interest_change:   relative change in open interest from the last snapshot before
                          t - L to the last snapshot before t.
- long_short_ratio:       mean all-account long/short ratio over [t - L, t).
- top_trader_long_short_ratio: mean top-trader long/short position ratio over [t - L, t).
- taker_buy_sell_ratio:   mean taker buy/sell volume ratio over [t - L, t).

Boundaries are the same as for the crypto targets. Output:
data/processed/derivatives/derivatives_{daily,weekly,biweekly}_features.csv.
"""
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW = REPO_ROOT / "data" / "raw" / "derivatives"
CRYPTO = REPO_ROOT / "data" / "processed" / "crypto"
OUT = REPO_ROOT / "data" / "processed" / "derivatives"
SYMBOLS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT"}
FREQS = {"daily": 1, "weekly": 7, "biweekly": 14}
METRIC_COLS = {"count_long_short_ratio": "long_short_ratio",
               "sum_toptrader_long_short_ratio": "top_trader_long_short_ratio",
               "sum_taker_long_short_vol_ratio": "taker_buy_sell_ratio"}


def read_zips(folder):
    frames = []
    for z in sorted(folder.glob("*.zip")):
        with zipfile.ZipFile(z) as f:
            with f.open(f.namelist()[0]) as fh:
                frames.append(pd.read_csv(fh))
    return pd.concat(frames, ignore_index=True)


def load(symbol):
    fr = read_zips(RAW / "fundingRate" / symbol)
    fr["time"] = pd.to_datetime(fr.calc_time.astype("int64"), unit="ms", utc=True).dt.floor("s")
    fr = fr[["time", "last_funding_rate"]].drop_duplicates("time").sort_values("time").set_index("time")
    m = read_zips(RAW / "metrics" / symbol)
    m["time"] = pd.to_datetime(m.create_time, utc=True)
    m = m.rename(columns=METRIC_COLS)
    cols = ["sum_open_interest_value", *METRIC_COLS.values()]
    m = m[["time", *cols]].drop_duplicates("time").sort_values("time").set_index("time")
    m[cols] = m[cols].apply(pd.to_numeric, errors="coerce")
    # A few snapshots (e.g. 10 April 2023) report zero for every field: a recording gap,
    # not a real value, so they are treated as missing.
    m[cols] = m[cols].where(m[cols] > 0)
    return fr.last_funding_rate.astype(float), m


def last_before(s, times, strict):
    pos = s.index.searchsorted(times, side="left" if strict else "right") - 1
    vals = s.values[np.maximum(pos, 0)]
    return np.where(pos >= 0, vals, np.nan)


def window_mean(s, starts, ends, closed_right):
    s = s.dropna()
    cum = np.concatenate([[0.0], s.cumsum().values])
    side = "right" if closed_right else "left"
    lo = s.index.searchsorted(starts, side=side)
    hi = s.index.searchsorted(ends, side=side)
    n = hi - lo
    return np.where(n > 0, (cum[hi] - cum[lo]) / np.maximum(n, 1), np.nan)


def grid(freq):
    if freq == "daily":
        t = pd.date_range("2023-01-01", "2025-12-31", freq="D", tz="UTC")
        return pd.DataFrame([(a, x) for a in SYMBOLS for x in t], columns=["crypto_asset", "prediction_time_utc"])
    g = pd.read_csv(CRYPTO / f"crypto_{freq}_targets.csv", usecols=["asset", "prediction_time_utc"])
    g["prediction_time_utc"] = pd.to_datetime(g.prediction_time_utc, utc=True)
    return g.rename(columns={"asset": "crypto_asset"})


def build(freq, data):
    days = FREQS[freq]
    out = []
    for asset, g in grid(freq).groupby("crypto_asset"):
        funding, m = data[asset]
        t = pd.DatetimeIndex(g.prediction_time_utc)
        start = t - pd.Timedelta(days=days)
        oi = m.sum_open_interest_value.dropna()
        oi_now = last_before(oi, t, strict=True)
        oi_then = last_before(oi, start, strict=True)
        row = dict(crypto_asset=asset, prediction_time_utc=t,
                   funding_rate_last=last_before(funding, t, strict=False),
                   funding_rate_mean=window_mean(funding, start, t, closed_right=True),
                   open_interest_usd=oi_now, open_interest_change=oi_now / oi_then - 1)
        for c in METRIC_COLS.values():
            row[c] = window_mean(m[c], start, t, closed_right=False)
        out.append(pd.DataFrame(row))
    df = pd.concat(out, ignore_index=True)
    df["window_days"] = days
    df["prediction_time_utc"] = df.prediction_time_utc.dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return df


def check(df, freq):
    assert not df[["crypto_asset", "prediction_time_utc"]].duplicated().any(), f"{freq}: duplicate keys"
    missing = df.drop(columns=["crypto_asset", "prediction_time_utc"]).isna().mean()
    assert (missing < 0.01).all(), f"{freq}: too many missing values\n{missing}"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    data = {a: load(s) for a, s in SYMBOLS.items()}
    for freq in FREQS:
        df = build(freq, data)
        check(df, freq)
        path = OUT / f"derivatives_{freq}_features.csv"
        df.to_csv(path, index=False)
        print(f"{freq}: {len(df):,} rows -> {path.relative_to(REPO_ROOT)}; missing cells "
              f"{int(df.isna().sum().sum())}")


if __name__ == "__main__":
    main()
