"""Sentiment handover: flat CSV tables of the text/sentiment results for the
integration teammate (who designs the relational database).

    python src/run_text_pipeline.py handover-export

Writes data/output/handover/: one CSV per table, the data dictionary and a ZIP
to share. No database schema is imposed.
Keys: document_id (text), target, boundary_utc (date). Join to market data on
boundary_utc = the daily prediction date (00:00 UTC); text counted for boundary t
was published in [t - 1 day, t). Use only rows with modelling_period = 'development'
for model development; 2025 rows are the reserved holdout.
"""
import csv
import json
import shutil
import zipfile

from . import config

OUT = config.ROOT / "data/output/handover"
V11 = config.PROCESSED_TEXT / "text-pipeline-1.1.0"
EXP = config.PROCESSED_TEXT / "text-expansion-1.0"



def _jsonl(p):
    with p.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def _write(name, rows, fields):
    with (OUT / name).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader(); w.writerows(rows)
    return len(rows)


def _mp(b):
    if not b:
        return None
    return "development" if b < "2025-01-01" else "holdout_2025_exclude_from_development_modelling"


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    docs, targets = [], []
    for f in (V11 / "documents_development.jsonl", V11 / "documents_holdout_2025.jsonl",
              EXP / "documents_development.jsonl", EXP / "documents_holdout_2025.jsonl"):
        for d in _jsonl(f):
            el = d.get("eligibility", {}).get("eligible")
            docs.append(dict(
                document_id=d["document_id"], period=d["period"], source_key=d["source"]["source_key"],
                channel=d.get("channel") or ("social_platform" if d["doc_type"] == "social_post" else "news"),
                actor_id=d["actor"]["actor_id"], actor_name=d["actor"]["name"],
                actor_type=d["actor"].get("actor_type") or ("individual" if d["doc_type"] == "social_post" else "publisher"),
                doc_type=d["doc_type"], content_type=d.get("content_type"), language=d.get("language", "en"),
                published_at_utc=d["timestamp"].get("published_at_utc"), published_date=d["timestamp"].get("published_date"),
                timestamp_precision=d["timestamp"].get("precision"), daily_boundary_utc=d["daily"].get("boundary_utc"),
                modelling_period=_mp(d["daily"].get("boundary_utc")), url=d.get("source_url"),
                title=d.get("title"), eligible=el, authorship=d["relationship"].get("authorship"),
                post_type=d["relationship"].get("post_type"),
                event_group_id=d.get("related_groups", {}).get("event_group_id"),
                duplicate_of=d.get("related_groups", {}).get("duplicate_of")))
            for t in d.get("targets", []):
                targets.append(dict(document_id=d["document_id"], target=t, target_basis=d.get("target_basis"),
                                    sentiment_in_scope=t in d.get("sentiment_targets", [])))
    for t in _jsonl(V11 / "document_targets.jsonl"):
        targets.append(dict(document_id=t["document_id"], target=t["target_id"], target_basis=t["basis"],
                            sentiment_in_scope=t["target_id"] in ("AAPL", "MSFT", "NVDA")))
    seen, uniq = set(), []
    for t in targets:
        k = (t["document_id"], t["target"])
        if k not in seen:
            seen.add(k); uniq.append(t)
    ann = []
    for f, flt in ((EXP / "annotations_sentiment_local.jsonl", lambda a: True),
                   (V11 / "annotations_model.jsonl", lambda a: a["method_id"] == "headline_classifier"),
                   (V11 / "annotations.jsonl", lambda a: a["method_id"] == "news_pilot_bulk_approval")):
        for a in _jsonl(f):
            if flt(a):
                ann.append(dict(annotation_id=a["_id"], document_id=a["document_id"], target=a["target_id"],
                                method_id=a["method_id"], method_version=a["method_version"], origin=a["origin"],
                                label=a.get("label"), status=a.get("status", "ok"), review_status=a["review_status"],
                                annotated_at=a.get("annotated_at")))
    counts = dict(
        text_documents=_write("text_documents.csv", docs, list(docs[0])),
        text_document_targets=_write("text_document_targets.csv", uniq, list(uniq[0])),
        text_sentiment_annotations=_write("text_sentiment_annotations.csv", ann, list(ann[0])))
    shutil.copy(EXP / "exports/daily_text_features_expansion.csv", OUT / "text_daily_features.csv")
    social = list(csv.DictReader((V11 / "exports/daily_social_crypto_features.csv").open(encoding="utf-8")))
    counts["text_daily_social"] = _write("text_daily_social.csv", social,
                                         ["boundary_utc", "modelling_period", "actor_id", "coverage_status",
                                          "n_posts_in_archive", "n_explicit_crypto_posts",
                                          "n_explicit_own_or_comment_text", "n_explicit_pure_repost"])
    counts["text_daily_features"] = sum(1 for _ in open(OUT / "text_daily_features.csv")) - 1
    shutil.copy(config.ROOT / "docs/text/data_dictionary.csv", OUT / "data_dictionary.csv")
    with zipfile.ZipFile(OUT / "sentiment_handover.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(OUT.glob("*.csv")):
            z.write(p, p.name)
    (OUT / "counts.json").write_text(json.dumps(counts, indent=2) + "\n")
    return counts


def main(argv=None):
    print(json.dumps(build(), indent=2))
