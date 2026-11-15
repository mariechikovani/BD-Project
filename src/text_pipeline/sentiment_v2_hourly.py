"""
    python src/run_text_pipeline.py sentiment-v2-hourly
"""
import pandas as pd

from . import config

DIR = config.ROOT / "data/processed/text/sentiment-v2"
SOURCES = ["news_official", "musk_trump", "telegram", "reddit"]
SOURCE_GROUP = {"news_official": "news_official", "musk_trump": "musk_trump", "telegram": "telegram",
                "reddit": "reddit"}


def load():
    frames = []
    for s in SOURCES:
        path = DIR / f"{s}.csv.gz"
        if path.exists():
            frames.append(pd.read_csv(path))
    return pd.concat(frames, ignore_index=True)


def to_number(v):
    if pd.isna(v):
        return None
    s = str(v).strip().upper()
    mult = {"K": 1e3, "M": 1e6}.get(s[-1:], 1)
    try:
        return float(s.rstrip("KM")) * mult
    except ValueError:
        return None


def main(argv=None):
    d = load()
    d["influence"] = d.influence.map(to_number)
    d = d[d.published_at_utc.notna() & d.targets.notna() & (d.targets != "")].copy()
    d["n_assets"] = d.targets.str.count(";") + 1
    d = d.assign(asset=d.targets.str.split(";")).explode("asset")
    d["published_at_utc"] = pd.to_datetime(d.published_at_utc, utc=True, format="ISO8601")
    d["hour_utc"] = d.published_at_utc.dt.floor("h")
    d["source_group"] = d.source.map(SOURCE_GROUP)
    d.loc[(d.source == "news_official") & (d.actor_type != "publisher"), "source_group"] = "official"
    d["price_commentary"] = d.content_type.eq("market_price_commentary")
    d["label"] = pd.cut(d.score, [-2, -0.2, 0.2, 2], labels=["negative", "neutral", "positive"]).astype(str)
    items = d[["doc_id", "asset", "n_assets", "source_group", "sub_source", "actor_type", "content_type",
               "price_commentary", "published_at_utc", "hour_utc", "period", "finbert_score", "twitter_score",
               "score", "label", "influence"]].sort_values(["published_at_utc", "doc_id", "asset"])
    items.to_csv(DIR / "sentiment_items.csv.gz", index=False, date_format="%Y-%m-%dT%H:%M:%SZ")

    g = items.groupby(["hour_utc", "asset", "source_group", "price_commentary"])
    hourly = g.agg(n_items=("doc_id", "size"), mean_score=("score", "mean"),
                   n_positive=("label", lambda x: (x == "positive").sum()),
                   n_negative=("label", lambda x: (x == "negative").sum())).reset_index()
    hourly["period"] = hourly.hour_utc.lt(pd.Timestamp("2025-01-01", tz="UTC")).map(
        {True: "development", False: "holdout_2025"})
    hourly["mean_score"] = hourly.mean_score.round(4)
    hourly.to_csv(DIR / "sentiment_hourly.csv.gz", index=False, date_format="%Y-%m-%dT%H:%M:%SZ")
    print(f"items: {len(items):,} rows | hourly: {len(hourly):,} rows")
    print(items.groupby(["source_group", "period"]).size().unstack(fill_value=0))
