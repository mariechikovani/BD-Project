"""
    python src/run_text_pipeline.py sentiment-v2-daily
"""
import pandas as pd

from . import config

DIR = config.ROOT / "data/processed/text/sentiment-v2"
GROUPS = {"all": None, "news": ["news_official", "official"], "telegram": ["telegram"], "reddit": ["reddit"]}


def summarise(d, prefix):
    g = d.groupby(["crypto_asset", "prediction_time_utc"])
    out = g.agg(n=("score", "size"), mean_score=("score", "mean"),
                share_positive=("label", lambda x: (x == "positive").mean()),
                share_negative=("label", lambda x: (x == "negative").mean()))
    return out.round(4).add_prefix(f"{prefix}_")


def main(argv=None):
    items = pd.read_csv(DIR / "sentiment_items.csv.gz")
    items["published_at_utc"] = pd.to_datetime(items.published_at_utc, utc=True, format="ISO8601")
    items["prediction_time_utc"] = items.published_at_utc.dt.floor("D") + pd.Timedelta(days=1)

    days = pd.date_range("2023-01-01", "2025-12-31", freq="D", tz="UTC")
    grid = pd.MultiIndex.from_product([["BTC", "ETH"], days], names=["crypto_asset", "prediction_time_utc"])
    out = pd.DataFrame(index=grid)

    target = items[items.asset.isin(["BTC", "ETH"])].rename(columns={"asset": "crypto_asset"})
    for name, sources in GROUPS.items():
        sub = target if sources is None else target[target.source_group.isin(sources)]
        out = out.join(summarise(sub, name))

    general = items[items.asset == "crypto_general"].drop_duplicates("doc_id")
    general = pd.concat([general.assign(crypto_asset=a) for a in ["BTC", "ETH"]])
    out = out.join(summarise(general, "general"))

    counts = [c for c in out.columns if c.endswith("_n")]
    out[counts] = out[counts].fillna(0).astype(int)
    out = out.reset_index()
    out.insert(2, "period", out.prediction_time_utc.lt(pd.Timestamp("2025-01-01", tz="UTC")).map(
        {True: "development", False: "holdout_2025"}))
    out["prediction_time_utc"] = out.prediction_time_utc.dt.strftime("%Y-%m-%d %H:%M:%S+00:00")
    out.to_csv(DIR / "sentiment_daily.csv", index=False)
    print(f"daily: {len(out):,} rows")
    print(out.groupby(["crypto_asset", "period"])[counts].apply(lambda x: (x > 0).sum()))
