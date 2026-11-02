"""Run the local label-scoring annotator over eligible 2023-2024 records, in
resumable batches, and write versioned document-target annotations.

    python src/run_text_pipeline.py llm-local run [--limit N] [--priority-max P]
    python src/run_text_pipeline.py llm-local write      # annotations from cache (any time)
    python src/run_text_pipeline.py llm-local plan       # counts and time estimate only

Priority 0: official sources and social posts; 1: news (non-price); 2: price commentary.
2025 is never annotated here (method not frozen for the holdout).
"""
import json
import sys
from collections import Counter
from datetime import datetime, timezone

from . import config, expansion_rules as R, llm_local
from .expansion_documents import EXP_VERSION

EXP = config.PROCESSED_TEXT / EXP_VERSION
SOCIAL = config.output_dir("text-pipeline-1.1.0")
SEC_PER_SCORE = 2.2          # measured median on this Mac (2026-11-01)


def _jsonl(path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def records():
    recs = []
    for d in _jsonl(EXP / "documents_development.jsonl"):
        if not d["eligibility"]["eligible"] or not d["sentiment_targets"]:
            continue
        pr = 0 if d["channel"] != "news" else (2 if d["content_type"] == "market_price_commentary" else 1)
        recs.append(dict(document_id=d["document_id"], channel=d["channel"], actor=d["actor"]["name"],
                         actor_type=d["actor"]["actor_type"], date=d["timestamp"]["published_date"],
                         headline=d["title"], text=d.get("lede") or "", targets=d["sentiment_targets"],
                         priority=pr, population=d["source"]["source_key"]))
    routes = {a["document_id"]: a for a in _jsonl(SOCIAL / "annotations.jsonl")
              if a["method_id"] == "crypto_relevance_routing" and a["method_version"] == "2.1"}
    for d in _jsonl(SOCIAL / "documents_development.jsonl"):
        a = routes.get(d["document_id"])
        if not a or not a["cue_present"]:
            continue
        tg = [t for t in R.targets_for(d["text_clean"] or "") if t in ("BTC", "ETH", "crypto_general")]
        if not tg:
            continue
        rel = d["relationship"]
        recs.append(dict(document_id=d["document_id"], channel="social_platform", actor=d["actor"]["name"],
                         actor_type="individual", date=d["timestamp"]["published_date"],
                         authorship=rel.get("authorship"), text=d["text_clean"] or "", targets=tg, priority=0,
                         population=d["source"]["source_key"],
                         context_notes="repost: words are another account's" if rel.get("authorship") == "repost_of_other_account" else ""))
    recs.sort(key=lambda r: (r["priority"], r["document_id"]))
    return recs


def plan():
    recs = records()
    pairs = Counter(r["priority"] for r in recs for _ in r["targets"])
    done = _cache_keys()
    todo = sum(len(r["targets"]) for r in recs if llm_local.input_sha(llm_local.build_input(r) + "\x1f" + ",".join(r["targets"])) not in done)
    return dict(records=len(recs), document_target_pairs=sum(pairs.values()), pairs_by_priority=dict(pairs),
                pairs_remaining=todo, est_hours_remaining=round(todo * SEC_PER_SCORE / 3600, 1))


def _cache_keys():
    p = llm_local.CACHE_DIR / "cache.jsonl"
    keys = set()
    if p.exists():
        for r in _jsonl(p):
            keys.add(r["cache_key"])
    return keys


def write():
    recs = {r["document_id"]: r for r in records()}
    cache, history = {}, {}
    p = llm_local.CACHE_DIR / "cache.jsonl"
    if p.exists():
        for r in _jsonl(p):
            history.setdefault(r["document_id"], set()).add(r["input_sha256"])
            cache[r["document_id"]] = r          # latest entry wins
    out, stats = [], Counter()
    now = datetime.now(timezone.utc).isoformat()
    for doc_id, rec in recs.items():
        c = cache.get(doc_id)
        for tg in rec["targets"]:
            base = dict(document_id=doc_id, target_id=tg, task="sentiment_toward_target", origin="model",
                        method_id=llm_local.METHOD_ID, method_version=llm_local.METHOD_VERSION,
                        model=llm_local.MODEL_REPO, model_revision=llm_local.MODEL_REVISION,
                        model_licence=llm_local.MODEL_LICENCE, prompt_version=llm_local.PROMPT_VERSION,
                        rules_version=R.RULES_VERSION, population=rec["population"], channel=rec["channel"],
                        review_status="automated_provisional_not_independently_validated", independent=False)
            if not c or c.get("status", "").startswith("failed"):
                row = dict(base, label=None, status="failed_processing" if c else "not_processed",
                           error=(c or {}).get("error"), annotated_at=(c or {}).get("annotated_at_utc"))
            else:
                t = next((x for x in c["output"]["targets"] if x["target"] == tg), None)
                row = dict(base, label=t["sentiment"] if t else None, status="ok" if t else "not_processed",
                           label_logprobs_uncalibrated=t and t["label_logprobs_uncalibrated"],
                           rationale_type="rule_extracted_evidence_sentence_not_model_rationale",
                           evidence_excerpt=t and t["evidence_excerpt_rule"], input_sha256=c["input_sha256"],
                           annotated_at=c["annotated_at_utc"])
            import hashlib as _h
            base_id = "ann:" + _h.sha1(f"{doc_id}|{tg}|{llm_local.METHOD_VERSION}".encode()).hexdigest()[:16]
            if c and len(history.get(doc_id, ())) > 1:
                # Input text changed after an earlier label (e.g. HTML-decoding fix): the new
                # label gets its own ID and points to the superseded one (insert-only history).
                row["_id"] = row["annotation_id"] = "ann:" + _h.sha1(
                    f"{doc_id}|{tg}|{llm_local.METHOD_VERSION}|{c['input_sha256']}".encode()).hexdigest()[:16]
                row["supersedes_annotation_id"] = base_id
            else:
                row["_id"] = row["annotation_id"] = base_id
            out.append(row)
            stats[(rec["population"], row["status"], row["label"])] += 1
    out.sort(key=lambda r: r["_id"])
    with (EXP / "annotations_sentiment_local.jsonl").open("w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    summ = dict(written_at_utc=now, method_version=llm_local.METHOD_VERSION, annotations=len(out),
                by_status=dict(Counter(r["status"] for r in out)),
                by_label_ok=dict(Counter(r["label"] for r in out if r["status"] == "ok")),
                by_population_status_label={f"{a}|{b}|{c}": n for (a, b, c), n in sorted(stats.items(), key=str)},
                statement=("Automated provisional labels (local model, label scoring). Not independently validated; "
                           "no accuracy is claimed. Uncalibrated scores are not confidence."))
    (EXP / "annotations_sentiment_local_summary.json").write_text(json.dumps(summ, indent=2) + "\n")
    return summ


def main(argv=None):
    argv = argv or []
    cmd = argv[0] if argv else "plan"
    if cmd == "plan":
        print(json.dumps(plan(), indent=2))
    elif cmd == "run":
        lim = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else None
        pmax = int(argv[argv.index("--priority-max") + 1]) if "--priority-max" in argv else 9
        recs = [r for r in records() if r["priority"] <= pmax]
        print(json.dumps(llm_local.run(recs, limit=lim, progress_every=50), indent=2))
        print(json.dumps(write(), indent=2)[:1500])
    elif cmd == "write":
        print(json.dumps(write(), indent=2))
