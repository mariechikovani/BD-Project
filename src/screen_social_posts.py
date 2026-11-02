"""Screen local archives for review; does not infer relevance or sentiment.

Place in BD-Project/src/ and run: python src/screen_social_posts.py
Requires only Python's standard library. Raw archives are never modified.
"""
import csv
import hashlib
import html
import json
import random
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

SEED = 42
START = datetime(2023, 1, 1, tzinfo=timezone.utc)
END = datetime(2025, 1, 1, tzinfo=timezone.utc)
PATTERN = (
    r"\b(?:bitcoins?|bitcoiners?|btc|ethereum|ether|eth|"
    r"crypto(?:currency|currencies)?|blockchain|nfts?|dogecoin|doge|"
    r"digital\s+(?:assets?|currenc(?:y|ies)|trading\s+cards?)|"
    r"cbdcs?|stablecoins?|tokeni[sz](?:ation|ed)|"
    r"world\s*liberty(?:\s*financial)?|worldlibertyfi|wlfi|"
    r"defi|decentralized\s+finance)\b"
)
KEYWORDS = re.compile(PATTERN, re.I)
FIELDS = [
    "observation_id", "actor", "platform", "post_id", "published_utc",
    "timestamp_original", "quarter", "text_original", "source_url",
    "source_file", "source_row", "matched_terms", "match_outside_handles_urls",
    "starts_with_mention", "text_repost_marker", "has_media_metadata",
    "blank_text", "possible_encoding_issue", "doge_ambiguous",
    "post_type_verification", "sample_role", "crypto_relevance",
    "sentiment_target", "sentiment_label", "story_group_id", "review_notes",
]


def write_csv(path, rows, fields):
    with path.open("x", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def screen(root):
    raw = root / "data/raw/social"
    sources = [
        ("Elon Musk", "X", raw / "elonmusk-all-tweets.csv"),
        ("Donald Trump", "Truth Social", raw / "truth_archive.json"),
    ]
    for _, _, path in sources:
        if not path.is_file():
            raise SystemExit(f"Missing archive: {path}")

    candidates, nonmatches, provenance = [], [], []
    coverage = defaultdict(lambda: dict(archive_rows=0, keyword_candidates=0,
                                      blank_text_rows=0, media_metadata_rows=0))
    for actor, platform, path in sources:
        payload = path.read_bytes()
        if platform == "X":
            with path.open(encoding="utf-8-sig", newline="") as f:
                records = list(csv.DictReader(f))
            required = {"Id", "Date", "Text", "Url"}
        else:
            records = json.loads(payload)
            required = {"id", "created_at", "content", "url"}
        if not isinstance(records, list) or not records:
            raise ValueError(f"Expected a nonempty list of records: {path.name}")
        seen, pilot_count = set(), 0
        for number, record in enumerate(records, 1):
            if not required.issubset(record):
                raise ValueError(f"Missing required fields: {path.name}, record {number}")
            if platform == "X":
                post_id, date, text, url = (record[k] for k in ["Id", "Date", "Text", "Url"])
                published = datetime.strptime(date, "%a %b %d %H:%M:%S UTC %Y").replace(tzinfo=timezone.utc)
                media = "unknown"  # This CSV lacks structured media metadata.
            else:
                post_id, date, text, url = (record[k] for k in ["id", "created_at", "content", "url"])
                published = datetime.fromisoformat(date.replace("Z", "+00:00"))
                if published.tzinfo is None:
                    raise ValueError("Timestamp has no timezone")
                published = published.astimezone(timezone.utc)
                media = bool(record.get("media"))
            if not START <= published < END:
                continue
            if not isinstance(text, str) or not isinstance(url, str):
                raise ValueError(f"Invalid text/URL: {path.name}, record {number}")
            post_id = str(post_id)
            if not post_id.isdigit() or post_id in seen:
                raise ValueError(f"Invalid or duplicate pilot ID: {path.name}, {post_id}")
            seen.add(post_id)
            pilot_count += 1
            quarter = f"{published.year}Q{(published.month - 1)//3 + 1}"
            month = published.strftime("%Y-%m")
            # Decoding entities/removing markup is for screening only; retain exact archive text.
            searchable = html.unescape(re.sub(r"<[^>]*>", " ", text))
            body = re.sub(r"https?://\S+|(?<!\w)@\w+", " ", searchable)
            terms = sorted({m.group(0).lower() for m in KEYWORDS.finditer(searchable)})
            stats = coverage[(actor, platform, month)]
            stats["archive_rows"] += 1
            stats["keyword_candidates"] += bool(terms)
            stats["blank_text_rows"] += not bool(searchable.strip())
            stats["media_metadata_rows"] += media is True
            row = dict.fromkeys(FIELDS, "")
            row.update(
                observation_id=f"{platform}:{post_id}", actor=actor, platform=platform,
                post_id=post_id, published_utc=published.isoformat().replace("+00:00", "Z"),
                timestamp_original=date, quarter=quarter, text_original=text,
                source_url=url, source_file=path.name, source_row=number,
                matched_terms="; ".join(terms),
                match_outside_handles_urls=bool(KEYWORDS.search(body)),
                starts_with_mention=searchable.lstrip().startswith("@"),
                text_repost_marker=bool(re.match(r"^\s*(?:RT\b|ReTruth\b)", searchable, re.I)),
                has_media_metadata=media, blank_text=not bool(searchable.strip()),
                possible_encoding_issue=any(s in text for s in ["\ufffd", "â", "Ã", "\x80"]),
                doge_ambiguous=bool(re.search(r"\bdoge\b", searchable, re.I)),
                post_type_verification="unverified_from_archive",
                sample_role="keyword_candidate" if terms else "nonmatch_audit",
            )
            (candidates if terms else nonmatches).append(row)
        provenance.append(dict(
            actor=actor, platform=platform, filename=path.name,
            sha256=hashlib.sha256(payload).hexdigest(), bytes=len(payload),
            full_archive_rows=len(records), pilot_rows=pilot_count,
            original_download_time_utc=None,
        ))

    # A reproducible diagnostic sample to inspect missed references, not a sentiment test set.
    groups = defaultdict(list)
    for row in nonmatches:
        groups[(row["actor"], row["quarter"])].append(row)
    rng = random.Random(SEED)
    audit = []
    for key in sorted(groups):
        group = sorted(groups[key], key=lambda r: r["post_id"])
        audit.extend(rng.sample(group, min(5, len(group))))
    candidates.sort(key=lambda r: (r["actor"], r["published_utc"], r["post_id"]))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    out = root / "data/processed/social" / f"screen_{stamp}"
    out.mkdir(parents=True, exist_ok=False)
    write_csv(out / "keyword_candidates.csv", candidates, FIELDS)
    write_csv(out / "nonmatch_audit.csv", audit, FIELDS)
    summaries = []
    for actor, platform, _ in sources:
        for year in [2023, 2024]:
            for month in range(1, 13):
                label = f"{year}-{month:02d}"
                stats = coverage[(actor, platform, label)]
                summaries.append(dict(actor=actor, platform=platform, month=label, **stats,
                                      archive_completeness="unknown"))
    write_csv(out / "monthly_coverage.csv", summaries, list(summaries[0]))
    manifest = dict(
        script_version="1.0", run_utc=stamp, seed=SEED,
        start_inclusive=START.isoformat(), end_exclusive=END.isoformat(),
        keyword_regex=PATTERN, sources=provenance,
        candidate_rows=len(candidates), nonmatch_audit_rows=len(audit),
        notes=[
            "Keywords identify review candidates, not confirmed crypto relevance or sentiment.",
            "DOGE can mean government activity; handles/URLs alone can trigger a match.",
            "Reply/repost flags are text heuristics; absence does not establish an original post.",
            "No archive completeness, original headline/text version, or author attribution guarantee.",
            "Blank/media-only posts remain unassessed; no neutral labels are inferred.",
            "Engagement counts are excluded because their historical availability is unknown.",
            "Nonmatch audit: up to five random records per actor-quarter, seed 42.",
            "CSV text is untrusted input: import text columns as text, not executable spreadsheet formulas.",
        ],
    )
    with (out / "screening_manifest.json").open("x", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"Saved four files to: {out}")
    for source in provenance:
        n = sum(row["actor"] == source["actor"] for row in candidates)
        print(f"{source['actor']}: {source['pilot_rows']} pilot archive rows; {n} keyword candidates")
    print(f"Nonmatching posts selected for recall audit: {len(audit)}")
    print("No relevance or sentiment labels have been assigned. 2025 was excluded.")


if __name__ == "__main__":
    screen(Path(__file__).resolve().parents[1])
