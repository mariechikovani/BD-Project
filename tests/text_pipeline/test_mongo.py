"""Idempotent loading and annotation history against a throwaway test database.

Uses a uniquely named database created and removed by this test only.
Skipped automatically when no local MongoDB is running.
"""
import uuid

import pytest

pymongo = pytest.importorskip("pymongo")
from text_pipeline import mongo_store  # noqa: E402


@pytest.fixture
def db():
    client = pymongo.MongoClient("mongodb://127.0.0.1:27017", serverSelectionTimeoutMS=1500)
    try:
        client.admin.command("ping")
    except Exception:
        pytest.skip("local MongoDB not running")
    name = f"bd_text_unittest_{uuid.uuid4().hex[:8]}"
    yield client[name]
    client.drop_database(name)  # only the database this test created
    client.close()


def synthetic_docs(n=5):
    return [dict(_id=f"x:{i}", document_id=f"x:{i}", text_original=f"synthetic {i}") for i in range(n)]


def test_rerun_inserts_nothing_new(db):
    s1 = mongo_store.upsert_all(db.docs, synthetic_docs(), "run1")
    s2 = mongo_store.upsert_all(db.docs, synthetic_docs(), "run2")
    assert (s1["inserted"], s2["inserted"], s2["modified"], s2["unchanged"]) == (5, 0, 0, 5)
    assert db.docs.count_documents({}) == 5
    assert db.docs.find_one({"_id": "x:0"})["first_ingestion_run_id"] == "run1"


def test_changed_document_is_updated_not_duplicated(db):
    mongo_store.upsert_all(db.docs, synthetic_docs(), "run1")
    changed = synthetic_docs()
    changed[0]["text_original"] = "synthetic changed"
    s = mongo_store.upsert_all(db.docs, changed, "run2")
    assert s["modified"] == 1 and db.docs.count_documents({}) == 5


def test_annotations_are_never_overwritten(db):
    ann = [dict(_id="ann:1", label="positive")]
    mongo_store.upsert_all(db.ann, ann, "run1", insert_only=True)
    s = mongo_store.upsert_all(db.ann, [dict(_id="ann:1", label="negative")], "run2", insert_only=True)
    assert db.ann.find_one({"_id": "ann:1"})["label"] == "positive"
    assert s["conflict_count"] == 1


def test_fingerprint_detects_difference(db):
    from text_pipeline.mongo_backup import collection_fingerprint
    mongo_store.upsert_all(db.a, synthetic_docs(), "r")
    mongo_store.upsert_all(db.b, synthetic_docs(), "r")
    assert collection_fingerprint(db.a) == collection_fingerprint(db.b)
    db.b.update_one({"_id": "x:1"}, {"$set": {"text_original": "edited"}})
    assert collection_fingerprint(db.a) != collection_fingerprint(db.b)
