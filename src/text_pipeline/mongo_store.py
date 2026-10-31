"""Step 7: load processed text outputs into local MongoDB and reconcile counts.

Why MongoDB here: posts, articles, page-metadata observations and annotations
have different shapes, and we keep each source's original record intact inside
its document. A document store holds that without forcing one rigid table.

Safety rules built in:
- Connection details come from MONGODB_URI / MONGODB_DB (environment or the
  git-ignored .env file). The URI is never printed.
- Nothing is dropped or deleted. Documents are upserted by stable _id, so a
  rerun inserts nothing new and modifies nothing when inputs are unchanged.
- Annotations are insert-only: an existing annotation is never overwritten. A
  changed rule must get a new method_version, which creates new annotation IDs.
- Every run is recorded in `ingestion_runs`, including failures.
"""
import csv
import hashlib
import json
import os
import traceback
from datetime import datetime, timezone
from pathlib import Path

from . import config

DEFAULT_URI = "mongodb://127.0.0.1:27017"
DEFAULT_DB = "bd_text_pipeline"
BATCH = 2000

COLLECTIONS = {
    "source_manifests": "One record per archive file version (keyed by checksum).",
    "documents": "Standardised source documents for the 2023-2024 development period.",
    "documents_holdout_2025": "2025 documents, stored separately; not used for development.",
    "document_targets": "Links from a document to the company/asset/topic it concerns.",
    "annotations": "Relevance/sentiment decisions with origin, method and review status.",
    "events": "Underlying public statements/announcements (none created yet).",
    "news_metadata_observations": "Publication metadata retrieved from current article pages.",
    "ingestion_runs": "Log of every load: inputs, counts, outcome, failures.",
}

VALIDATORS = {
    "documents": {"$jsonSchema": {"bsonType": "object", "required": [
        "document_id", "doc_type", "source", "source_record_id", "text_original",
        "timestamp", "period", "processing_version"], "properties": {
        "document_id": {"bsonType": "string"}, "source_record_id": {"bsonType": "string"},
        "text_original": {"bsonType": ["string", "null"]},
        "period": {"enum": ["development"]}}}},
    "documents_holdout_2025": {"$jsonSchema": {"bsonType": "object", "required": [
        "document_id", "period"], "properties": {"period": {"enum": ["holdout_2025"]}}}},
    "annotations": {"$jsonSchema": {"bsonType": "object", "required": [
        "annotation_id", "document_id", "task", "origin", "method_id", "method_version",
        "label", "review_status"], "properties": {
        "origin": {"enum": ["rule", "ai_assisted", "human_bulk_acceptance", "human_independent",
                            "human_adjudicated", "model"]}}}},
    "events": {"$jsonSchema": {"bsonType": "object", "required": [
        "event_id", "event_type", "document_ids", "basis", "review_status"], "properties": {
        "document_ids": {"bsonType": "array"}}}},
}

INDEXES = {
    "documents": [([("source.source_key", 1), ("source_record_id", 1)], dict(unique=True)),
                  ([("actor.actor_id", 1), ("timestamp.published_at", 1)], {}),
                  ([("daily.boundary_utc", 1)], {}), ([("doc_type", 1), ("period", 1)], {}),
                  ([("related_groups.story_group_id", 1)], {}),
                  ([("related_groups.exact_text_group_id", 1)], {})],
    "documents_holdout_2025": [([("source.source_key", 1), ("source_record_id", 1)], dict(unique=True))],
    "document_targets": [([("document_id", 1), ("target_type", 1), ("target_id", 1)], dict(unique=True))],
    "annotations": [([("document_id", 1), ("task", 1)], {}),
                    ([("method_id", 1), ("method_version", 1), ("label", 1)], {})],
    "events": [([("document_ids", 1)], {})],
    "news_metadata_observations": [([("document_id", 1), ("retrieved_at_utc", 1)], dict(unique=True))],
    "ingestion_runs": [([("started_at", 1)], {})],
}


def _read_dotenv():
    path = config.ROOT / ".env"
    values = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def connect(db_name: str | None = None):
    from pymongo import MongoClient
    env = _read_dotenv()
    uri = os.environ.get("MONGODB_URI") or env.get("MONGODB_URI") or DEFAULT_URI
    name = db_name or os.environ.get("MONGODB_DB") or env.get("MONGODB_DB") or DEFAULT_DB
    client = MongoClient(uri, serverSelectionTimeoutMS=5000, tz_aware=True)
    client.admin.command("ping")
    return client, client[name]


def _jsonl(path: Path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def _parse_dt(s):
    return None if s is None else datetime.fromisoformat(s.replace("Z", "+00:00"))


def prepare_document(d: dict) -> dict:
    d = dict(d)
    ts = dict(d["timestamp"])
    ts["published_at"] = _parse_dt(ts.get("published_at_utc"))  # BSON date for queries
    d["timestamp"] = ts
    return d


def content_hash(obj: dict) -> str:
    clean = {k: v for k, v in obj.items() if k not in ("_id", "content_sha1")}
    return hashlib.sha1(json.dumps(clean, sort_keys=True, ensure_ascii=False,
                                   default=str).encode()).hexdigest()


def ensure_collections(db):
    existing = set(db.list_collection_names())
    created = []
    for name in COLLECTIONS:
        if name not in existing:
            opts = {}
            if name in VALIDATORS:
                opts = dict(validator=VALIDATORS[name], validationLevel="strict",
                            validationAction="error")
            db.create_collection(name, **opts)
            created.append(name)
        for keys, kw in INDEXES.get(name, []):
            db[name].create_index(keys, **kw)
    return created


def upsert_all(coll, docs, run_id, insert_only=False):
    """Upsert by _id. insert_only=True never changes an existing record."""
    from pymongo import UpdateOne
    stats = dict(input=0, inserted=0, modified=0, unchanged=0, conflicts=[])
    batch = []

    def flush():
        if not batch:
            return
        res = coll.bulk_write([op for op, _ in batch], ordered=False)
        stats["inserted"] += res.upserted_count
        stats["modified"] += res.modified_count
        stats["unchanged"] += len(batch) - res.upserted_count - res.modified_count
        if insert_only:
            # Existing annotations are kept; check that they match what we would write.
            ids = [doc["_id"] for _, doc in batch]
            stored = {x["_id"]: x.get("content_sha1") for x in
                      coll.find({"_id": {"$in": ids}}, {"content_sha1": 1})}
            for _, doc in batch:
                if stored.get(doc["_id"]) != doc["content_sha1"]:
                    stats["conflicts"].append(doc["_id"])
        batch.clear()

    for d in docs:
        d = dict(d)
        d["content_sha1"] = content_hash(d)
        stats["input"] += 1
        body = {k: v for k, v in d.items() if k != "_id"}
        if insert_only:
            op = UpdateOne({"_id": d["_id"]}, {"$setOnInsert": dict(body, first_ingestion_run_id=run_id)},
                           upsert=True)
        else:
            op = UpdateOne({"_id": d["_id"]}, {"$set": body,
                                              "$setOnInsert": {"first_ingestion_run_id": run_id}},
                           upsert=True)
        batch.append((op, d))
        if len(batch) >= BATCH:
            flush()
    flush()
    stats["conflict_count"] = len(stats["conflicts"])
    stats["conflicts"] = stats["conflicts"][:50]
    return stats


def manifest_records():
    m = json.loads((config.MANIFESTS / "source_manifest.json").read_text())
    for e in m["sources"] + [m["news_pilot"]]:
        yield dict(e, _id=f"{e['source_key']}:{e['sha256']}")


def news_metadata_records():
    base = config.PROCESSED_TEXT / "news_metadata"
    runs = sorted(p for p in base.glob("*/news_page_metadata.csv")) if base.exists() else []
    for path in runs:
        run_id = path.parent.name
        with path.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                rec = {k: (None if v == "" else v) for k, v in r.items()}
                for k in ("fetch_ok", "redirected", "headline_matches_pilot",
                          "pilot_date_matches_stated_offset_date", "pilot_date_matches_utc_date",
                          "meta_vs_jsonld_published_agree"):
                    if rec.get(k) is not None:
                        rec[k] = rec[k] == "True"
                rec.update(_id=f"newsmeta:{rec['article_id']}:{run_id}", metadata_run_id=run_id,
                           retrieved_at=_parse_dt(rec["retrieved_at_utc"]),
                           page_published_at=_parse_dt(rec.get("page_published_utc")),
                           page_modified_at=_parse_dt(rec.get("page_modified_utc")),
                           origin="retrieved_from_current_page")
                yield rec


def load(version: str = config.PROCESSING_VERSION, db_name: str | None = None) -> dict:
    out = config.output_dir(version)
    info = json.loads((out / "build_info.json").read_text())
    client, db = connect(db_name)
    run_id = "ingest:" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run = dict(_id=run_id, run_id=run_id, started_at=datetime.now(timezone.utc),
               processing_version=version, input_build_info=info, status="running",
               collections={}, failures=[])
    db.ingestion_runs.insert_one(run)
    try:
        run["created_collections"] = ensure_collections(db)
        plan = [
            ("source_manifests", manifest_records(), False),
            ("documents", (prepare_document(d) for d in _jsonl(out / "documents_development.jsonl")), False),
            ("documents_holdout_2025", (prepare_document(d) for d in _jsonl(out / "documents_holdout_2025.jsonl")), False),
            ("document_targets", _jsonl(out / "document_targets.jsonl"), False),
            ("annotations", _jsonl(out / "annotations.jsonl"), True),
            ("annotations", _jsonl(out / "annotations_model.jsonl")
             if (out / "annotations_model.jsonl").exists() else iter(()), True),
            ("news_metadata_observations", news_metadata_records(), False),
        ]
        for name, docs, insert_only in plan:
            stats = upsert_all(db[name], docs, run_id, insert_only=insert_only)
            stats["count_after"] = db[name].count_documents({})
            key = name if name not in run["collections"] else name + "_model_sentiment"
            run["collections"][key] = stats
            print(f"{name}: {stats['input']} input, {stats['inserted']} inserted, "
                  f"{stats['modified']} modified, {stats['unchanged']} unchanged, "
                  f"{stats['conflict_count']} conflicts, {stats['count_after']} in collection")
        run["status"] = "completed"
    except Exception as exc:
        run["status"] = "failed"
        run["failures"].append(dict(error=f"{type(exc).__name__}: {exc}",
                                    traceback=traceback.format_exc()[-4000:]))
        print("LOAD FAILED:", exc)
    finally:
        run["finished_at"] = datetime.now(timezone.utc)
        db.ingestion_runs.replace_one({"_id": run_id}, run)
        client.close()
    return run


def verify(version: str = config.PROCESSING_VERSION, db_name: str | None = None) -> dict:
    """Reconcile raw-archive, processed-file and database counts."""
    out = config.output_dir(version)
    info = json.loads((out / "build_info.json").read_text())
    manifest = json.loads((config.MANIFESTS / "source_manifest.json").read_text())
    client, db = connect(db_name)
    checks = []

    def check(name, expected, actual):
        checks.append(dict(check=name, expected=expected, actual=actual, ok=expected == actual))

    c = info["counts"]
    for s in manifest["sources"]:
        key = s["source_key"]
        check(f"raw {key} development records -> processed",
              s["records_by_period"].get("development", 0), c["documents_development_by_source"].get(key, 0))
        added = (c.get("archive_version_merge") or {}).get("added_from_newer_version", 0) \
            if key == "trump_truthsocial" else 0
        check(f"raw {key} 2025 records (+{added} only in approved newer version) -> processed holdout",
              s["records_by_period"].get("holdout_2025", 0) + added,
              c["documents_holdout_2025_by_source"].get(key, 0))
        check(f"processed {key} development -> MongoDB documents",
              c["documents_development_by_source"].get(key, 0),
              db.documents.count_documents({"source.source_key": key}))
        check(f"processed {key} 2025 -> MongoDB holdout",
              c["documents_holdout_2025_by_source"].get(key, 0),
              db.documents_holdout_2025.count_documents({"source.source_key": key}))
    for key in [k for k in c["documents_development_by_source"] if k.startswith("news_") and k != "news_pilot"]:
        check(f"processed {key} development -> MongoDB documents",
              c["documents_development_by_source"][key], db.documents.count_documents({"source.source_key": key}))
    for key in [k for k in c["documents_holdout_2025_by_source"] if k.startswith("news_")]:
        check(f"processed {key} 2025 -> MongoDB holdout",
              c["documents_holdout_2025_by_source"][key],
              db.documents_holdout_2025.count_documents({"source.source_key": key}))
    check("processed document_targets -> MongoDB", c["document_targets"], db.document_targets.count_documents({}))
    if (out / "annotations_model.jsonl").exists():
        model_anns = list(_jsonl(out / "annotations_model.jsonl"))
        ids = [a["_id"] for a in model_anns]
        check("model sentiment/polarity annotations (this build) -> MongoDB", len(ids),
              db.annotations.count_documents({"_id": {"$in": ids}}))
        allowed = {"positive", "negative", "neutral", "unclear", "not_processed_no_text"}
        check("model annotations with a label outside the allowed set", 0,
              sum(a["label"] not in allowed for a in model_anns))
        tg = {(t["document_id"], t["target_id"]) for t in _jsonl(out / "document_targets.jsonl")}
        check("company-sentiment annotations without a matching document-target link", 0,
              sum(a["method_id"] == "headline_classifier" and (a["document_id"], a["target_id"]) not in tg
                  for a in model_anns))
        check("VADER annotations claiming a specific target", 0,
              sum(a["method_id"] == "vader_overall_polarity" and a["target_id"] != "none_overall_text"
                  for a in model_anns))
    check("news pilot unique articles -> MongoDB documents",
          manifest["news_pilot"]["unique_articles"],
          db.documents.count_documents({"source.source_key": "news_pilot"}))
    check("news pilot observations -> MongoDB document_targets",
          manifest["news_pilot"]["records_total"],
          db.document_targets.count_documents({"_id": {"$regex": "^tgt:[AG]-"}}))
    for mv, n in c["annotations_by_method_version"].items():
        method, mversion = mv.split("|", 1)
        check(f"annotations {method} {mversion}", n,
              db.annotations.count_documents({"method_id": method, "method_version": mversion}))
    check("documents with another processing_version", 0,
          db.documents.count_documents({"processing_version": {"$ne": version}}))
    check("v1 keyword candidates in MongoDB", 157, db.annotations.count_documents(
        {"method_id": "keyword_screen", "method_version": "1.0", "label": "keyword_candidate"}))
    check("v1 nonmatch audit sample in MongoDB", 80, db.annotations.count_documents(
        {"method_id": "keyword_screen", "samples": "v1_nonmatch_audit"}))
    check("events created", 0, db.events.count_documents({}))
    meta_rows = sum(1 for _ in news_metadata_records())
    check("news page-metadata rows -> MongoDB", meta_rows,
          db.news_metadata_observations.count_documents({}))
    check("annotations whose stored content differs from processed file", 0,
          sum(1 for a in _jsonl(out / "annotations.jsonl")
              if db.annotations.find_one({"_id": a["_id"], "content_sha1": content_hash(a)},
                                         {"_id": 1}) is None))
    # Original text preservation: compare every stored text with the processed file.
    mismatched = 0
    stored = {d["_id"]: (d["text_original"], d["source_record"]) for d in
              db.documents.find({}, {"text_original": 1, "source_record": 1})}
    for d in _jsonl(out / "documents_development.jsonl"):
        if stored.get(d["_id"]) != (d["text_original"], d["source_record"]):
            mismatched += 1
    check("documents whose original text/record differs from processed file", 0, mismatched)
    idx = db.documents.index_information()
    check("unique index on (source_key, source_record_id)", True,
          any(v.get("unique") for v in idx.values()))
    last = db.ingestion_runs.find_one({"status": {"$in": ["completed", "failed"]}},
                                      sort=[("started_at", -1)])
    check("latest ingestion run status", "completed", last and last["status"])
    per_collection = []
    for name in sorted(db.list_collection_names()):
        per_collection.append(dict(collection=name, records=db[name].count_documents({}),
                                   what_a_record_is=COLLECTIONS.get(name, "")))
    unique_posts = db.documents.count_documents({"doc_type": "social_post"}) + \
        db.documents_holdout_2025.count_documents({"doc_type": "social_post"})
    client.close()
    report = dict(per_collection=per_collection, unique_social_posts_dev_plus_2025=unique_posts,
                  verified_at_utc=datetime.now(timezone.utc).isoformat(), database=db.name,
                  processing_version=version, checks=checks,
                  all_ok=all(x["ok"] for x in checks))
    (out / "mongo_reconciliation.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    return report


def main_load(argv=None):
    run = load()
    if run["status"] != "completed":
        raise SystemExit(1)


def main_verify(argv=None):
    report = verify()
    for x in report["checks"]:
        print(("OK  " if x["ok"] else "FAIL"), x["check"], "expected", x["expected"], "actual", x["actual"])
    print("ALL CHECKS PASSED" if report["all_ok"] else "SOME CHECKS FAILED")
    if not report["all_ok"]:
        raise SystemExit(1)
