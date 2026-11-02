"""Example MongoDB queries for the text database (read-only).

These are the same queries as docs/text/mongodb_queries.js (for mongosh or
MongoDB Compass) and the ones shown in report section 5.1. Running them checks
that the loaded data can be queried the way downstream users need: by date,
source, target and label, and that it matches the handover tables.

    python src/run_text_pipeline.py mongo-queries

Results are printed and saved to data/processed/text/mongo_query_results.json.
Nothing is written to the database.
"""
import json
from datetime import datetime, timezone

from . import config
from .mongo_store import connect

LLM = "local_llm_label_scoring"
OUT = config.ROOT / "data/processed/text/mongo_query_results.json"


def q0_collection_counts(db):
    """Validation: documents in each collection."""
    return {c: db[c].count_documents({}) for c in sorted(db.list_collection_names())}


def q1_labels_by_target(db):
    """Sentiment labels by target and label (all completed local-model labels)."""
    rows = db.annotations.aggregate([
        {"$match": {"method_id": LLM, "status": "ok"}},
        {"$group": {"_id": {"target": "$target_id", "label": "$label"}, "n": {"$sum": 1}}},
        {"$sort": {"_id.target": 1, "_id.label": 1}},
    ])
    return [dict(target=r["_id"]["target"], label=r["_id"]["label"], n=r["n"]) for r in rows]


def q2_current_labels(db):
    """Current labels only: drop the older labels that a corrected label replaces."""
    replaced = db.annotations.distinct("supersedes_annotation_id",
                                       {"method_id": LLM, "supersedes_annotation_id": {"$ne": None}})
    total = db.annotations.count_documents({"method_id": LLM, "status": "ok"})
    current = db.annotations.count_documents({"method_id": LLM, "status": "ok", "_id": {"$nin": replaced}})
    return dict(all_ok_labels=total, replaced=len(replaced), current_labels=current)


def q3_sources_for_one_day(db):
    """Eligible news and official documents for prediction date 2024-01-11."""
    rows = db.expansion_documents.aggregate([
        {"$match": {"daily.boundary_utc": "2024-01-11", "eligibility.eligible": True}},
        {"$group": {"_id": "$source.source_key", "n": {"$sum": 1}}},
        {"$sort": {"n": -1}},
    ])
    return [dict(source_key=r["_id"], n=r["n"]) for r in rows]


def q4_one_document_label(db):
    """One document with its label: the SEC dissent on the spot Bitcoin ETF approval."""
    return list(db.annotations.find(
        {"document_id": "sec_speeches_statements:crenshaw-statement-spot-bitcoin-011023",
         "method_id": LLM, "status": "ok"},
        {"_id": 0, "target_id": 1, "label": 1}))


def q5_btc_daily_net_tone(db):
    """Daily BTC net tone of news articles for one week (joins documents to labels).

    Should match text_daily_features (channel news, target BTC, content group
    news_other) in the handover ZIP.
    """
    replaced = db.annotations.distinct("supersedes_annotation_id",
                                       {"method_id": LLM, "supersedes_annotation_id": {"$ne": None}})
    rows = db.expansion_documents.aggregate([
        {"$match": {"daily.boundary_utc": {"$gte": "2024-01-08", "$lte": "2024-01-14"},
                    "eligibility.eligible": True, "channel": "news"}},
        {"$lookup": {"from": "annotations", "localField": "document_id",
                     "foreignField": "document_id", "as": "a"}},
        {"$unwind": "$a"},
        {"$match": {"a.method_id": LLM, "a.status": "ok", "a.target_id": "BTC",
                    "a._id": {"$nin": replaced}}},
        {"$group": {"_id": "$daily.boundary_utc", "n": {"$sum": 1},
                    "pos": {"$sum": {"$cond": [{"$eq": ["$a.label", "positive"]}, 1, 0]}},
                    "neg": {"$sum": {"$cond": [{"$eq": ["$a.label", "negative"]}, 1, 0]}}}},
        {"$project": {"_id": 0, "boundary_utc": "$_id", "n_labels": "$n",
                      "net_tone": {"$round": [{"$divide": [{"$subtract": ["$pos", "$neg"]}, "$n"]}, 4]}}},
        {"$sort": {"boundary_utc": 1}},
    ])
    return list(rows)


def q6_duplicate_keys(db):
    """Validation: no source record is stored twice (expect 0 in every collection)."""
    out = {}
    for c in ("documents", "documents_holdout_2025",
              "expansion_documents", "expansion_documents_holdout_2025"):
        dup = list(db[c].aggregate([
            {"$group": {"_id": {"s": "$source.source_key", "r": "$source_record_id"}, "n": {"$sum": 1}}},
            {"$match": {"n": {"$gt": 1}}}, {"$count": "groups"}]))
        out[c] = dup[0]["groups"] if dup else 0
    return out


QUERIES = [q0_collection_counts, q1_labels_by_target, q2_current_labels,
           q3_sources_for_one_day, q4_one_document_label, q5_btc_daily_net_tone,
           q6_duplicate_keys]


def main(argv=None):
    client, db = connect()
    results = dict(run_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   database=db.name, queries={})
    try:
        for q in QUERIES:
            res = q(db)
            results["queries"][q.__name__] = dict(description=q.__doc__.strip().splitlines()[0], result=res)
            print(f"\n{q.__name__}: {q.__doc__.strip().splitlines()[0]}")
            print(json.dumps(res, indent=1, ensure_ascii=False))
    finally:
        client.close()
    OUT.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nSaved {OUT.relative_to(config.ROOT)}")
