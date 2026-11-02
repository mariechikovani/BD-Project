"""Step 1: source manifest, checksums and duplicate-ID reconciliation.

Writes (small files, safe to commit):
  data/manifests/text/source_manifest.json
  data/manifests/text/archive_monthly_counts.csv
  data/manifests/text/duplicate_source_ids.csv
"""
import csv
import json
from collections import Counter, defaultdict

from . import config, sources, timeutils


def _month_range(first: str, last: str):
    y, m = map(int, first.split("-"))
    ly, lm = map(int, last.split("-"))
    while (y, m) <= (ly, lm):
        yield f"{y}-{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def _input_sha(name):
    p = config.ROOT / "data/input/input_manifest.csv"
    for r in csv.DictReader(p.open(encoding="utf-8")):
        if r["file"] == name:
            return r["sha256"]
    return None


def build_social_manifest(source_key: str, src: dict) -> tuple[dict, list, list]:
    sha, size = sources.sha256_file(src["path"])
    rows = sources.read_records(src)
    field_counts = Counter(k for r in rows for k in r["record"])
    by_id = defaultdict(list)
    months, periods, parse_failures = Counter(), Counter(), []
    stamps = []
    for r in rows:
        core = sources.core_fields(src["platform"], r["record"])
        by_id[core["source_record_id"]].append((r, core))
        try:
            ts = core["parse"](core["timestamp_original"])
        except timeutils.TimestampError as exc:
            parse_failures.append(dict(source_row=r["source_row"], error=str(exc)))
            continue
        dt = ts["published_at_utc"]
        stamps.append(dt)
        months[dt.strftime("%Y-%m")] += 1
        periods[timeutils.period_for(dt)] += 1

    dup_rows = []
    dup_groups = Counter()
    for rid, items in by_id.items():
        if len(items) < 2:
            continue
        first = items[0][1]
        identical = all(c["text_original"] == first["text_original"]
                        and c["timestamp_original"] == first["timestamp_original"]
                        for _, c in items[1:])
        full_identical = all(r["record"] == items[0][0]["record"] for r, _ in items[1:])
        dup_groups["identical_text_and_time" if identical else "conflicting_text_or_time"] += 1
        for r, c in items:
            ts = c["parse"](c["timestamp_original"])["published_at_utc"]
            dup_rows.append(dict(
                source_key=source_key, source_record_id=rid, source_row=r["source_row"],
                copies=len(items), timestamp_original=c["timestamp_original"],
                period=timeutils.period_for(ts),
                same_text_and_time_as_first=identical, whole_record_identical=full_identical,
                text_original=c["text_original"]))

    month_rows = []
    first_m, last_m = min(months), max(months)
    for month in _month_range(first_m, last_m):
        month_rows.append(dict(
            source_key=source_key, month=month, archive_records=months.get(month, 0),
            month_status=("partial_first_month" if month == first_m else
                          "partial_last_month" if month == last_m else "full_month_in_range")))

    entry = dict(
        source_key=source_key,
        file=str(src["path"].relative_to(config.ROOT)),
        format=src["format"],
        bytes=size,
        sha256=sha,
        original_archive=src.get("original_archive"),
        original_archive_sha256=src["recorded_sha256"],
        input_manifest_sha256=_input_sha(src["path"].name),
        checksum_matches_input_manifest=sha == _input_sha(src["path"].name),
        collection=src["collection"],
        collection_url=src["collection_url"],
        platform=src["platform_name"],
        actor=src["actor_name"],
        retrieval_time_utc=None,
        retrieval_time_note=("Original download time not recorded; file modification "
                             "time on the Mac is not treated as retrieval time."),
        coverage_claim=("Third-party archive as downloaded. Observed records only; "
                        "not a verified complete history of the account."),
        records_total=len(rows),
        unique_source_ids=len(by_id),
        duplicate_id_groups=sum(dup_groups.values()),
        duplicate_id_group_types=dict(dup_groups),
        timestamp_parse_failures=len(parse_failures),
        earliest_published_utc=timeutils.iso_z(min(stamps)),
        latest_published_utc=timeutils.iso_z(max(stamps)),
        records_by_period=dict(sorted(periods.items())),
        fields_present=dict(field_counts),
    )
    return entry, month_rows, dup_rows


def build_news_pilot_manifest() -> dict:
    sha, size = sources.sha256_file(config.NEWS_PILOT_LABELS)
    with config.NEWS_PILOT_LABELS.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    dates = sorted(r["publication_date"] for r in rows)
    return dict(
        source_key="news_pilot",
        file=str(config.NEWS_PILOT_LABELS.relative_to(config.ROOT)),
        format="csv", bytes=size, sha256=sha,
        collection="News pilot: company-headline observations (The Guardian, Ars Technica)",
        records_total=len(rows),
        unique_item_ids=len({r["item_id"] for r in rows}),
        unique_articles=len({r["article_id"] for r in rows}),
        unique_story_groups=len({r["story_group_id"] for r in rows}),
        by_publisher=dict(Counter(r["publisher"] for r in rows)),
        by_ticker=dict(Counter(r["ticker"] for r in rows)),
        earliest_publication_date=dates[0], latest_publication_date=dates[-1],
        timestamp_precision="date (no time of day or timezone in source)",
        coverage_claim=("Pilot sample drawn from a larger candidate pool that is not "
                        "currently available; not a complete population of articles."),
    )


def write_manifest() -> dict:
    config.MANIFESTS.mkdir(parents=True, exist_ok=True)
    entries, months, dups = [], [], []
    for key, src in config.SOCIAL_SOURCES.items():
        e, m, d = build_social_manifest(key, src)
        entries.append(e); months += m; dups += d
    manifest = dict(
        manifest_version="1", processing_version=config.PROCESSING_VERSION,
        sources=entries, news_pilot=build_news_pilot_manifest(),
    )
    (config.MANIFESTS / "source_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _write_csv(config.MANIFESTS / "archive_monthly_counts.csv", months)
    _write_csv(config.MANIFESTS / "duplicate_source_ids.csv", dups)
    return manifest


def _write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        if not rows:
            f.write("")
            return
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)


def main(argv=None):
    m = write_manifest()
    for e in m["sources"]:
        print(e["source_key"], e["records_total"], "checksum ok" if e["checksum_matches_input_manifest"]
              else "CHECKSUM DIFFERS", e["records_by_period"], "dup groups", e["duplicate_id_group_types"])
