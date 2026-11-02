"""MongoDB load/verify, exports and validation sample for text-expansion-1.0.

    python src/run_text_pipeline.py expansion-out mongo-load
    python src/run_text_pipeline.py expansion-out mongo-verify
    python src/run_text_pipeline.py expansion-out exports
    python src/run_text_pipeline.py expansion-out validation-sample

Daily features: boundary t (00:00 UTC) counts eligible documents published in
[t - 1 day, t). Only precise UTC timestamps get a boundary; date-only records
are exported separately. Sentiment comes from automated provisional labels.
"""
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from . import config
from .expansion_documents import EXP_VERSION, SOURCES
from .mongo_store import connect, upsert_all, ensure_collections

EXP = config.PROCESSED_TEXT / EXP_VERSION
EXPORTS = EXP / "exports"
STATEMENT = ("Automated provisional sentiment (local model); not independently validated against human labels; "
             "pipeline checks show processing consistency, not semantic accuracy; any financial findings are exploratory.")
COLL = {"documents_development.jsonl": "expansion_documents",
        "documents_holdout_2025.jsonl": "expansion_documents_holdout_2025"}


def _jsonl(path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def _prep(d):
    d = dict(d)
    ts = dict(d["timestamp"])
    p = ts.get("published_at_utc")
    ts["published_at"] = datetime.fromisoformat(p.replace("Z", "+00:00")) if p else None
    d["timestamp"] = ts
    return d


def mongo_load():
    client, db = connect()
    run_id = "ingest-expansion:" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run = dict(_id=run_id, run_id=run_id, started_at=datetime.now(timezone.utc), processing_version=EXP_VERSION,
               status="running", collections={})
    db.ingestion_runs.insert_one(run)
    ensure_collections(db)
    try:
        for fname, coll in COLL.items():
            db[coll].create_index([("source.source_key", 1), ("source_record_id", 1)], unique=True)
            db[coll].create_index([("daily.boundary_utc", 1)])
            db[coll].create_index([("actor.actor_type", 1), ("channel", 1)])
            st = upsert_all(db[coll], (_prep(d) for d in _jsonl(EXP / fname)), run_id)
            st["count_after"] = db[coll].count_documents({})
            run["collections"][coll] = st
            print(coll, {k: v for k, v in st.items() if k != "conflicts"})
        ann = EXP / "annotations_sentiment_local.jsonl"
        if ann.exists():
            # Insert-only history: load only completed labels, so a placeholder can never
            # block the real label later. Unprocessed/failed pairs stay in the file and exports.
            st = upsert_all(db.annotations, (a for a in _jsonl(ann) if a["status"] == "ok"), run_id, insert_only=True)
            run["collections"]["annotations_expansion"] = st
            print("annotations", {k: v for k, v in st.items() if k != "conflicts"})
        run["status"] = "completed"
    except Exception as exc:
        run.update(status="failed", failure=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        run["finished_at"] = datetime.now(timezone.utc)
        db.ingestion_runs.replace_one({"_id": run_id}, run)
        client.close()


def mongo_verify():
    client, db = connect()
    checks = []

    def check(name, exp, act):
        checks.append(dict(check=name, expected=exp, actual=act, ok=exp == act))

    for fname, coll in COLL.items():
        rows = list(_jsonl(EXP / fname))
        by = Counter(d["source"]["source_key"] for d in rows)
        for k, n in sorted(by.items()):
            check(f"{coll}: {k}", n, db[coll].count_documents({"source.source_key": k}))
        check(f"{coll}: total", len(rows), db[coll].count_documents({}))
        stored = {d["_id"]: d.get("title") for d in db[coll].find({}, {"title": 1})}
        check(f"{coll}: titles identical to processed file", 0, sum(stored.get(d["_id"]) != d["title"] for d in rows))
        check(f"{coll}: documents with another processing_version", 0,
              db[coll].count_documents({"processing_version": {"$ne": EXP_VERSION}}))
    ann = EXP / "annotations_sentiment_local.jsonl"
    if ann.exists():
        ids = [a["_id"] for a in _jsonl(ann) if a["status"] == "ok"]
        check("completed expansion sentiment annotations -> MongoDB", len(ids),
              db.annotations.count_documents({"_id": {"$in": ids}}))
        bad = sum(a["label"] not in (None, "positive", "negative", "neutral", "unclear") for a in _jsonl(ann))
        check("annotations with label outside allowed set", 0, bad)
        docs = {d["document_id"] for f in COLL for d in _jsonl(EXP / f)}
        soc = {d["document_id"] for d in _jsonl(config.output_dir("text-pipeline-1.1.0") / "documents_development.jsonl")}
        check("annotations pointing to unknown documents", 0,
              sum(a["document_id"] not in docs and a["document_id"] not in soc for a in _jsonl(ann)))
        hold_ids = {d["document_id"] for d in _jsonl(EXP / "documents_holdout_2025.jsonl")}
        check("annotations on 2025 documents (must be 0 before method freeze)", 0,
              sum(a["document_id"] in hold_ids for a in _jsonl(ann)))
        sup = [a["supersedes_annotation_id"] for a in _jsonl(ann) if a.get("supersedes_annotation_id")]
        check("superseded earlier labels kept as history in MongoDB", len(sup),
              db.annotations.count_documents({"_id": {"$in": sup}}))
    client.close()
    rep = dict(checks=checks, all_ok=all(c["ok"] for c in checks), verified_at_utc=datetime.now(timezone.utc).isoformat())
    (EXP / "mongo_reconciliation.json").write_text(json.dumps(rep, indent=2, default=str) + "\n")
    for c in checks:
        print("OK  " if c["ok"] else "FAIL", c["check"], c["expected"], c["actual"])
    return rep


def _boundaries(start=date(2023, 1, 2), end=date(2025, 1, 1)):
    t = start
    while t <= end:
        yield t.isoformat()
        t += timedelta(days=1)


def _modelling_period(b):
    return "development" if b < "2025-01-01" else "holdout_2025_exclude_from_development_modelling"


def exports():
    EXPORTS.mkdir(parents=True, exist_ok=True)
    docs = list(_jsonl(EXP / "documents_development.jsonl"))
    ann = {}
    p = EXP / "annotations_sentiment_local.jsonl"
    if p.exists():
        for a in _jsonl(p):
            ann[(a["document_id"], a["target_id"])] = a
    # 1. record-level provenance export (no body text)
    rows = []
    for d in docs:
        for tg in (d["sentiment_targets"] or [None]):
            a = ann.get((d["document_id"], tg)) if tg else None
            rows.append(dict(
                document_id=d["document_id"], source_key=d["source"]["source_key"], channel=d["channel"],
                actor=d["actor"]["name"], actor_type=d["actor"]["actor_type"], doc_type=d["doc_type"],
                url=d["source_url"], title=d["title"], language=d["language"], content_type=d["content_type"],
                published_at_utc=d["timestamp"]["published_at_utc"], published_date=d["timestamp"]["published_date"],
                timestamp_precision=d["timestamp"]["precision"], modified_at_utc=d["timestamp"]["modified_at_utc"],
                retrieved_at_utc=d["timestamp"]["retrieved_at_utc"], daily_boundary_utc=d["daily"]["boundary_utc"],
                modelling_period=_modelling_period(d["daily"]["boundary_utc"]) if d["daily"]["boundary_utc"] else None,
                eligible=d["eligibility"]["eligible"], ineligible_reasons=";".join(d["eligibility"]["reasons"]),
                all_targets=";".join(d["targets"]), target_basis=d["target_basis"],
                sentiment_target=tg, sentiment_label=a["label"] if a else None,
                sentiment_status=(a["status"] if a else ("no_sentiment_target" if not tg else "not_processed")),
                sentiment_method=a["method_version"] if a else None,
                event_group_id=d["related_groups"]["event_group_id"],
                event_group_certainty=d["related_groups"].get("event_group_certainty"),
                duplicate_of=d["related_groups"]["duplicate_of"], raw_sha256=d["source"]["raw_sha256"],
                rules_version=d["eligibility"]["rules_version"], processing_version=d["processing_version"],
                validation_status=STATEMENT))
    _write(EXPORTS / "expansion_document_target_records.csv", rows)
    # 2. daily features (precise timestamps only), by channel x actor_type x target x content group
    grp = lambda d: ("official" if d["channel"] != "news" else
                     "news_price_commentary" if d["content_type"] == "market_price_commentary" else "news_other")
    cells = defaultdict(Counter)
    keys = set()
    for d in docs:
        if not d["eligibility"]["eligible"] or not d["daily"]["boundary_utc"] or d["related_groups"]["duplicate_of"]:
            continue
        for tg in d["sentiment_targets"]:
            k = (d["daily"]["boundary_utc"], d["channel"], d["actor"]["actor_type"], tg, grp(d))
            keys.add(k[1:])
            c = cells[k]
            c["n_documents"] += 1
            a = ann.get((d["document_id"], tg))
            st = a["status"] if a else "not_processed"
            if st == "ok":
                c[f"n_{a['label']}"] += 1
                c["n_scored"] += 1
            else:
                c[f"n_{st}"] += 1
            cells[k + ("_events",)][d["related_groups"]["event_group_id"] or d["document_id"]] += 1
    out = []
    for b in _boundaries():
        for (ch, at, tg, g) in sorted(keys):
            c = cells.get((b, ch, at, tg, g), Counter())
            ev = cells.get((b, ch, at, tg, g, "_events"), Counter())
            n = c["n_scored"]
            out.append(dict(
                boundary_utc=b, modelling_period=_modelling_period(b), channel=ch, actor_type=at, target=tg,
                content_group=g, coverage_status=("eligible_content_observed" if c["n_documents"] else
                                                  "no_eligible_content_observed_in_collection"),
                n_documents=c["n_documents"], n_distinct_events=len(ev),
                sentiment_denominator_scored=n, n_positive=c["n_positive"], n_negative=c["n_negative"],
                n_neutral=c["n_neutral"], n_unclear=c["n_unclear"], n_not_processed=c["n_not_processed"],
                n_failed_processing=c["n_failed_processing"],
                share_positive=round(c["n_positive"] / n, 4) if n else None,
                share_negative=round(c["n_negative"] / n, 4) if n else None,
                net_tone=round((c["n_positive"] - c["n_negative"]) / n, 4) if n else None,
                annotation_status=("no_documents" if not c["n_documents"] else
                                   "complete" if n == c["n_documents"] else "partial"),
                timestamp_basis="publisher/API timestamp (current record); historical wording unverified",
                validation_status=STATEMENT))
    _write(EXPORTS / "daily_text_features_expansion.csv", out)
    # 3. date-only records (excluded from precise daily features)
    _write(EXPORTS / "date_only_documents.csv",
           [r for r in rows if r["timestamp_precision"] != "second" and r["eligible"]] or
           [dict(note="none")])
    # 4. coverage by month, source, actor type, target, with annotation completion
    cov = Counter()
    for r in rows:
        if r["eligible"]:
            cov[((r["published_date"] or "unknown")[:7], r["source_key"], r["actor_type"], r["sentiment_target"],
                 r["sentiment_status"])] += 1
    _write(EXPORTS / "coverage_by_month_source_actor_target.csv",
           [dict(month=k[0], source_key=k[1], actor_type=k[2], sentiment_target=k[3], sentiment_status=k[4],
                 document_target_rows=n) for k, n in sorted(cov.items(), key=lambda kv: [str(x) for x in kv[0]])])
    summary = dict(records=len(rows), daily_rows=len(out),
                   daily_cells=len(keys), statement=STATEMENT,
                   eligible_docs=sum(d["eligibility"]["eligible"] for d in docs),
                   annotation_status=dict(Counter(r["sentiment_status"] for r in rows if r["eligible"])))
    (EXPORTS / "export_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


def validation_sample(n_per_stratum=25, seed=20261103):
    """Reproducible sample for LATER human validation (2023-2024 only).
    Strata: content group x target. Whole event groups go to the same split."""
    docs = [d for d in _jsonl(EXP / "documents_development.jsonl") if d["eligibility"]["eligible"] and d["sentiment_targets"]]
    rng = random.Random(seed)
    strata = defaultdict(list)
    for d in docs:
        g = "official" if d["channel"] != "news" else ("price" if d["content_type"] == "market_price_commentary" else "news")
        for tg in d["sentiment_targets"]:
            strata[(g, tg)].append(d)
    rows = []
    for key in sorted(strata):
        pool = sorted(strata[key], key=lambda d: d["document_id"])
        n = min(n_per_stratum, len(pool))
        for d in rng.sample(pool, n):
            grp = d["related_groups"]["event_group_id"] or d["document_id"]
            h = int(hashlib.sha256(f"{seed}:{grp}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
            rows.append(dict(item_id=f"V{len(rows) + 1:04d}", document_id=d["document_id"], stratum=f"{key[0]}|{key[1]}",
                             N_h=len(pool), n_h=n, weight=round(len(pool) / n, 3), event_group=grp,
                             split="development" if h < 0.3 else "evaluation", target=key[1],
                             channel=d["channel"], actor=d["actor"]["name"], date=d["timestamp"]["published_date"],
                             headline=d["title"], lede=d.get("lede") or "",
                             H_relevant="", H_target_correct="", H_sentiment="", H_rater=""))
    out = config.ROOT / "data/review/expansion_validation_v1"
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "validation_items_HIDE_MODEL_LABELS.csv", rows)
    (out / "README.md").write_text(
        "# Expansion validation sample (for later human review)\n\n"
        f"Seed {seed}; {n_per_stratum} per stratum (content group x target); weights = N_h/n_h. "
        "Model labels are deliberately NOT included. Related documents share an event group and the same split "
        "(30% development / 70% evaluation). Two independent raters per item; keep original ratings; adjudicate "
        "separately. 2023-2024 only.\n")
    print(f"validation sample: {len(rows)} items in {out}")


def _write(path, rows):
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)


def social_target_exports():
    """Local-model target sentiment for Musk/Trump crypto posts (own text vs pure repost kept apart)."""
    soc = {d["document_id"]: d for d in _jsonl(config.output_dir("text-pipeline-1.1.0") / "documents_development.jsonl")
           if d["doc_type"] == "social_post"}
    rows = []
    for a in _jsonl(EXP / "annotations_sentiment_local.jsonl"):
        d = soc.get(a["document_id"])
        if not d:
            continue
        rows.append(dict(document_id=a["document_id"], actor=d["actor"]["name"], channel="social_platform",
                         actor_type="individual", published_at_utc=d["timestamp"]["published_at_utc"],
                         daily_boundary_utc=d["daily"]["boundary_utc"],
                         modelling_period=_modelling_period(d["daily"]["boundary_utc"]),
                         authorship=d["relationship"].get("authorship"),
                         text_attribution=("reposted_text_of_another_account"
                                           if d["relationship"].get("authorship") == "repost_of_other_account"
                                           else "actor_own_or_comment_text"),
                         target=a["target_id"], sentiment_label=a["label"], status=a["status"],
                         method_version=a["method_version"], text=d["text_clean"], validation_status=STATEMENT))
    _write(EXPORTS / "social_target_sentiment_local.csv", rows)
    print("social target rows:", len(rows), Counter((r["text_attribution"], r["target"], r["sentiment_label"]) for r in rows))


def main(argv=None):
    cmd = (argv or ["exports"])[0]
    dict(**{"mongo-load": mongo_load, "mongo-verify": mongo_verify, "exports": exports,
            "validation-sample": validation_sample, "social": social_target_exports})[cmd]()
