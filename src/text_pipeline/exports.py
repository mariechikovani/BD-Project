"""Step 8b: provisional integration exports (pending agreement with teammate B).

Column names are a PROPOSAL. No PostgreSQL schema existed when these were
written; they must be agreed before anyone builds on them.

Files in data/processed/text/<version>/exports/:
  text_documents.csv               one row per development document (no text)
  daily_actor_text_coverage.csv    boundary x actor counts and coverage status
  company_news_observations.csv    177 company-headline observations
  samples/*.csv                    first rows of each, for review

Daily rules: boundary t is 00:00 UTC; a document counts for t when
published_at_utc is in [t - 1 day, t). Date-only documents get no boundary.
Missing sentiment and unreviewed relevance stay blank with a status column;
they are never turned into neutral or zero.
"""
import csv
import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from . import config

EXPORT_VERSION = "provisional-0.1"


def _jsonl(path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def _write(path, rows, fields=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = fields or list(rows[0])
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader(); w.writerows(rows)


def latest_news_metadata():
    base = config.PROCESSED_TEXT / "news_metadata"
    runs = sorted(base.glob("*/news_page_metadata.csv")) if base.exists() else []
    if not runs:
        return None, {}
    with runs[-1].open(encoding="utf-8", newline="") as f:
        return runs[-1].parent.name, {r["article_id"]: r for r in csv.DictReader(f)}


def build(version=config.PROCESSING_VERSION):
    out = config.output_dir(version)
    exp = out / "exports"
    manifest = json.loads((config.MANIFESTS / "source_manifest.json").read_text())
    ranges = {s["source_key"]: (s["earliest_published_utc"], s["latest_published_utc"])
              for s in manifest["sources"]}
    v1 = {a["document_id"]: a for a in _jsonl(out / "annotations.jsonl")
          if a["method_id"] == "keyword_screen"}
    accepted = {a["target_link_id"]: a for a in _jsonl(out / "annotations.jsonl")
                if a["method_id"] == "news_pilot_bulk_approval"}
    targets = list(_jsonl(out / "document_targets.jsonl"))

    doc_rows, daily = [], defaultdict(Counter)
    for d in _jsonl(out / "documents_development.jsonl"):
        a = v1.get(d["document_id"])
        f = d["quality_flags"]
        doc_rows.append(dict(
            document_id=d["document_id"], doc_type=d["doc_type"],
            source_key=d["source"]["source_key"], platform=d["source"]["platform"],
            actor_id=d["actor"]["actor_id"], source_record_id=d["source_record_id"],
            source_url=d["source_url"], published_at_utc=d["timestamp"]["published_at_utc"],
            published_date=d["timestamp"]["published_date"],
            timestamp_precision=d["timestamp"]["precision"],
            daily_boundary_utc=d["daily"]["boundary_utc"], daily_status=d["daily"]["status"],
            period=d["period"], post_type=d["relationship"]["post_type"],
            post_type_basis=d["relationship"]["basis"],
            parent_document_id=d["relationship"].get("parent_document_id"),
            media_status=d["media"]["status"], blank_text=f.get("blank_text"),
            media_only=f.get("media_only"), suspected_truncation=f.get("suspected_truncation"),
            v1_keyword_label=a["label"] if a else None,
            v1_matched_terms="; ".join(a["matched_terms"]) if a else None,
            crypto_relevance_status="not_reviewed" if d["doc_type"] == "social_post" else None,
            story_group_id=d["related_groups"]["story_group_id"],
            exact_text_group_id=d["related_groups"]["exact_text_group_id"],
            processing_version=d["processing_version"]))
        if d["doc_type"] == "social_post":
            c = daily[(d["daily"]["boundary_utc"], d["actor"]["actor_id"], d["source"]["source_key"])]
            c["n_posts"] += 1
            c["n_with_text"] += not f.get("blank_text")
            c["n_media_only"] += bool(f.get("media_only"))
            c["n_reposts_heuristic"] += d["relationship"]["post_type"] == "repost"
            c["n_replies_or_mentions_heuristic"] += d["relationship"]["post_type"] == "reply_or_mention"
            c["n_v1_keyword_candidates"] += bool(a and a["label"] == "keyword_candidate")

    # Boundaries whose whole interval lies in the development period.
    start, end = date(2023, 1, 2), date(2025, 1, 1)
    actors = {"musk_x": "elon_musk", "trump_truthsocial": "donald_trump"}
    daily_rows = []
    t = start
    while t <= end:
        lo = datetime(t.year, t.month, t.day) - timedelta(days=1)
        for key, actor in actors.items():
            c = daily[(t.isoformat(), actor, key)]
            first, last = (datetime.fromisoformat(x.replace("Z", "")) for x in ranges[key])
            covered = first <= lo and last >= lo + timedelta(days=1)
            status = ("outside_archive_date_range" if not covered else
                      "records_observed" if c["n_posts"] else "no_records_observed_in_archive")
            daily_rows.append(dict(
                boundary_utc=t.isoformat(), modelling_period=_modelling_period(t.isoformat()),
                interval_start_utc=lo.isoformat() + "Z",
                interval_end_utc_exclusive=t.isoformat() + "T00:00:00Z",
                actor_id=actor, source_key=key, coverage_status=status,
                n_posts=c["n_posts"], n_with_text=c["n_with_text"], n_media_only=c["n_media_only"],
                n_reposts_heuristic=c["n_reposts_heuristic"],
                n_replies_or_mentions_heuristic=c["n_replies_or_mentions_heuristic"],
                n_v1_keyword_candidates=c["n_v1_keyword_candidates"],
                n_crypto_relevant_confirmed=None, crypto_relevance_status="not_reviewed",
                sentiment_status="not_available", events_counted=None,
                event_dedup_status="no_events_defined",
                archive_completeness="unknown_third_party_archive",
                export_version=EXPORT_VERSION))
        t += timedelta(days=1)

    run_id, meta = latest_news_metadata()
    news_rows = []
    docs_by_id = {r["document_id"]: r for r in doc_rows if r["doc_type"] == "news_article"}
    full = {d["document_id"]: d for d in _jsonl(out / "documents_development.jsonl")
            if d["source"]["source_key"] == "news_pilot"}
    for tg in [t for t in targets if t.get("legacy_ids", {}).get("item_id")]:
        d = docs_by_id[tg["document_id"]]
        fd = full[tg["document_id"]]
        a = accepted[tg["target_link_id"]]
        m = meta.get(d["source_record_id"], {})
        news_rows.append(dict(
            observation_id=tg["legacy_ids"]["item_id"], document_id=tg["document_id"],
            ticker=tg["target_id"], category="company_news", publisher=d["actor_id"],
            source_url=d["source_url"], pilot_publication_date=d["published_date"],
            pilot_timestamp_precision="date",
            page_published_utc=m.get("page_published_utc") or None,
            page_metadata_run_id=run_id if m else None,
            page_headline_matches_pilot=m.get("headline_matches_pilot") or None,
            daily_boundary_utc=None,
            daily_status="excluded_date_only_strict_analysis",
            exploratory_boundary_utc=fd["daily"].get("exploratory_boundary_utc"),
            exploratory_status=fd["daily"].get("exploratory_status"),
            publication_time_source=(fd["timestamp"].get("page_metadata") or {}).get("publication_time_source"),
            historical_wording_verified=False,
            sentiment_label=a["label"], sentiment_label_origin=a["origin"],
            sentiment_review_status=a["review_status"],
            story_group_id=d["story_group_id"],
            population_status="pilot_sample_not_full_population",
            export_version=EXPORT_VERSION))

    _write(exp / "text_documents.csv", doc_rows)
    _write(exp / "daily_actor_text_coverage.csv", daily_rows)
    _write(exp / "company_news_observations.csv", news_rows)
    for name, rows in [("text_documents", doc_rows), ("daily_actor_text_coverage", daily_rows),
                       ("company_news_observations", news_rows)]:
        _write(exp / "samples" / f"{name}_sample.csv", rows[:25])
    summary = dict(export_version=EXPORT_VERSION, status="provisional_pending_teammate_B",
                   text_documents=len(doc_rows), daily_actor_rows=len(daily_rows),
                   daily_coverage_status=dict(sorted(Counter(
                       f"{r['actor_id']}|{r['coverage_status']}" for r in daily_rows).items())),
                   company_news_observations=len(news_rows), news_metadata_run=run_id)
    (exp / "export_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main(argv=None):
    print(json.dumps(build(), indent=2))
    print(json.dumps(build_v11(), indent=2))
    v = validate_exports()
    for c in v["checks"]:
        print(("OK  " if c["ok"] else "FAIL"), c["check"], c["expected"], c["actual"])


# ------------------------------------------------------------------ v1.1.0 additions
def _boundaries(start=date(2023, 1, 2), end=date(2025, 1, 1)):
    t = start
    while t <= end:
        yield t.isoformat()
        t += timedelta(days=1)


def _modelling_period(boundary):
    """Prediction-date period of a daily boundary. Boundary 2025-01-01 covers text
    from 2024-12-31 but is a 2025 prediction date: exclude it from development modelling."""
    if not boundary:
        return None
    if boundary < "2025-01-01":
        return "development"
    if boundary < "2026-01-01":
        return "holdout_2025_exclude_from_development_modelling"
    return "outside_study"


def build_v11(version=config.PROCESSING_VERSION):
    """Extra provisional exports. Every file states its status in-row."""
    out = config.output_dir(version)
    exp = out / "exports"
    anns = list(_jsonl(out / "annotations.jsonl"))
    v2 = {a["document_id"]: a for a in anns if a["method_id"] == "crypto_relevance_routing"}
    elig = {a["document_id"]: a for a in anns if a["method_id"] == "news_headline_eligibility"}
    pilot_acc = {a["target_link_id"]: a for a in anns if a["method_id"] == "news_pilot_bulk_approval"}
    targets = list(_jsonl(out / "document_targets.jsonl"))
    docs = {d["document_id"]: d for d in _jsonl(out / "documents_development.jsonl")}

    # 1. Social: v2 routing counts per boundary/actor (routing, not relevance labels).
    routes = ["explicit_crypto_text", "doge_government_wording", "doge_government_handle_only",
              "doge_token_unresolved", "crypto_cue_only_in_handle_or_url", "context_dependent_term"]
    cnt = defaultdict(Counter)
    for k, a in v2.items():
        d = docs[k]
        cnt[(d["daily"]["boundary_utc"], d["actor"]["actor_id"])][a["label"]] += 1
    rows = []
    for t in _boundaries():
        for actor in ("elon_musk", "donald_trump"):
            c = cnt[(t, actor)]
            rows.append(dict(boundary_utc=t, modelling_period=_modelling_period(t), actor_id=actor,
                             n_posts=sum(c.values()),
                             **{f"n_route_{r}": c[r] for r in routes},
                             relevance_status="routing_only_pending_human_validation",
                             export_version=EXPORT_VERSION))
    _write(exp / "daily_social_crypto_routing.csv", rows)

    model = list(_jsonl(out / "annotations_model.jsonl")) if (out / "annotations_model.jsonl").exists() else []
    STATEMENT = ("AI/model-generated; not independently validated against human labels; "
                 "exploratory for the midterm")

    # 2. Social daily features. Polarity of PURE REPOSTS describes another account's
    #    words and is kept apart from the actor's own/comment text.
    pol = {a["document_id"]: a for a in model if a["method_id"] == "vader_overall_polarity"}
    unresolved = {"doge_token_unresolved", "doge_government_handle_only",
                  "crypto_cue_only_in_handle_or_url", "context_dependent_term"}
    sc = defaultdict(Counter)
    for k, a in v2.items():
        d = docs[k]
        c = sc[(d["daily"]["boundary_utc"], d["actor"]["actor_id"])]
        c["n_posts_in_archive"] += 1
        c["n_government_doge_wording"] += a["label"] == "doge_government_wording"
        c["n_crypto_relevance_unresolved"] += a["label"] in unresolved
        if a["label"] != "explicit_crypto_text":
            continue
        kind = "repost" if d["relationship"].get("authorship") == "repost_of_other_account" else "own"
        c["n_explicit_crypto_posts"] += 1
        c[f"n_explicit_{kind}"] += 1
        c["n_explicit_ambiguous_target"] += len(a["target_candidates"]) != 1
        p_ = pol.get(k)
        if p_ is None:
            c["n_polarity_not_annotated"] += 1
        elif p_["label"] == "not_processed_no_text":
            c["n_polarity_not_processed"] += 1
        else:
            c[f"{kind}_den"] += 1
            c[f"{kind}_{p_['label']}"] += 1
            c[f"{kind}_sum"] += p_["score"]["compound"]
    srows = []
    for t in _boundaries():
        for actor in ("elon_musk", "donald_trump"):
            c = sc[(t, actor)]
            row = dict(boundary_utc=t, modelling_period=_modelling_period(t), actor_id=actor,
                       coverage_status="records_observed" if c["n_posts_in_archive"] else "no_records_observed_in_archive",
                       n_posts_in_archive=c["n_posts_in_archive"],
                       n_explicit_crypto_posts=c["n_explicit_crypto_posts"],
                       n_explicit_own_or_comment_text=c["n_explicit_own"],
                       n_explicit_pure_repost=c["n_explicit_repost"],
                       n_explicit_ambiguous_target=c["n_explicit_ambiguous_target"],
                       n_government_doge_wording=c["n_government_doge_wording"],
                       n_crypto_relevance_unresolved=c["n_crypto_relevance_unresolved"])
            for kind, label in (("own", "own_text"), ("repost", "reposted_text")):
                n = c[f"{kind}_den"]
                row.update({f"{label}_polarity_denominator": n,
                            f"{label}_n_positive": c[f"{kind}_positive"],
                            f"{label}_n_negative": c[f"{kind}_negative"],
                            f"{label}_n_neutral": c[f"{kind}_neutral"],
                            f"{label}_share_positive": round(c[f"{kind}_positive"] / n, 4) if n else None,
                            f"{label}_share_negative": round(c[f"{kind}_negative"] / n, 4) if n else None,
                            f"{label}_mean_vader_compound": round(c[f"{kind}_sum"] / n, 4) if n else None})
            scored = c["own_den"] + c["repost_den"]
            row.update(n_polarity_not_processed=c["n_polarity_not_processed"],
                       n_polarity_not_annotated=c["n_polarity_not_annotated"],
                       polarity_status=("no_explicit_crypto_posts" if not c["n_explicit_crypto_posts"] else
                                        "complete" if scored == c["n_explicit_crypto_posts"] else "partial"),
                       sentiment_basis=("VADER overall-text polarity; NOT sentiment toward BTC/ETH or any target. "
                                        "reposted_text_* describes another account's words, not the actor's own sentiment"),
                       relevance_basis="rule routing v2.1 (not reviewed)", validation_status=STATEMENT,
                       export_version=EXPORT_VERSION)
            srows.append(row)
    _write(exp / "daily_social_crypto_features.csv", srows)
    rec = []
    for k, p_ in sorted(pol.items()):
        d = docs[k]
        rec.append(dict(document_id=k, actor_id=d["actor"]["actor_id"], boundary_utc=d["daily"]["boundary_utc"],
                        modelling_period=_modelling_period(d["daily"]["boundary_utc"]),
                        published_at_utc=d["timestamp"]["published_at_utc"], relevance_route=p_["relevance_route"],
                        target_candidates_unconfirmed=";".join(p_["target_candidates_unconfirmed"]),
                        authorship=p_["flags"]["authorship"],
                        text_attribution=("reposted_text_of_another_account" if p_["flags"]["pure_repost"]
                                          else "actor_own_or_comment_text"),
                        polarity_label=p_["label"],
                        vader_compound=p_["score"]["compound"] if p_["score"] else None,
                        ambiguous_target=p_["flags"]["ambiguous_target"],
                        context_missing=p_["flags"]["context_missing"],
                        suspected_truncation=p_["flags"]["suspected_truncation"],
                        method_version=p_["method_version"], validation_status=STATEMENT))
    if rec:
        _write(exp / "social_crypto_polarity_records.csv", rec)

    # 3. News. Systematic collection (handover) and pilot sample in SEPARATE files.
    cls = {a["target_link_id"]: a for a in model if a["method_id"] == "headline_classifier"}
    pilot_pairs = {}
    for tg in targets:
        d = docs.get(tg["document_id"])
        if d and d["source"]["source_key"] == "news_pilot":
            pilot_pairs[((d["source_url"] or "").rstrip("/"), tg["target_id"])] = tg
    summ = json.loads((out / "annotations_model_summary.json").read_text()) \
        if (out / "annotations_model_summary.json").exists() else {}
    mcheck = (summ.get("verified_inputs") or {}).get("headline_classifier", {})
    by = {"systematic_collection": defaultdict(Counter), "pilot_sample": defaultdict(Counter)}
    excluded = Counter()
    obs_rows = []
    hold = {d["document_id"]: d for d in _jsonl(out / "documents_holdout_2025.jsonl")
            if d["source"]["source_key"] == "news_ars_sitemap"}
    for tg in targets:
        d = docs.get(tg["document_id"]) or hold.get(tg["document_id"])
        if not d or d["doc_type"] != "news_article":
            continue
        pop = "pilot_sample" if d["source"]["source_key"] == "news_pilot" else "systematic_collection"
        url = (d["source_url"] or "").rstrip("/")
        pair_overlap = pop == "systematic_collection" and (url, tg["target_id"]) in pilot_pairs
        a = cls.get(tg["target_link_id"])
        if pop == "systematic_collection" and tg["category"] == "company_news":
            pp = pilot_pairs.get((url, tg["target_id"]))
            pacc = pilot_acc.get(pp["target_link_id"]) if pp else None
            sr = d.get("source_record") or {}
            obs_rows.append(dict(
                observation_id=tg["target_link_id"], document_id=d["document_id"],
                wp_post_id=d["source_record_id"], url=d["source_url"], ticker=tg["target_id"],
                headline=d["text_original"], period=d["period"],
                modelling_period=_modelling_period(d["daily"].get("exploratory_boundary_utc")),
                publisher=d["actor"]["name"], original_publisher=sr.get("original_publisher"),
                syndication_status=sr.get("syndication_status"), author=d["actor"].get("author"),
                published_original=d["timestamp"]["original"], published_at_utc=d["timestamp"]["published_at_utc"],
                modified_at_utc=d["timestamp"].get("modified_at_utc"),
                modification_timestamp_after_publication=d["timestamp"].get("modification_timestamp_after_publication"),
                retrieved_at_utc=d["timestamp"].get("retrieved_at_utc"),
                html_sha256=d["source"].get("raw_sha256"), collection_version=d["source"].get("collection_version"),
                url_selection=sr.get("selection"), eligibility_rule="news_headline_eligibility 1.0 (company name in headline)",
                exploratory_boundary_utc=d["daily"].get("exploratory_boundary_utc"),
                timestamp_basis="current_page_metadata_EXPLORATORY", historical_wording_verified=False,
                sentiment_label=a["label"] if a else ("not_annotated_holdout_2025" if d["period"] == "holdout_2025"
                                                     else "not_annotated"),
                sentiment_method=f"{a['method_id']} {a['method_version']}" if a else None,
                model_sha256=mcheck.get("model_sha256") if a else None,
                model_input_sha256=a.get("input_sha256") if a else None,
                headline_in_classifier_training=bool(d["related_groups"].get("same_article_as_pilot_document")),
                pair_in_classifier_training=pair_overlap,
                pilot_document_id=d["related_groups"].get("same_article_as_pilot_document"),
                pilot_item_id=pp["legacy_ids"]["item_id"] if pp else None,
                pilot_ai_bulk_label=pacc["label"] if pacc else None,
                validation_status=STATEMENT, export_version=EXPORT_VERSION))
        if d["document_id"] not in docs:
            continue                      # 2025 rows appear only in the observation export
        b = d["daily"].get("exploratory_boundary_utc")
        if b is None:
            excluded[f"{tg['target_id']}|{pop}"] += 1
            continue
        c = by[pop][(b, tg["target_id"])]
        c["n_articles"] += 1
        c["n_republished_partner_story"] += bool(d["quality_flags"].get("republished_partner_story"))
        if tg["category"] == "company_news":
            if a is None:
                c["n_sentiment_not_annotated"] += 1
            elif a["label"] == "not_processed_no_text":
                c["n_sentiment_not_processed"] += 1
            else:
                c["n_sentiment_scored"] += 1
                c[f"n_{a['label']}"] += 1
                c["n_pair_in_classifier_training"] += pair_overlap or pop == "pilot_sample"
                c["n_headline_in_classifier_training"] += bool(a["in_classifier_training_data"])
            acc = pilot_acc.get(tg["target_link_id"])
            if acc:
                c[f"n_pilot_ai_bulk_label_{acc['label']}"] += 1
    if obs_rows:
        _write(exp / "company_news_observations_systematic.csv", obs_rows)
    sys_targets = sorted({k[1] for k in by["systematic_collection"]})
    for t in _boundaries():
        for tick in sys_targets:
            by["systematic_collection"][(t, tick)]   # full grid: empty days are real observations
    nrows = {}
    for pop, grid in by.items():
        out_rows = []
        for (b, tick), c in sorted(grid.items()):
            n = c["n_sentiment_scored"]
            is_company = tick in ("AAPL", "MSFT", "NVDA")
            row = dict(boundary_utc=b, modelling_period=_modelling_period(b), target_id=tick, population=pop,
                       coverage_status=("articles_observed" if c["n_articles"] else
                                        "no_eligible_articles_observed_in_collection"),
                       collection_scope=("Ars Technica sitemap process ars-sitemap-1.0; Guardian not collected"
                                         if pop == "systematic_collection" else "pilot sample (not a population)"),
                       n_articles=c["n_articles"], n_republished_partner_story=c["n_republished_partner_story"])
            if is_company:
                row.update(sentiment_denominator=n, n_positive=c["n_positive"], n_negative=c["n_negative"],
                           n_neutral=c["n_neutral"], n_unclear=c["n_unclear"],
                           n_sentiment_not_processed=c["n_sentiment_not_processed"],
                           n_sentiment_not_annotated=c["n_sentiment_not_annotated"],
                           n_pair_in_classifier_training=c["n_pair_in_classifier_training"],
                           n_headline_in_classifier_training=c["n_headline_in_classifier_training"],
                           share_positive=round(c["n_positive"] / n, 4) if n else None,
                           share_negative=round(c["n_negative"] / n, 4) if n else None,
                           sentiment_status="headline_classifier baseline-2026-10-15")
            else:
                row.update(sentiment_denominator=None, sentiment_status="not_annotated_no_approved_crypto_news_method")
            if pop == "pilot_sample":
                row.update({f"n_pilot_ai_bulk_label_{l}": c[f"n_pilot_ai_bulk_label_{l}"]
                            for l in ("positive", "negative", "neutral", "unclear")})
            row.update(timestamp_basis="current_page_metadata_EXPLORATORY",
                       leakage_status="not_shown_free_of_historical_information_leakage",
                       validation_status=STATEMENT, export_version=EXPORT_VERSION)
            out_rows.append(row)
        nrows[pop] = out_rows
    _write(exp / "daily_news_systematic.csv", nrows["systematic_collection"])
    _write(exp / "daily_news_pilot.csv", nrows["pilot_sample"])
    if (exp / "daily_news_features.csv").exists():
        (exp / "daily_news_features.csv").unlink()   # replaced by the two files above
    summary = dict(daily_social_crypto_routing=len(rows), daily_social_crypto_features=len(srows),
                   social_polarity_records=len(rec),
                   daily_news_systematic_rows=len(nrows["systematic_collection"]),
                   daily_news_pilot_rows=len(nrows["pilot_sample"]),
                   company_news_observations_systematic=len(obs_rows),
                   news_excluded_without_exploratory_timestamp=dict(excluded), statement=STATEMENT)
    (exp / "export_summary_v11.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def validate_exports(version=config.PROCESSING_VERSION):
    """Pipeline checks for daily aggregation and timing (not sentiment accuracy)."""
    from . import timeutils
    out = config.output_dir(version)
    exp = out / "exports"
    checks = []

    def check(name, expected, actual):
        checks.append(dict(check=name, expected=expected, actual=actual, ok=expected == actual))

    docs = list(_jsonl(out / "documents_development.jsonl"))
    social = [d for d in docs if d["doc_type"] == "social_post"]
    bad = 0
    for d in social:
        p = datetime.fromisoformat(d["timestamp"]["published_at_utc"].replace("Z", "+00:00"))
        t = datetime.fromisoformat(d["daily"]["boundary_utc"] + "T00:00:00+00:00")
        if not (t - timedelta(days=1) <= p < t) or timeutils.daily_boundary(p) != d["daily"]["boundary_utc"]:
            bad += 1
    check("social posts outside their [t-1 day, t) interval", 0, bad)
    check("posts stamped exactly 00:00:00 UTC assigned to the same day's boundary", 0,
          sum(d["timestamp"]["published_at_utc"][11:19] == "00:00:00"
              and d["daily"]["boundary_utc"] == d["timestamp"]["published_at_utc"][:10] for d in social))
    with (exp / "daily_social_crypto_features.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    check("sum of daily n_posts_in_archive == development social posts", len(social),
          sum(int(r["n_posts_in_archive"]) for r in rows))
    explicit = sum(int(r["n_explicit_crypto_posts"]) for r in rows)
    check("explicit-crypto posts == own/comment-text + pure reposts", explicit,
          sum(int(r["n_explicit_own_or_comment_text"]) + int(r["n_explicit_pure_repost"]) for r in rows))
    check("explicit-crypto posts == own + repost polarity denominators + not processed + not annotated", explicit,
          sum(int(r["own_text_polarity_denominator"]) + int(r["reposted_text_polarity_denominator"])
              + int(r["n_polarity_not_processed"]) + int(r["n_polarity_not_annotated"]) for r in rows))
    check("rows with polarity shares but zero denominator", 0,
          sum((r["own_text_share_positive"] != "" and int(r["own_text_polarity_denominator"]) == 0)
              or (r["reposted_text_share_positive"] != "" and int(r["reposted_text_polarity_denominator"]) == 0)
              for r in rows))
    check("one row per boundary x actor", len(rows), len({(r["boundary_utc"], r["actor_id"]) for r in rows}))
    check("boundary 2025-01-01 rows marked for exclusion from development modelling", 0,
          sum(r["boundary_utc"] == "2025-01-01" and r["modelling_period"] == "development" for r in rows))
    news = {}
    for name in ("daily_news_systematic.csv", "daily_news_pilot.csv"):
        with (exp / name).open(encoding="utf-8") as f:
            news[name] = list(csv.DictReader(f))
    check("systematic daily file contains only the systematic population", 0,
          sum(r["population"] != "systematic_collection" for r in news["daily_news_systematic.csv"]))
    check("pilot daily file contains only the pilot sample", 0,
          sum(r["population"] != "pilot_sample" for r in news["daily_news_pilot.csv"]))
    dd = {d["document_id"]: d for d in docs}
    tg = [t for t in _jsonl(out / "document_targets.jsonl")
          if t["document_id"] in dd and dd[t["document_id"]]["daily"].get("exploratory_boundary_utc")]
    check("sum of daily news n_articles (both files) == article-target links with exploratory timestamp", len(tg),
          sum(int(r["n_articles"]) for f in news.values() for r in f))
    check("company rows: scored + not processed + not annotated == articles", 0, sum(
        int(r["n_articles"]) != int(r["sentiment_denominator"]) + int(r["n_sentiment_not_processed"])
        + int(r["n_sentiment_not_annotated"]) for f in news.values() for r in f
        if r["target_id"] in ("AAPL", "MSFT", "NVDA")))
    # Regression check: systematic article-company pairs that are also pilot pairs.
    with (exp / "company_news_observations_systematic.csv").open(encoding="utf-8") as f:
        obs = list(csv.DictReader(f))
    ov = [o for o in obs if o["pair_in_classifier_training"] == "True"]
    check("overlapping systematic/pilot article-company pairs", 93, len(ov))
    check("overlap pairs linked to a pilot item_id", len(ov), sum(bool(o["pilot_item_id"]) for o in ov))
    pilot_head = {d["document_id"]: d["text_original"] for d in docs if d["source"]["source_key"] == "news_pilot"}
    check("overlap pairs whose systematic headline differs from the pilot headline", 0,
          sum(o["headline"].strip() != pilot_head[o["pilot_document_id"]].strip() for o in ov))
    pilot_pred = {a["target_link_id"]: a["label"] for a in _jsonl(out / "annotations_model.jsonl")
                  if a["method_id"] == "headline_classifier" and a["population"] == "pilot_sample"}
    check("overlap pairs where the classifier label differs between pilot and systematic copy", 0,
          sum(o["sentiment_label"] != pilot_pred.get(f"tgt:{o['pilot_item_id']}") for o in ov))
    check("systematic dev observations flagged in training at pair level (sum of daily)", len(ov),
          sum(int(r["n_pair_in_classifier_training"]) for r in news["daily_news_systematic.csv"]
              if r["target_id"] in ("AAPL", "MSFT", "NVDA")))
    agree = sum(o["sentiment_label"] == o["pilot_ai_bulk_label"] for o in ov)
    checks.append(dict(check="INFO overlap pairs where classifier label == pilot AI-bulk label "
                             "(perfect in-sample agreement; not proof of generalisation or necessarily of memorisation)", expected=None, actual=f"{agree}/{len(ov)}",
                       ok=True))
    check("observations with a model label but no model checksum", 0,
          sum(o["sentiment_method"] != "" and o["model_sha256"] == "" for o in obs))
    report = dict(scope="pipeline consistency only; says nothing about sentiment accuracy",
                  checks=checks, all_ok=all(c["ok"] for c in checks))
    (exp / "export_validation.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
