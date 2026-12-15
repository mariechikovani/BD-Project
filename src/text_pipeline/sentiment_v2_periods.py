"""Weekly and bi-weekly sentiment v2 features.

    python src/run_text_pipeline.py sentiment-v2-periods

Uses the same Monday 00:00 UTC boundaries as the crypto targets
(data/processed/crypto/crypto_weekly_targets.csv and crypto_biweekly_targets.csv).
A row for boundary t only uses information from before t:

- texts published in [t - L, t), with L = 7 days (weekly) or 14 days (bi-weekly);
- Whale Alert hours that ended at or before t;
- Fear & Greed values dated t - L - 1 day to t - 1 day (the value dated D is only
  used from D + 1 day 00:00 UTC, so a value published during day D is never used early).

All texts are scored by the same method (the average of FinBERT and Twitter-RoBERTa,
see sentiment_v2.py), so the weekly tone of every channel is on the same scale.
Windows with no text are left empty, not counted as neutral.
"""
import numpy as np
import pandas as pd

from . import config

DIR = config.ROOT / "data/processed/text/sentiment-v2"
CRYPTO = config.ROOT / "data/processed/crypto"
FREQS = {"daily": 1, "weekly": 7, "biweekly": 14}
WRITTEN = ("weekly", "biweekly")  # the daily rows are built on the fly by src/build_final_datasets.py
GROUPS = {"all": None, "news": ["news_official", "official"], "telegram": ["telegram"],
          "reddit": ["reddit"], "musk_trump": ["musk_trump"]}
HOLDOUT_START = pd.Timestamp("2025-01-01", tz="UTC")


def grid(freq):
    if freq == "daily":
        t = pd.date_range("2023-01-01", "2025-12-31", freq="D", tz="UTC")
        g = pd.DataFrame([(a, x) for a in ["BTC", "ETH"] for x in t], columns=["crypto_asset", "prediction_time_utc"])
        end = g.prediction_time_utc + pd.Timedelta(days=1)
        g["period"] = np.where(end <= HOLDOUT_START, "development",
                               np.where(g.prediction_time_utc >= HOLDOUT_START, "holdout_2025", "crosses_into_2025"))
        return g
    g = pd.read_csv(CRYPTO / f"crypto_{freq}_targets.csv", usecols=["asset", "prediction_time_utc", "period"])
    g["prediction_time_utc"] = pd.to_datetime(g.prediction_time_utc, utc=True)
    return g.rename(columns={"asset": "crypto_asset"})


def assign_boundary(times, boundaries, days):
    """Boundary t for each time, such that t - days <= time < t; NaT if none."""
    b = pd.DatetimeIndex(boundaries).sort_values().unique()
    pos = b.searchsorted(pd.DatetimeIndex(times), side="right")
    out = pd.Series(pd.NaT, index=times.index, dtype="datetime64[ns, UTC]")
    ok = pos < len(b)
    t = pd.Series(b[np.minimum(pos, len(b) - 1)], index=times.index)
    ok &= (t - pd.Timedelta(days=days)) <= times
    out[ok] = t[ok]
    return out


def summarise(d, prefix):
    g = d.groupby(["crypto_asset", "prediction_time_utc"])
    out = g.agg(n=("score", "size"), mean_score=("score", "mean"),
                share_positive=("label", lambda x: (x == "positive").mean()),
                share_negative=("label", lambda x: (x == "negative").mean()),
                n_days_with_text=("published_at_utc", lambda x: x.dt.floor("D").nunique()))
    return out.round(4).add_prefix(f"{prefix}_")


def text_features(items, g, days):
    items = items.copy()
    items["prediction_time_utc"] = assign_boundary(items.published_at_utc, g.prediction_time_utc, days)
    items = items[items.prediction_time_utc.notna()]
    target = items[items.asset.isin(["BTC", "ETH"])].rename(columns={"asset": "crypto_asset"})
    general = items[items.asset == "crypto_general"].drop_duplicates("doc_id")
    general = pd.concat([general.assign(crypto_asset=a) for a in ["BTC", "ETH"]])
    parts = []
    for name, sources in GROUPS.items():
        sub = target if sources is None else target[target.source_group.isin(sources)]
        parts.append(summarise(sub, name))
    parts.append(summarise(general, "general"))
    return pd.concat(parts, axis=1)


def whale_features(whale, g, days):
    whale = whale.copy()
    hour_end = whale.hour_utc + pd.Timedelta(hours=1)
    whale["prediction_time_utc"] = assign_boundary(hour_end - pd.Timedelta(seconds=1), g.prediction_time_utc, days)
    whale = whale[whale.prediction_time_utc.notna()]
    sums = whale.groupby(["asset", "prediction_time_utc"])[["n_alerts", "usd_total", "net_to_exchange_usd"]].sum()
    rows = []
    for asset in ["BTC", "ETH"]:
        own = sums.loc[asset] if asset in sums.index.get_level_values(0) else sums.iloc[:0]
        stable = sums.loc["stablecoin"] if "stablecoin" in sums.index.get_level_values(0) else sums.iloc[:0]
        frame = own.add_prefix("whale_").join(stable.add_prefix("whale_stablecoin_"), how="outer")
        frame["crypto_asset"] = asset
        rows.append(frame.reset_index())
    out = pd.concat(rows).set_index(["crypto_asset", "prediction_time_utc"])
    return out


def fear_greed_features(fng, g, days):
    fng = fng.copy()
    fng["available_at"] = pd.to_datetime(fng.date_utc, utc=True) + pd.Timedelta(days=1)
    fng = fng.set_index("available_at").fear_greed.sort_index()
    rows = []
    for t in g.prediction_time_utc.unique():
        w = fng[(fng.index > t - pd.Timedelta(days=days)) & (fng.index <= t)]
        rows.append(dict(prediction_time_utc=t, fear_greed_mean=w.mean() if len(w) else np.nan,
                         fear_greed_last=w.iloc[-1] if len(w) else np.nan,
                         fear_greed_change=w.iloc[-1] - w.iloc[0] if len(w) > 1 else np.nan))
    return pd.DataFrame(rows).set_index("prediction_time_utc").round(2)


def build(freq, items, whale, fng):
    days = FREQS[freq]
    g = grid(freq)
    out = g.set_index(["crypto_asset", "prediction_time_utc"])
    out = out.join(text_features(items, g, days)).join(whale_features(whale, g, days))
    out = out.reset_index().merge(fear_greed_features(fng, g, days).reset_index(), on="prediction_time_utc", how="left")
    counts = [c for c in out.columns if c.endswith("_n") or c.endswith("_n_days_with_text")
              or c.startswith("whale_")]
    out[counts] = out[counts].fillna(0)
    ints = [c for c in counts if not c.endswith("usd_total") and not c.endswith("_usd")]
    out[ints] = out[ints].astype(int)
    out["window_days"] = days
    out["prediction_time_utc"] = out.prediction_time_utc.dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return out.sort_values(["crypto_asset", "prediction_time_utc"]).reset_index(drop=True)


def check(df, freq):
    keys = df[["crypto_asset", "prediction_time_utc"]]
    assert not keys.duplicated().any(), f"{freq}: duplicate keys"
    for p in ["all", "news", "telegram", "reddit", "musk_trump", "general"]:
        n, s = df[f"{p}_n"], df[f"{p}_mean_score"]
        assert (s.isna() == (n == 0)).all(), f"{freq}: {p} tone must be empty exactly when there is no text"
        assert s.dropna().between(-1, 1).all(), f"{freq}: {p} tone outside [-1, 1]"


def load_inputs():
    items = pd.read_csv(DIR / "sentiment_items.csv.gz")
    items["published_at_utc"] = pd.to_datetime(items.published_at_utc, utc=True, format="ISO8601")
    whale = pd.read_csv(DIR / "whale_hourly.csv.gz")
    whale["hour_utc"] = pd.to_datetime(whale.hour_utc, utc=True, format="ISO8601")
    fng = pd.read_csv(DIR / "fear_greed_daily.csv")
    return items, whale, fng


def main(argv=None):
    items, whale, fng = load_inputs()
    for freq in WRITTEN:
        df = build(freq, items, whale, fng)
        check(df, freq)
        path = DIR / f"sentiment_{freq}.csv"
        df.to_csv(path, index=False)
        dev = df[df.period == "development"]
        print(f"{freq}: {len(df):,} rows -> {path.relative_to(config.ROOT)}")
        print(f"  development windows with BTC/ETH text: "
              f"{int((dev.all_n > 0).sum())} of {len(dev)}; median texts per window "
              f"{dev.groupby('crypto_asset').all_n.median().to_dict()}")
