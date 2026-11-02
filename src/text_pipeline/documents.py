"""Steps 2-3: standardised documents, targets, annotations and quality reports.

Outputs go to data/processed/text/<PROCESSING_VERSION>/ :
  documents_development.jsonl   one record per source document, 2023-2024
  documents_holdout_2025.jsonl  2025 records, stored separately and not analysed
  document_targets.jsonl        document -> company/asset/topic links
  annotations.jsonl             provenance-tagged relevance/sentiment decisions
  quality_summary.json, coverage_monthly.csv, coverage_daily.csv
  build_info.json               counts and input checksums for reconciliation

Large .jsonl files are git-ignored; rerun this step to rebuild them.
Outputs are deterministic: the same inputs give byte-identical files.
"""
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import config, sources, textclean, timeutils
from .relevance_v2 import relevance_v2_annotations
from .screening import screen_v1_annotations

RT_X = re.compile(r"^RT @(\w+):\s?")
RT_TS_HANDLE = re.compile(r"^RT @(\w+)")
RT_TS_LINK = re.compile(r"^RT:\s*(https://truthsocial\.com/users/(\w+)/statuses/(\d+))")
LEADING_MENTION = re.compile(r"^@\w+")
ENDS_ELLIPSIS = re.compile(r"…(\s+(https?://\S+|null))?\s*$")
TRAILING_NULL = re.compile(r"\snull\s*$")


def short_hash(*parts, n=16) -> str:
    return hashlib.sha1("\x1f".join(map(str, parts)).encode("utf-8")).hexdigest()[:n]


def parse_count(value):
    """'1,422' -> 1422; blank/None -> None (kept explicit, not zero)."""
    if value is None:
        return None
    s = str(value).replace(",", "").strip()
    if s == "" or s.lower() == "null":
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def relationship_x(text: str) -> dict:
    m = RT_X.match(text)
    if m:
        return dict(post_type="repost", reposted_handle=m.group(1),
                    reposted_handle_certain=True)
    if LEADING_MENTION.match(text):
        return dict(post_type="reply_or_mention")
    return dict(post_type="original_or_unidentified")


def relationship_truth(text: str) -> dict:
    m = RT_TS_LINK.match(text)
    if m:
        # "RT: <status URL><comment>" is a QUOTE: the text after the URL is the
        # author's own comment on the quoted post (confirmed against trumpstruth.org
        # post types, 2026-10-31). The quoted post's text is not in this archive.
        return dict(post_type="quote", quoted_handle=m.group(2), quoted_handle_certain=True,
                    parent_url=m.group(1), parent_source_record_id=m.group(3),
                    parent_document_id=f"truthsocial:{m.group(3)}")
    m = RT_TS_HANDLE.match(text)
    if m:
        # The archive joins handle and text with no separator ("RT @catturd2Traitors."),
        # so where the handle ends is uncertain.
        return dict(post_type="repost", reposted_handle=m.group(1),
                    reposted_handle_certain=False)
    if LEADING_MENTION.match(text):
        return dict(post_type="reply_or_mention")
    return dict(post_type="original_or_unidentified")


def build_social_documents(source_key: str, src: dict, manifest_entry: dict):
    """Yield standardised documents for every record (all periods)."""
    rows = sources.read_records(src)
    seen = {}
    for r in rows:
        rec = r["record"]
        core = sources.core_fields(src["platform"], rec)
        rid = core["source_record_id"]
        if rid in seen:
            # Duplicate ID within the archive: keep the first row as the document and
            # attach the later copy as a variant (nothing is deleted).
            seen[rid]["source"]["duplicate_rows"].append(dict(
                source_row=r["source_row"],
                identical_record=rec == seen[rid]["source_record"],
                text_original=core["text_original"]))
            continue
        ts = core["parse"](core["timestamp_original"])
        dt = ts["published_at_utc"]
        text = core["text_original"] if core["text_original"] is not None else None
        cleaned = textclean.clean_text(text)
        flags = dict(cleaned["flags"])

        if src["platform"] == "x":
            rel = relationship_x(text or "")
            media = dict(status="unknown_not_in_archive", count=None)
            engagement = dict(replies=parse_count(rec.get("Replies")),
                              reposts=parse_count(rec.get("ReTweets")),
                              likes=parse_count(rec.get("Likes")),
                              views=parse_count(rec.get("Views")))
        else:
            rel = relationship_truth(text or "")
            items = rec.get("media") or []
            if isinstance(items, str):          # input CSV stores the media list as JSON text
                items = json.loads(items or "[]")
            media = dict(status="present" if items else "none_listed", count=len(items))
            engagement = dict(replies=parse_count(rec.get("replies_count")),
                              reposts=parse_count(rec.get("reblogs_count")),
                              likes=parse_count(rec.get("favourites_count")), views=None)
        rel["basis"] = "text_pattern_heuristic_unverified"
        rel.setdefault("parent_document_id", None)

        t = text or ""
        flags.update(
            media_only=flags["blank_text"] and media["status"] == "present",
            blank_without_listed_media=flags["blank_text"] and media["status"] != "present",
            ends_with_ellipsis=bool(ENDS_ELLIPSIS.search(t)),
            # A repost ending in "…" is only SUSPECTED truncated; confirmation needs a
            # source comparison or archive documentation (truncation_confirmed stays None).
            suspected_truncation=bool(ENDS_ELLIPSIS.search(t)) and rel["post_type"] == "repost",
            truncation_confirmed=None,
            trailing_null_token=bool(TRAILING_NULL.search(t)),
            context_missing=rel["post_type"] in ("repost", "quote", "reply_or_mention")
            or media["status"] == "present",
        )
        doc_id = f"{src['platform']}:{rid}"
        doc = dict(
            _id=doc_id,
            document_id=doc_id,
            schema_version=config.SCHEMA_VERSION,
            processing_version=config.PROCESSING_VERSION,
            doc_type="social_post",
            source=dict(
                source_key=source_key, platform=src["platform"],
                platform_name=src["platform_name"], collection=src["collection"],
                collection_url=src["collection_url"], archive_file=manifest_entry["file"],
                archive_sha256=manifest_entry["sha256"], source_row=r["source_row"],
                duplicate_rows=[],
            ),
            source_record_id=rid,
            source_url=core["source_url"] or None,
            actor=dict(actor_id=src["actor_id"], name=src["actor_name"],
                       account_handle=src["account_handle"], role="author_of_account"),
            title=None,
            text_original=text,
            text_clean=cleaned["text_clean"],
            text_clean_steps=cleaned["steps"],
            text_scope="full_post_text_as_archived",
            timestamp=dict(
                original=ts["original"],
                published_at_utc=timeutils.iso_z(dt),
                published_date=dt.date().isoformat(),
                precision=ts["precision"],
                timezone_basis=ts["timezone_basis"],
                verification="archive_reported_not_independently_verified",
                modified_at_utc=None,
                retrieved_at_utc=None,
                retrieval_note=manifest_entry["retrieval_time_note"],
            ),
            period=timeutils.period_for(dt),
            daily=dict(boundary_utc=timeutils.daily_boundary(dt),
                       interval="[boundary - 1 day, boundary)",
                       status="assigned_from_precise_utc_timestamp"),
            relationship=rel,
            media=media,
            engagement=dict(engagement, measured_at="unknown_archive_collection_time",
                            predictor_eligible=False),
            quality_flags=flags,
            related_groups=dict(story_group_id=None, exact_text_group_id=None),
            legacy_ids=dict(screen_v1_observation_id=f"{src['legacy_platform_label']}:{rid}"),
            source_record=rec,
        )
        seen[rid] = doc
    return list(seen.values())


def build_news_documents(manifest_entry: dict):
    """176 article documents + 177 target links + 2 annotations per observation."""
    with config.NEWS_PILOT_LABELS.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    articles, targets, annotations = {}, [], []
    for n, row in enumerate(rows, 1):
        aid = row["article_id"]
        doc_id = f"news:{aid}"
        if aid not in articles:
            ts = timeutils.parse_date_only(row["publication_date"])
            cleaned = textclean.clean_text(row["headline"])
            articles[aid] = dict(
                _id=doc_id, document_id=doc_id,
                schema_version=config.SCHEMA_VERSION,
                processing_version=config.PROCESSING_VERSION,
                doc_type="news_article",
                source=dict(source_key="news_pilot", platform="web_news",
                            platform_name=row["publisher"],
                            collection="news pilot (approved_labels.csv)",
                            archive_file=manifest_entry["file"],
                            archive_sha256=manifest_entry["sha256"], source_rows=[n]),
                source_record_id=aid,
                source_url=row["source_url"] or None,
                actor=dict(actor_id=re.sub(r"\W+", "_", row["publisher"].lower()).strip("_"),
                           name=row["publisher"], role="publisher"),
                title=row["headline"],
                text_original=row["headline"],
                text_clean=cleaned["text_clean"],
                text_clean_steps=cleaned["steps"],
                text_scope="headline_only_as_recorded_in_pilot",
                timestamp=dict(
                    original=ts["original"], published_at_utc=None,
                    published_date=ts["published_date"], precision="date",
                    timezone_basis="unknown",
                    verification="pilot_record_date_unverified",
                    modified_at_utc=None, retrieved_at_utc=None,
                    retrieval_note="Headline/date as recorded in the pilot; current-page "
                                   "metadata is stored separately in news_metadata.",
                ),
                period=timeutils.period_for(None, ts["published_date"]),
                daily=dict(boundary_utc=None, interval="[boundary - 1 day, boundary)",
                           status="excluded_date_only_precision"),
                relationship=dict(post_type="article", basis="source_type",
                                  parent_document_id=None),
                media=dict(status="not_collected", count=None),
                engagement=None,
                quality_flags=cleaned["flags"],
                related_groups=dict(story_group_id=row["story_group_id"],
                                    exact_text_group_id=None),
                legacy_ids=dict(article_id=aid),
                source_record={k: row[k] for k in
                               ("article_id", "story_group_id", "headline", "publisher",
                                "publication_date", "source_url")},
            )
        else:
            articles[aid]["source"]["source_rows"].append(n)
            if row["headline"] != articles[aid]["text_original"]:
                articles[aid]["quality_flags"]["headline_differs_between_rows"] = True

        link_id = f"tgt:{row['item_id']}"
        targets.append(dict(
            _id=link_id, target_link_id=link_id, document_id=doc_id,
            target_type="company", target_id=row["ticker"],
            category="company_news",
            basis="news_pilot_sampling_design (article selected for this company)",
            legacy_ids=dict(item_id=row["item_id"])))

        base = dict(document_id=doc_id, target_link_id=link_id, target_id=row["ticker"],
                    task="sentiment_toward_target", label_set="positive/negative/neutral/unclear")
        ai = dict(base, origin="ai_assisted", annotator="ChatGPT (pilot rubric)",
                  method_id="news_pilot_ai_draft", method_version="2026-10",
                  label=row["ai_label"], confidence=row["ai_confidence"],
                  reason=row["ai_reason"], annotated_at=None,
                  annotated_at_note="AI drafting time not recorded",
                  review_status="draft", independent=False)
        acc = dict(base, origin="human_bulk_acceptance", annotator=row["approved_by"],
                   method_id="news_pilot_bulk_approval", method_version="2026-10-15",
                   label=row["accepted_label"], confidence=None,
                   reason=row["approval_method"],
                   annotated_at=row["approval_date"], annotated_at_precision="date",
                   review_status="accepted_in_bulk_not_independent", independent=False,
                   supersedes=None)
        for a in (ai, acc):
            a["_id"] = a["annotation_id"] = "ann:" + short_hash(
                a["document_id"], a["target_id"], a["task"], a["method_id"],
                a["method_version"], a["annotator"])
            a["processing_version"] = config.V1_ANNOTATION_VERSION
        acc["based_on_annotation_id"] = ai["annotation_id"]
        annotations += [ai, acc]
    return list(articles.values()), targets, annotations


def attach_news_metadata(news_docs):
    """Store page publication/modification metadata with provenance (approved 2026-10-31).

    Primary (strict) features stay date-only-excluded. An *exploratory* boundary is
    added only when the page date agrees with the pilot date and the URL belongs to
    the listed publisher. Neither condition verifies the original wording.
    """
    path = config.ROOT / "data/input/news_pilot_page_metadata.csv"
    with path.open(encoding="utf-8", newline="") as f:
        meta = {r["article_id"]: r for r in csv.DictReader(f)}
    hosts = {"Ars Technica": "arstechnica.com", "The Guardian": "www.theguardian.com"}
    stats = Counter()
    for d in news_docs:
        m = meta.get(d["source_record_id"])
        host = (d["source_url"] or "").split("/")[2] if d["source_url"] else None
        mismatch = host != hosts.get(d["actor"]["name"])
        d["quality_flags"]["url_domain_differs_from_publisher"] = mismatch
        if not m or m["fetch_ok"] != "True" or not m["page_published_utc"]:
            d["timestamp"]["page_metadata"] = None
            d["daily"]["exploratory_status"] = "excluded_no_page_metadata"
            d["daily"]["exploratory_boundary_utc"] = None
            stats["no_metadata"] += 1
            continue
        pub = timeutils.parse_iso_utc(m["page_published_utc"])["published_at_utc"]
        mod = m["page_modified_utc"] or None
        d["timestamp"]["page_metadata"] = dict(
            metadata_run_id=config.NEWS_METADATA_RUN, retrieved_at_utc=m["retrieved_at_utc"],
            page_url=m["final_url"] or m["source_url"],
            published_original=m["page_published_original"], published_at_utc=m["page_published_utc"],
            published_precision=m["page_published_precision"],
            publication_time_source="current_page:" + (m["page_published_source"] or "unknown"),
            modified_original=m["page_modified_original"], modified_at_utc=mod,
            modification_timestamp_after_publication=bool(mod and mod > m["page_published_utc"]),
            text_change_confirmed=None,
            current_headline_equals_pilot=m["headline_matches_pilot"] == "True",
            pilot_date_equals_page_utc_date=m["pilot_date_matches_utc_date"] == "True",
            historical_wording_verified=False,
            note="Current-page metadata. A matching date or headline does not verify the "
                 "original timestamp or wording; a later modification time does not show "
                 "that the headline changed.")
        d["timestamp"]["publication_time_source_primary"] = "pilot_record_date_only"
        if m["pilot_date_matches_utc_date"] == "True" and not mismatch:
            d["daily"]["exploratory_boundary_utc"] = timeutils.daily_boundary(pub)
            d["daily"]["exploratory_status"] = "exploratory_page_metadata_timestamp"
            stats["exploratory_included"] += 1
        else:
            d["daily"]["exploratory_boundary_utc"] = None
            d["daily"]["exploratory_status"] = ("excluded_date_conflict_url_publisher_mismatch"
                                                if mismatch else "excluded_date_conflict")
            d["timestamp"]["page_metadata"]["date_conflict"] = dict(
                pilot_date=d["timestamp"]["published_date"], page_published_original=m["page_published_original"],
                investigation=("URL is on wired.com although the pilot publisher is Ars Technica; "
                               "page times agree with each other (02:00 -04:00 = 06:00Z), so the "
                               "difference is consistent with Ars republishing a WIRED story on the "
                               "pilot date, not an extraction or timezone error. Unresolved until "
                               "the Ars copy is located.") if mismatch else "unresolved")
            stats["excluded_date_conflict"] += 1
    return dict(stats)


def merge_archive_versions(hold_docs, original_ids):
    """Merge the approved newer Trump copy into the 2025 holdout by post ID."""
    spec = config.ARCHIVE_VERSIONS["trump_truthsocial"]
    path = config.ROOT / spec["path"]
    if not path.exists():
        return dict(status="no_version_file_found")
    prov = dict(retrieved_at_utc=spec["retrieved_at_utc"], sha256=spec["original_sha256"])
    sha, _ = sources.sha256_file(path)
    src = dict(config.SOCIAL_SOURCES["trump_truthsocial"], path=path, format="csv",
               collection=config.SOCIAL_SOURCES["trump_truthsocial"]["collection"] + " (CNN-hosted copy)",
               collection_url=spec["url"])
    entry = dict(file=str(path.relative_to(config.ROOT)), sha256=sha,
                 retrieval_time_note=f"Retrieved {prov['retrieved_at_utc']} from {spec['url']}")
    newer = {d["source_record_id"]: d for d in build_social_documents("trump_truthsocial", src, entry)
             if d["period"] in spec["periods"]}
    by_id = {d["source_record_id"]: d for d in hold_docs if d["source"]["source_key"] == "trump_truthsocial"}
    stats = Counter()
    for rid, nd in newer.items():
        if rid in by_id:
            od = by_id[rid]
            diff = sorted(k for k in set(od["source_record"]) | set(nd["source_record"])
                          if od["source_record"].get(k) != nd["source_record"].get(k))
            od["source"]["version_selection"] = dict(selected="original_download", rule=spec["selection_rule"])
            od["source_versions"] = [dict(label=spec["label"], file=entry["file"], sha256=sha,
                                          retrieved_at_utc=prov["retrieved_at_utc"], differing_fields=diff,
                                          text_original=nd["text_original"], selected=False)]
            stats["shared_ids"] += 1
            stats["shared_with_text_change"] += "content" in diff
        elif rid not in original_ids:
            nd["timestamp"]["retrieved_at_utc"] = prov["retrieved_at_utc"]
            nd["source"]["version_selection"] = dict(selected=spec["label"], rule=spec["selection_rule"])
            nd["source_versions"] = []
            hold_docs.append(nd)
            stats["added_from_newer_version"] += 1
    for d in hold_docs:
        d.setdefault("source_versions", [])
    return dict(file=entry["file"], sha256=sha, retrieved_at_utc=prov["retrieved_at_utc"], **stats)


EXPANDED_NEWS = {
    "news_ars_sitemap": dict(
        path="data/input/news_ars_technica_2023_2025.csv",
        publisher="Ars Technica", collection="Ars Technica sitemap census, URL pre-selection v1.0",
        collection_version="ars-sitemap-1.0", id_field="wp_post_id"),
    "news_guardian_api": dict(
        path="data/processed/text/news_collection/guardian/guardian-api-1.0/articles.jsonl",
        publisher="The Guardian", collection="Guardian Open Platform search, queries v1.0",
        collection_version="guardian-api-1.0", id_field="guardian_id"),
}
# Fields that were empty strings (not missing) in the original records.
KEEP_EMPTY_STRING = {"company_in_headline", "company_in_body_only", "crypto_terms_headline",
                     "crypto_terms_description", "slug_company_terms"}
KEEP_STRING_BOOL = {"slug_crypto_term"}          # stored as text in the original records
INT_FIELDS = {"body_chars"}
NEWS_RULE = dict(method_id="news_headline_eligibility", method_version="1.0",
                 annotator="src/text_pipeline/news_ars.py:classify")


def build_expanded_news(pilot_docs):
    """Documents, targets and eligibility annotations for systematically collected news."""
    pilot_by_url = {(d["source_url"] or "").rstrip("/"): d["document_id"] for d in pilot_docs}
    docs, targets, anns, stats = [], [], [], Counter()
    for key, spec in EXPANDED_NEWS.items():
        path = config.ROOT / spec["path"]
        if not path.exists():
            stats[f"{key}|not_collected"] += 1
            continue
        sha, _ = sources.sha256_file(path)
        seen = set()
        with path.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        for r in rows:
            for k, v in list(r.items()):          # CSV stores booleans/empties as text
                if k in INT_FIELDS and v.isdigit():
                    r[k] = int(v)
                elif v in ("True", "False") and k not in KEEP_STRING_BOOL:
                    r[k] = v == "True"
                elif v == "" and k not in KEEP_EMPTY_STRING:
                    r[k] = None
            if r.get("redirected_off_site"):
                stats[f"{key}|skipped_redirected_off_site"] += 1
                continue
            rid = str(r.get(spec["id_field"]) or short_hash(r["url"]))
            if rid in seen:
                stats[f"{key}|duplicate_download"] += 1
                continue
            seen.add(rid)
            doc_id = f"news-{'ars' if 'ars' in key else 'guardian'}:{rid}"
            pub = timeutils.parse_iso_utc(r["published_original"])["published_at_utc"] if r.get("published_at_utc") else None
            cleaned = textclean.clean_text(r["headline"])
            body = r.get("body_text")
            pilot_id = pilot_by_url.get(r["url"].rstrip("/"))
            docs.append(dict(
                _id=doc_id, document_id=doc_id, schema_version=config.SCHEMA_VERSION,
                processing_version=config.PROCESSING_VERSION, doc_type="news_article",
                source=dict(source_key=key, platform="web_news", platform_name=spec["publisher"],
                            collection=spec["collection"], collection_version=spec["collection_version"],
                            archive_file=spec["path"], archive_sha256=sha,
                            raw_file=r.get("html_file") or r.get("raw_files"),
                            raw_sha256=r.get("html_sha256"), selection=r.get("selection") or r.get("matched_queries")),
                source_record_id=rid, source_url=r["url"],
                actor=dict(actor_id=re.sub(r"\W+", "_", spec["publisher"].lower()).strip("_"),
                           name=spec["publisher"], role="publisher", author=r.get("author") or r.get("byline")),
                title=r["headline"], text_original=r["headline"], text_clean=cleaned["text_clean"],
                text_clean_steps=cleaned["steps"], text_scope="headline; body stored separately",
                description=r.get("description") or r.get("trail_text"), body_text=body,
                body_source=r.get("body_source") or ("api:bodyText" if body else None),
                timestamp=dict(
                    original=r["published_original"], published_at_utc=r.get("published_at_utc"),
                    published_date=(r.get("published_at_utc") or "")[:10] or None,
                    precision=r.get("published_precision") or ("second" if pub else None),
                    timezone_basis="explicit_offset_in_source" if pub else "unknown",
                    verification="current_page_or_api_metadata_unverified",
                    publication_time_source="current_page_or_api", historical_wording_verified=False,
                    modified_original=r.get("modified_original"), modified_at_utc=r.get("modified_at_utc"),
                    modification_timestamp_after_publication=bool(r.get("modified_at_utc") and r.get("published_at_utc")
                                                                  and r["modified_at_utc"] > r["published_at_utc"]),
                    text_change_confirmed=None, retrieved_at_utc=r["retrieved_at_utc"],
                    retrieval_note="Genuine retrieval time of this page/API response."),
                period=r["period"],
                daily=dict(boundary_utc=None, interval="[boundary - 1 day, boundary)",
                           status="excluded_current_page_timestamp_strict_analysis",
                           exploratory_boundary_utc=timeutils.daily_boundary(pub) if pub else None,
                           exploratory_status="exploratory_page_metadata_timestamp" if pub else "excluded_no_timestamp"),
                relationship=dict(post_type="article", basis="source_type", parent_document_id=None),
                media=dict(status="not_collected", count=None), engagement=None,
                quality_flags=dict(cleaned["flags"], body_missing=body is None,
                                   syndication_note=bool(r.get("syndication_note")),
                                   republished_partner_story=r.get("republished_from")),
                related_groups=dict(story_group_id=None, exact_text_group_id=None,
                                    same_article_as_pilot_document=pilot_id),
                legacy_ids=dict(url=r["url"]), source_record={k: v for k, v in r.items() if k != "body_text"},
                source_versions=[]))
            stats[f"{key}|{r['period']}"] += 1
            a = dict(document_id=doc_id, target_link_id=None, target_id="news_population",
                     task="news_eligibility", origin="rule", **NEWS_RULE,
                     label=("company_and_crypto" if r["eligible_company_news"] and r["eligible_crypto_news"]
                            else "company_news" if r["eligible_company_news"]
                            else "crypto_news" if r["eligible_crypto_news"] else "not_eligible"),
                     company_in_headline=r["company_in_headline"],
                     crypto_terms=r.get("crypto_terms_headline") or r.get("crypto_terms"),
                     company_in_body_only=r.get("company_in_body_only"),
                     reason="company name in headline -> company_news; explicit crypto term in "
                            "headline/description -> crypto_news",
                     review_status="rule_not_reviewed", independent=False, annotated_at=None,
                     processing_version=config.PROCESSING_VERSION)
            a["_id"] = a["annotation_id"] = "ann:" + short_hash(doc_id, a["target_id"], a["task"],
                                                                NEWS_RULE["method_id"], NEWS_RULE["method_version"])
            anns.append(a)
            for t in filter(None, (r["company_in_headline"] or "").split(";")):
                tid = f"tgt:{doc_id}:{t}"
                targets.append(dict(_id=tid, target_link_id=tid, document_id=doc_id, target_type="company",
                                    target_id=t, category="company_news",
                                    basis="company name in headline (news_headline_eligibility 1.0)",
                                    legacy_ids={}))
            if r["eligible_crypto_news"]:
                tid = f"tgt:{doc_id}:crypto_topic"
                targets.append(dict(_id=tid, target_link_id=tid, document_id=doc_id, target_type="crypto_topic",
                                    target_id="crypto_topic", category="crypto_news",
                                    basis="explicit crypto term in headline/description (rule 1.0)",
                                    legacy_ids={}))
    return docs, targets, anns, dict(stats)


CONTEXT_SPLIT = re.compile(r"\n(Quoted|Reposted) ")


def attach_crosscheck_versions(dev_docs):
    """Store trumpstruth.org's version of each dev Trump post as a separate source version.

    Context policy: the actor's own text (primary archive) is what humans and
    models judge. Text that trumpstruth.org appends from a quoted/reposted post
    is kept separately as `appended_context_text` and is never attributed to the
    actor. 'removed' and 'post_type' are values SUPPLIED by trumpstruth.org.
    """
    from . import inputs
    if not inputs.path("trumpstruth").exists():
        return dict(status="no_crosscheck_input")
    tt, retrieved = {}, {}
    for r in inputs.read("trumpstruth"):
        tt[r["original_id"]] = dict(text=r["text"], post_type=r["post_type"], removed=r["removed"],
                                    trumpstruth_url=r["trumpstruth_url"], source_file=r["source_file"],
                                    published_at_utc=timeutils.parse_iso_utc(r["published_at_utc"])["published_at_utc"])
        retrieved[r["source_file"]] = r["retrieved_at_utc"]

    class run:                                   # provenance label for the stored versions
        name = "trumpstruth-rss-20261031T111027Z"
    stats = Counter()
    for d in dev_docs:
        if d["source"]["source_key"] != "trump_truthsocial":
            continue
        rec = tt.get(d["source_record_id"])
        rel = d["relationship"]
        own_is_repost = rel["post_type"] == "repost"
        own_is_quote = rel["post_type"] == "quote"
        if not rec:
            stats["not_in_crosscheck"] += 1
            rel.update(quoted_context_available=None,
                       authorship="repost_of_other_account" if own_is_repost
                       else "quote_with_own_comment" if own_is_quote else "own_text_unverified")
            continue
        m = CONTEXT_SPLIT.search(rec["text"])
        ctx_type = None if not m else ("quoted_post" if m.group(1) == "Quoted" else "reposted_post")
        d.setdefault("source_versions", []).append(dict(
            label="trumpstruth_rss", run=run.name, source_file=rec["source_file"],
            retrieved_at_utc=retrieved.get(rec["source_file"]), url=rec["trumpstruth_url"],
            text=rec["text"], own_text_part=rec["text"][:m.start()] if m else rec["text"],
            appended_context_type=ctx_type,
            appended_context_text=rec["text"][m.end():] if m else None,
            supplied_removed_flag=rec["removed"], supplied_post_type=rec["post_type"],
            published_at_utc=timeutils.iso_z(rec["published_at_utc"]), selected=False,
            note="Values supplied by trumpstruth.org; not independently verified."))
        rel["quoted_context_available"] = ctx_type is not None
        rel["quoted_context_source"] = "trumpstruth_rss" if ctx_type else None
        if own_is_repost or (rec["post_type"] == "repost" and not own_is_quote):
            rel["authorship"] = "repost_of_other_account"
        elif own_is_quote or rec["post_type"] == "quote" or ctx_type == "quoted_post":
            rel["authorship"] = "quote_with_own_comment"
        else:
            rel["authorship"] = "own_text"
        stats[f"authorship|{rel['authorship']}"] += 1
        stats[f"appended|{ctx_type}"] += 1
    return dict(run=run.name, **stats)


def add_exact_text_groups(docs):
    """Group identical non-trivial cleaned texts per actor (flag only, nothing removed)."""
    groups = defaultdict(list)
    for d in docs:
        t = re.sub(r"\s+", " ", (d["text_clean"] or "")).strip().lower()
        if len(t) >= 20:
            groups[(d["actor"]["actor_id"], t)].append(d)
    n = 0
    for (actor, t), members in groups.items():
        if len(members) > 1:
            gid = f"txt:{actor}:{short_hash(t, n=12)}"
            for d in members:
                d["related_groups"]["exact_text_group_id"] = gid
            n += 1
    return n


def _dump_jsonl(path: Path, rows):
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def _write_csv(path: Path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)


def quality_summary(docs):
    out = {}
    by = defaultdict(list)
    for d in docs:
        by[(d["source"]["source_key"], d["period"])].append(d)
    for (key, period), ds in sorted(by.items()):
        flags = Counter()
        for d in ds:
            for k, v in d["quality_flags"].items():
                if v is True:
                    flags[k] += 1
        out[f"{key}|{period}"] = dict(
            documents=len(ds),
            post_types=dict(Counter(d["relationship"]["post_type"] for d in ds)),
            media_status=dict(Counter(d["media"]["status"] for d in ds)),
            flags=dict(sorted(flags.items())),
            with_clean_steps=dict(Counter(s.split(":")[0] for d in ds for s in d["text_clean_steps"])),
            in_exact_text_group=sum(bool(d["related_groups"]["exact_text_group_id"]) for d in ds),
            archive_duplicate_rows=sum(len(d["source"].get("duplicate_rows", [])) for d in ds),
        )
    return out


def coverage(docs):
    monthly, daily = Counter(), Counter()
    for d in docs:
        key = (d["source"]["source_key"], d["actor"]["name"])
        day = d["timestamp"]["published_date"]
        monthly[key + (day[:7],)] += 1
        daily[key + (day,)] += 1
    m_rows = [dict(source_key=k[0], actor_or_publisher=k[1], month=k[2], documents=v)
              for k, v in sorted(monthly.items())]
    d_rows = [dict(source_key=k[0], actor_or_publisher=k[1], date=k[2], documents=v)
              for k, v in sorted(daily.items())]
    return m_rows, d_rows


def build(out_dir: Path | None = None, replace: bool = False) -> dict:
    out = out_dir or config.output_dir()
    if out.exists() and any(out.iterdir()) and not replace:
        raise SystemExit(f"{out} already has outputs. Use --replace to rebuild this "
                         "version (outputs are deterministic), or bump PROCESSING_VERSION.")
    out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((config.MANIFESTS / "source_manifest.json").read_text())
    entries = {e["source_key"]: e for e in manifest["sources"]}
    for e in entries.values():
        sha, _ = sources.sha256_file(config.ROOT / e["file"])
        if sha != e["sha256"]:
            raise SystemExit(f"{e['file']} changed since the manifest was built; rerun manifest.")

    social = []
    for key, src in config.SOCIAL_SOURCES.items():
        social += build_social_documents(key, src, entries[key])
    news_docs, targets, news_ann = build_news_documents(manifest["news_pilot"])
    meta_info = attach_news_metadata(news_docs)
    exp_docs, exp_targets, exp_ann, exp_info = build_expanded_news(news_docs)
    targets += exp_targets
    dev = [d for d in social if d["period"] == "development"]
    hold = [d for d in social if d["period"] == "holdout_2025"]
    version_info = merge_archive_versions(hold, {d["source_record_id"] for d in social
                                                 if d["source"]["source_key"] == "trump_truthsocial"})
    crosscheck_info = attach_crosscheck_versions(dev)
    for d in dev:
        if d["source"]["source_key"] == "musk_x":
            d["relationship"]["authorship"] = ("repost_of_other_account" if d["relationship"]["post_type"] == "repost"
                                               else "own_text_unverified")
            d["relationship"]["quoted_context_available"] = None   # unknown: archive has no quote data
    n_groups = add_exact_text_groups(dev)
    add_exact_text_groups(hold)
    dev_all = dev + news_docs + [d for d in exp_docs if d["period"] == "development"]
    hold += [d for d in exp_docs if d["period"] == "holdout_2025"]
    dev_all.sort(key=lambda d: d["document_id"])
    hold.sort(key=lambda d: d["document_id"])

    screen_ann = screen_v1_annotations(dev)
    rel_ann = relevance_v2_annotations(dev)
    annotations = sorted(news_ann + screen_ann + rel_ann + exp_ann, key=lambda a: a["annotation_id"])
    targets.sort(key=lambda t: t["target_link_id"])

    _dump_jsonl(out / "documents_development.jsonl", dev_all)
    _dump_jsonl(out / "documents_holdout_2025.jsonl", hold)
    _dump_jsonl(out / "document_targets.jsonl", targets)
    _dump_jsonl(out / "annotations.jsonl", annotations)
    (out / "quality_summary.json").write_text(
        json.dumps(quality_summary(dev_all + hold), indent=2, ensure_ascii=False) + "\n")
    m_rows, d_rows = coverage(dev_all)
    _write_csv(out / "coverage_monthly.csv", m_rows)
    _write_csv(out / "coverage_daily.csv", d_rows)

    counts = dict(
        documents_development=len(dev_all),
        documents_development_by_source=dict(Counter(d["source"]["source_key"] for d in dev_all)),
        documents_holdout_2025=len(hold),
        documents_holdout_2025_by_source=dict(Counter(d["source"]["source_key"] for d in hold)),
        social_records_outside_study_not_standardised=sum(
            1 for d in social if d["period"] == "outside_study_period"),
        document_targets=len(targets),
        annotations=len(annotations),
        annotations_by_method=dict(Counter(a["method_id"] for a in annotations)),
        annotations_by_method_version=dict(Counter(f"{a['method_id']}|{a['method_version']}" for a in annotations)),
        exact_text_groups_development=n_groups,
        news_page_metadata=meta_info,
        archive_version_merge=version_info,
        expanded_news=exp_info,
        trumpstruth_versions=crosscheck_info,
        expanded_news_outside_study=sum(1 for d in exp_docs if d["period"] not in ("development", "holdout_2025")),
    )
    info = dict(processing_version=config.PROCESSING_VERSION,
                schema_version=config.SCHEMA_VERSION,
                inputs={k: dict(file=e["file"], sha256=e["sha256"]) for k, e in entries.items()}
                | {"news_pilot": dict(file=manifest["news_pilot"]["file"],
                                      sha256=manifest["news_pilot"]["sha256"])},
                counts=counts,
                files={p.name: sources.sha256_file(p)[0] for p in sorted(out.glob("*.jsonl"))})
    (out / "build_info.json").write_text(json.dumps(info, indent=2) + "\n")
    return info


def main(argv=None):
    argv = argv or []
    info = build(replace="--replace" in argv)
    print(json.dumps(info["counts"], indent=2))
