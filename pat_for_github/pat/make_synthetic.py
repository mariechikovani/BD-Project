"""Fake data with a KNOWN planted effect, to test the pipeline before the real files arrive.

Planted: 'news' items move the next 4 hours by +0.20% per unit of sentiment and raise volume
by ~25% in the first hour; 'crypto_posts' have no effect at all. A working pipeline should
find the first, not the second, and the placebo should not find either in shuffled data.

    python -m pat.make_synthetic --out /tmp/fake   (then point config paths there)
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--items-per-day", type=float, default=12)
    a = ap.parse_args(argv)
    out = Path(a.out)
    (out / "candles").mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)

    hours = pd.date_range("2023-01-01", "2026-01-01", freq="1h", tz="UTC", inclusive="left")
    n_items = int(a.items_per_day * len(hours) / 24)
    t = hours[0] + pd.to_timedelta(rng.uniform(0, len(hours) * 3600 - 1, n_items), unit="s")
    src = rng.choice(["news", "official", "price_commentary", "crypto_posts"], n_items, p=[.4, .1, .2, .3])
    target = rng.choice(["BTC", "ETH", "crypto"], n_items, p=[.45, .25, .3])
    true = rng.choice([-1, 0, 1], n_items, p=[.3, .35, .35])
    lab = {-1: "negative", 0: "neutral", 1: "positive"}

    def noisy(acc):
        flip = rng.random(n_items) > acc
        return np.where(flip, rng.choice([-1, 0, 1], n_items), true)
    items = pd.DataFrame({"timestamp": t, "source_type": src, "target": target,
                          "finbert_label": [lab[x] for x in noisy(.8)],
                          "cryptobert_label": [lab[x] for x in noisy(.75)],
                          "phi_label": [lab[x] for x in noisy(.7)]}).sort_values("timestamp")
    items.to_parquet(out / "sentiment_hourly.parquet", index=False)

    # equity control: hourly SPY log return during US hours, carried forward otherwise
    ny = hours.tz_convert("America/New_York")
    us = (ny.dayofweek < 5) & (ny.hour * 60 + ny.minute >= 570) & (ny.hour * 60 + ny.minute < 960)
    spy = np.where(us, rng.normal(0, 0.15, len(hours)), np.nan)
    pd.DataFrame({"timestamp": hours, "spy_ret": pd.Series(spy).ffill().fillna(0).values,
                  "us_open": us.astype(int)}).to_parquet(out / "equity_hourly.parquet", index=False)

    ev = items.assign(eh=items.timestamp.dt.floor("h") + pd.Timedelta(hours=1), s=true[items.index])
    for asset, p0, sig in [("BTC", 16500, 0.0007), ("ETH", 1200, 0.0009)]:
        e = ev[(ev.target == asset) | (ev.target == "crypto")]
        drift_h = pd.Series(0.0, index=hours)
        vol_mult = pd.Series(1.0, index=hours)
        nw = e[e.source_type == "news"].groupby("eh").s.mean()
        for k in range(4):        # +0.20% total over 4h per unit sentiment
            drift_h = drift_h.add((nw * 0.0005).shift(k, freq="h").reindex(hours).fillna(0), fill_value=0)
        vol_mult = vol_mult + 0.25 * e.groupby("eh").size().clip(upper=1).reindex(hours).fillna(0)
        mins = pd.date_range(hours[0], hours[-1] + pd.Timedelta(hours=1), freq="1min", inclusive="left")
        hod = mins.hour.to_numpy()
        season = 1 + 0.3 * np.sin(2 * np.pi * (hod - 14) / 24)
        r = rng.standard_t(5, len(mins)) * sig * season / np.sqrt(5 / 3)
        r += np.repeat(drift_h.to_numpy() / 60, 60)
        lp = np.log(p0) + np.cumsum(r)
        close = np.exp(lp)
        opn = np.r_[p0, close[:-1]]
        noise = np.abs(rng.normal(0, sig / 3, len(mins)))
        high = np.maximum(opn, close) * np.exp(noise)
        low = np.minimum(opn, close) * np.exp(-noise)
        volume = rng.lognormal(2, 0.5, len(mins)) * season * np.repeat(vol_mult.to_numpy(), 60)
        m = pd.DataFrame({"timestamp": mins, "open": opn, "high": high, "low": low, "close": close,
                          "volume": volume})
        m.to_parquet(out / "candles" / f"{asset}_1m.parquet", index=False)
        h = (m.set_index("timestamp").resample("1h")
             .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
             .reset_index())
        h.to_parquet(out / "candles" / f"{asset}_1h.parquet", index=False)
    print(f"fake data in {out}: {n_items:,} items")


if __name__ == "__main__":
    main()
