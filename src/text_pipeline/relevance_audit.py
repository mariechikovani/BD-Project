"""Relevance audit materials (diagnosis step; no new collection, no sentiment).

    python src/run_text_pipeline.py relevance-audit

Writes data/review/relevance_audit_v1/:
  A_explicit_crypto_44.xlsx      every post routed explicit_crypto_text (census)
  B_unresolved_cue_152.xlsx      every other post with a crypto cue (census)
  C_excluded_sample.xlsx         stratified random sample of NO-cue posts:
                                 actor x year strata, seed recorded, with N_h, n_h,
                                 inclusion probability and weight per row
  audit_manifest.json            populations, seed, sample design, file checksums
  *.csv                          the same tables as plain text

Every row shows the exact archived text, URL, UTC time, actor, authorship
(own / repost / quote), proposed target (rule output only), missing-context
flags, and - where trumpstruth.org supplies it - the quoted/reposted text in a
SEPARATE column labelled with its source. Nothing is inferred for unseen
images, links or parent posts. Review columns ask only about relevance and
target; sentiment is deliberately absent.
"""
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict

from . import config
from .review_sample import build_groups

SEED = 20261102
PER_STRATUM = 50          # 4 strata (actor x year) -> 200 excluded posts
OUT = config.ROOT / "data/review/relevance_audit_v1"
REVIEW_COLS = ["R_crypto_related (yes/no/unclear)", "R_target (BTC/ETH/DOGE_COIN/NFT_COLLECTIBLES/"
               "crypto_general/other_crypto_asset/not_crypto/unclear)", "R_needs_missing_context (yes/no)",
               "R_reviewer", "R_notes"]


def _jsonl(path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def _row(d, a, group, extra=None):
    rel = d["relationship"]
    tv = next((v for v in d.get("source_versions", []) if v["label"] == "trumpstruth_rss"), None)
    text = d["text_original"] or ""
    flags = []
    if rel["post_type"] == "reply_or_mention":
        flags.append("reply/mention: parent post not in archive")
    if rel.get("authorship") == "repost_of_other_account":
        flags.append("pure repost: words are another account's")
    if rel.get("authorship") == "quote_with_own_comment":
        flags.append("quote: quoted post not in our archive")
    if d["media"]["status"] == "present":
        flags.append(f"{d['media']['count']} media item(s) not viewed")
    if d["media"]["status"] == "unknown_not_in_archive":
        flags.append("media unknown (archive has no media field)")
    if "http" in text:
        flags.append("contains link (not opened)")
    if d["quality_flags"].get("suspected_truncation"):
        flags.append("suspected truncation (ends with …)")
    if d["quality_flags"].get("blank_text"):
        flags.append("no text")
    row = dict(
        document_id=d["document_id"], actor=d["actor"]["name"], platform=d["source"]["platform_name"],
        published_at_utc=d["timestamp"]["published_at_utc"], year=d["timestamp"]["published_at_utc"][:4],
        source_url=d["source_url"], authorship=rel.get("authorship"), post_type_heuristic=rel["post_type"],
        exact_archived_text=text, cleaned_text=d["text_clean"],
        archived_context_source="trumpstruth.org RSS (separate collection)" if tv and tv["appended_context_type"] else "",
        archived_context_type=tv["appended_context_type"] if tv and tv["appended_context_type"] else "",
        archived_context_text_NOT_actor_words=(tv["appended_context_text"] or "") if tv and tv["appended_context_type"] else "",
        missing_context_flags="; ".join(flags),
        rule_route=a["label"], rule_terms_body="; ".join(a.get("explicit_terms_body", [])),
        rule_ambiguous_terms="; ".join(a.get("ambiguous_terms", [])),
        proposed_target_rule_only="; ".join(a.get("target_candidates", [])),
        related_group=group)
    row.update(extra or {})
    row.update({c: "" for c in REVIEW_COLS})
    return row


def _xlsx(path, rows, title):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    head = list(rows[0])
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append([None] * len(head))
        for j, k in enumerate(head, 1):
            cell = ws.cell(row=ws.max_row, column=j)
            cell.value = r[k] if r[k] is not None else ""
            if isinstance(r[k], str):
                cell.data_type = "s"      # never interpreted as a formula
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    widths = dict(exact_archived_text=70, archived_context_text_NOT_actor_words=50, missing_context_flags=35,
                  source_url=30, document_id=24)
    for j, k in enumerate(head, 1):
        ws.column_dimensions[ws.cell(row=1, column=j).column_letter].width = widths.get(k, 16)
    ws.freeze_panes = "B2"
    wb.save(path)


def _csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)


def build():
    out = config.output_dir()
    v2 = {a["document_id"]: a for a in _jsonl(out / "annotations.jsonl")
          if a["method_id"] == "crypto_relevance_routing"}
    docs = {d["document_id"]: d for d in _jsonl(out / "documents_development.jsonl")
            if d["doc_type"] == "social_post"}
    groups = build_groups(docs)
    A = sorted((k for k, a in v2.items() if a["label"] == "explicit_crypto_text"),
               key=lambda k: docs[k]["timestamp"]["published_at_utc"])
    B = sorted((k for k, a in v2.items() if a["cue_present"] and a["label"] != "explicit_crypto_text"),
               key=lambda k: (v2[k]["label"], docs[k]["timestamp"]["published_at_utc"]))
    strata = defaultdict(list)
    for k, a in v2.items():
        if not a["cue_present"]:
            d = docs[k]
            strata[(d["actor"]["actor_id"], d["timestamp"]["published_at_utc"][:4])].append(k)
    rng = random.Random(SEED)
    C, design = [], {}
    for key in sorted(strata):
        pool = sorted(strata[key])
        n = min(PER_STRATUM, len(pool))
        picked = rng.sample(pool, n)
        design[f"{key[0]}|{key[1]}"] = dict(N_h=len(pool), n_h=n, inclusion_probability=n / len(pool),
                                            weight=len(pool) / n)
        C += [(k, key, len(pool), n) for k in picked]
    OUT.mkdir(parents=True, exist_ok=True)
    rows_A = [_row(docs[k], v2[k], groups[k]) for k in A]
    rows_B = [_row(docs[k], v2[k], groups[k]) for k in B]
    rows_C = [_row(docs[k], v2[k], groups[k], dict(stratum=f"{key[0]}|{key[1]}", N_h=N, n_h=n,
                                                  inclusion_probability=round(n / N, 6), weight=round(N / n, 3)))
              for k, key, N, n in sorted(C, key=lambda x: (x[1], docs[x[0]]["timestamp"]["published_at_utc"]))]
    files = {}
    for name, rows, title in [("A_explicit_crypto_44", rows_A, "explicit_crypto"),
                              ("B_unresolved_cue_152", rows_B, "unresolved_cue"),
                              ("C_excluded_sample", rows_C, "excluded_sample")]:
        _csv(OUT / f"{name}.csv", rows)
        _xlsx(OUT / f"{name}.xlsx", rows, title)
        files[name] = dict(rows=len(rows), csv_sha256=hashlib.sha256((OUT / f"{name}.csv").read_bytes()).hexdigest())
    manifest = dict(
        purpose="Diagnose relevance coverage before any new collection. Relevance only; no sentiment.",
        processing_version=config.PROCESSING_VERSION, relevance_method="crypto_relevance_routing 2.1",
        populations=dict(development_social_posts=len(v2), explicit_crypto=len(A), unresolved_cue=len(B),
                         no_cue=sum(len(v) for v in strata.values()),
                         by_actor_year_no_cue={f"{k[0]}|{k[1]}": len(v) for k, v in sorted(strata.items())}),
        excluded_sample=dict(seed=SEED, per_stratum=PER_STRATUM, design=design,
                             note=("Simple random sample within each actor x year stratum. Weighted estimates use "
                                   "weight = N_h / n_h. A small audit cannot establish high recall: with 0 hits in "
                                   "50 posts the 95% upper bound for that stratum's miss rate is about 6%.")),
        related_events=dict(explicit_posts=len(A), distinct_related_groups=len({groups[k] for k in A})),
        files=files, review_columns=REVIEW_COLS)
    (OUT / "audit_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main(argv=None):
    print(json.dumps(build(), indent=2))
