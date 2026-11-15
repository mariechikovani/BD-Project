"""
    python src/run_text_pipeline.py sentiment-v2-mongo load
    python src/run_text_pipeline.py sentiment-v2-mongo verify
    python src/run_text_pipeline.py sentiment-v2-mongo queries
"""
import json
from datetime import datetime, timezone

import pandas as pd
from pymongo import ASCENDING, IndexModel

from . import config
from .mongo_store import connect

DIR = config.ROOT / "data/processed/text/sentiment-v2"
TEXT_FILES = ["news_official", "musk_trump", "telegram", "reddit"]
MODELS = ["finbert", "twitter"]
BATCH = 20_000


def clean(v):
    return None if pd.isna(v) else v


def to_utc(s):
    return pd.to_datetime(s, utc=True, format="ISO8601")


def text_docs():
    for name in TEXT_FILES:
        d = pd.read_csv(DIR / f"{name}.csv.gz")
        d["published_at_utc"] = to_utc(d.published_at_utc)
        for r in d.itertuples(index=False):
            r = r._asdict()
            yield {
                "doc_id": r["doc_id"], "source": r["source"], "sub_source": r["sub_source"],
                "actor_type": r["actor_type"], "content_type": clean(r["content_type"]),
                "published_at_utc": None if pd.isna(r["published_at_utc"]) else r["published_at_utc"].to_pydatetime(),
                "timestamp_precision": clean(r["timestamp_precision"]), "period": r["period"],
                "targets": r["targets"].split(";") if isinstance(r["targets"], str) and r["targets"] else [],
                "influence": clean(r["influence"]),
                "models": {m: {k: r[f"{m}_{k}"] for k in ("pos", "neu", "neg", "score")} for m in MODELS},
                "score": r["score"],
                "label": "positive" if r["score"] > 0.2 else "negative" if r["score"] < -0.2 else "neutral",
            }


def table_docs(file, dates):
    d = pd.read_csv(DIR / file)
    for c in dates:
        d[c] = to_utc(d[c])
    d = d.astype(object).where(d.notna(), None)
    for r in d.to_dict("records"):
        for c in dates:
            r[c] = r[c].to_pydatetime()
        yield r


def validation_docs():
    for name in ["models", "validation_results", "public_validation", "fear_greed_validation"]:
        yield {"_id": name, "result": json.loads((DIR / f"{name}.json").read_text())}


COLLECTIONS = {
    "v2_texts": (text_docs, [IndexModel("doc_id", unique=True),
                             IndexModel([("targets", ASCENDING), ("published_at_utc", ASCENDING)]),
                             IndexModel([("source", ASCENDING), ("period", ASCENDING)])]),
    "v2_sentiment_hourly": (lambda: table_docs("sentiment_hourly.csv.gz", ["hour_utc"]),
                            [IndexModel([("asset", ASCENDING), ("hour_utc", ASCENDING)])]),
    "v2_sentiment_daily": (lambda: table_docs("sentiment_daily.csv", ["prediction_time_utc"]),
                           [IndexModel([("crypto_asset", ASCENDING), ("prediction_time_utc", ASCENDING)], unique=True)]),
    "v2_hourly_prices": (lambda: table_docs("hourly_prices.csv.gz", ["hour_open_utc"]),
                         [IndexModel([("asset", ASCENDING), ("hour_open_utc", ASCENDING)], unique=True)]),
    "v2_whale_alerts": (lambda: table_docs("whale_alerts.csv.gz", ["published_at_utc", "hour_utc"]),
                        [IndexModel("doc_id", unique=True), IndexModel([("asset", ASCENDING), ("hour_utc", ASCENDING)])]),
    "v2_whale_hourly": (lambda: table_docs("whale_hourly.csv.gz", ["hour_utc"]),
                        [IndexModel([("asset", ASCENDING), ("hour_utc", ASCENDING)], unique=True)]),
    "v2_fear_greed": (lambda: table_docs("fear_greed_daily.csv", ["date_utc"]),
                      [IndexModel("date_utc", unique=True)]),
    "v2_validation": (validation_docs, []),
}

def expected_counts():
    out = {"v2_texts": sum(len(pd.read_csv(DIR / f"{n}.csv.gz", usecols=["doc_id"])) for n in TEXT_FILES)}
    for coll, file in [("v2_sentiment_hourly", "sentiment_hourly.csv.gz"), ("v2_sentiment_daily", "sentiment_daily.csv"),
                       ("v2_hourly_prices", "hourly_prices.csv.gz"), ("v2_whale_alerts", "whale_alerts.csv.gz"),
                       ("v2_whale_hourly", "whale_hourly.csv.gz"), ("v2_fear_greed", "fear_greed_daily.csv")]:
        out[coll] = len(pd.read_csv(DIR / file, usecols=[0]))
    out["v2_validation"] = 4
    return out


def load(db):
    for name, (docs, indexes) in COLLECTIONS.items():
        db[name].drop()
        batch, n = [], 0
        for doc in docs():
            batch.append(doc)
            if len(batch) == BATCH:
                db[name].insert_many(batch)
                n += len(batch)
                batch = []
        if batch:
            db[name].insert_many(batch)
            n += len(batch)
        if indexes:
            db[name].create_indexes(indexes)
        print(f"{name}: {n:,} documents")


def verify(db):
    ok = True
    for name, want in expected_counts().items():
        got = db[name].count_documents({})
        ok &= got == want
        print(f"{name}: {got:,} in MongoDB, {want:,} in files, {'ok' if got == want else 'MISMATCH'}")
    print("all counts match" if ok else "counts do not match")
    return ok


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def queries(db):
    q = {}
    q["q7_texts_by_source_and_period"] = [
        dict(source=r["_id"]["s"], period=r["_id"]["p"], n=r["n"], mean_score=round(r["m"], 4))
        for r in db.v2_texts.aggregate([
            {"$group": {"_id": {"s": "$source", "p": "$period"}, "n": {"$sum": 1}, "m": {"$avg": "$score"}}},
            {"$sort": {"_id.s": 1, "_id.p": 1}}])]
    q["q8_btc_hourly_sentiment_2024_01_11"] = [
        dict(hour_utc=r["_id"].isoformat(), n_items=r["n"], mean_score=round(r["m"], 4))
        for r in db.v2_sentiment_hourly.aggregate([
            {"$match": {"asset": "BTC", "price_commentary": False,
                        "hour_utc": {"$gte": utc(2024, 1, 11), "$lt": utc(2024, 1, 12)}}},
            {"$group": {"_id": "$hour_utc", "n": {"$sum": "$n_items"},
                        "w": {"$sum": {"$multiply": ["$mean_score", "$n_items"]}}}},
            {"$project": {"n": 1, "m": {"$divide": ["$w", "$n"]}}},
            {"$sort": {"_id": 1}}])]
    q["q9_btc_daily_sentiment_with_fear_greed_2024_01"] = [
        dict(date=r["prediction_time_utc"].date().isoformat(), reddit_mean=r.get("reddit_mean_score"),
             news_mean=r.get("news_mean_score"), fear_greed=(r["fg"] or [{}])[0].get("fear_greed"))
        for r in db.v2_sentiment_daily.aggregate([
            {"$match": {"crypto_asset": "BTC",
                        "prediction_time_utc": {"$gte": utc(2024, 1, 1), "$lt": utc(2024, 1, 8)}}},
            {"$lookup": {"from": "v2_fear_greed", "localField": "prediction_time_utc",
                         "foreignField": "date_utc", "as": "fg"}},
            {"$sort": {"prediction_time_utc": 1}}])]
    q["q10_top_reddit_btc_posts_2024_01_11"] = [
        dict(doc_id=r["doc_id"], subreddit=r["sub_source"], upvotes=r["influence"], score=r["score"], label=r["label"])
        for r in db.v2_texts.find({"source": "reddit", "targets": "BTC",
                                   "published_at_utc": {"$gte": utc(2024, 1, 11), "$lt": utc(2024, 1, 12)}})
        .sort("influence", -1).limit(5)]
    q["q11_largest_btc_exchange_inflow_hours_2024"] = [
        dict(hour_utc=r["hour_utc"].isoformat(), net_to_exchange_usd=r["net_to_exchange_usd"], n_alerts=r["n_alerts"])
        for r in db.v2_whale_hourly.find({"asset": "BTC", "period": "development",
                                          "hour_utc": {"$gte": utc(2024, 1, 1)}})
        .sort("net_to_exchange_usd", -1).limit(5)]
    q["q12_validation_duplicate_doc_ids"] = next(db.v2_texts.aggregate([
        {"$group": {"_id": "$doc_id", "n": {"$sum": 1}}}, {"$match": {"n": {"$gt": 1}}}, {"$count": "dups"}],
        allowDiskUse=True), {"dups": 0})["dups"]
    (DIR / "mongo_query_results.json").write_text(json.dumps(q, indent=2, default=str) + "\n")
    print(json.dumps(q, indent=2, default=str))


def main(argv=None):
    argv = argv or []
    if not argv or argv[0] not in ("load", "verify", "queries"):
        print(__doc__)
        return
    client, db = connect()
    try:
        if argv[0] == "queries":
            queries(db)
            return
        if argv[0] == "load":
            load(db)
        verify(db)
    finally:
        client.close()
