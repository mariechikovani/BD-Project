"""Compact input CSVs: the starting point of the text pipeline.

`data/input/*.csv` hold every collected record the pipeline uses (2023-2025),
with the source fields needed for cleaning, relevance, sentiment and MongoDB.
`data/input/input_manifest.csv` records each file's rows, SHA-256 and origin.

    python src/run_text_pipeline.py inputs build    # (maintainers) rebuild CSVs from raw downloads
    python src/run_text_pipeline.py inputs check    # verify CSV checksums against the manifest

The raw downloads (third-party archives, HTML/JSON pages) stay outside Git; the
collectors that produced them remain in src/text_pipeline/collect_*.py.
"""
import csv
import hashlib
import json
import sys
from pathlib import Path

from . import config

INPUT = config.ROOT / "data/input"
csv.field_size_limit(sys.maxsize)

FILES = {
    "musk": "social_musk_x_2023_2025.csv",
    "trump": "social_trump_truthsocial_2023_2025.csv",
    "trump_cnn": "social_trump_truthsocial_cnn_copy_2025.csv",
    "trumpstruth": "social_trump_trumpstruth_crosscheck_2023_2024.csv",
    "pilot_meta": "news_pilot_page_metadata.csv",
    "ars": "news_ars_technica_2023_2025.csv",
    "newsbtc": "news_newsbtc_2023_2024.csv",          # split by period: GitHub 100 MB file limit
    "newsbtc_2025": "news_newsbtc_2025.csv",
    "official": "official_documents_2023_2025.csv",
}
PILOT_LABELS = "sentiment_pilot/data/approved_labels.csv"   # existing input, unchanged


def path(key):
    return INPUT / FILES[key]


def read(key):
    keys = [key] + ([f"{key}_2025"] if f"{key}_2025" in FILES else [])
    rows = []
    for k in keys:
        with path(k).open(encoding="utf-8", newline="") as f:
            rows += list(csv.DictReader(f))
    return rows


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _write(name, rows, fields=None):
    INPUT.mkdir(parents=True, exist_ok=True)
    fields = fields or list(rows[0])
    with (INPUT / name).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader(); w.writerows(rows)
    return len(rows)


def build():
    from datetime import datetime, timezone
    from . import timeutils
    manifest = []
    in_window = lambda dt: datetime(2023, 1, 1, tzinfo=timezone.utc) <= dt < datetime(2026, 1, 1, tzinfo=timezone.utc)
    # 1. Musk: original columns, 2023-2025 rows only
    src = config.RAW_SOCIAL / "elonmusk-all-tweets.csv"
    with src.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames
        rows = [r for r in reader if in_window(timeutils.parse_musk(r["Date"])["published_at_utc"])]
    n = _write(FILES["musk"], rows, cols)
    manifest.append(dict(file=FILES["musk"], rows=n, derived_from="data/raw/social/elonmusk-all-tweets.csv "
                         "(github.com/cmj/elontweets)", original_sha256=_sha(src),
                         note="original columns; rows dated 2023-01-01..2025-12-31 UTC"))
    # 2. Trump original archive and 3. CNN copy (media list kept as JSON text)
    def trump_rows(p):
        out = []
        for r in json.loads(Path(p).read_bytes()):
            if in_window(timeutils.parse_iso_utc(r["created_at"])["published_at_utc"]):
                out.append({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v) for k, v in r.items()})
        return out
    tcols = ["id", "created_at", "content", "url", "media", "replies_count", "reblogs_count", "favourites_count"]
    src = config.RAW_SOCIAL / "truth_archive.json"
    n = _write(FILES["trump"], trump_rows(src), tcols)
    manifest.append(dict(file=FILES["trump"], rows=n, derived_from="data/raw/social/truth_archive.json "
                         "(github.com/stiles/trump-truth-social-archive)", original_sha256=_sha(src),
                         note="original fields; media as JSON text; 2023-2025"))
    cnn = sorted(config.ROOT.glob(config.ARCHIVE_VERSIONS["trump_truthsocial"]["glob"]))[-1]
    prov = json.loads((cnn.parent / "provenance.json").read_text())
    rows = [r for r in trump_rows(cnn) if r["created_at"][:4] == "2025"]
    n = _write(FILES["trump_cnn"], rows, tcols)
    manifest.append(dict(file=FILES["trump_cnn"], rows=n, derived_from=prov["url"], original_sha256=prov["sha256"],
                         note=f"newer copy retrieved {prov['retrieved_at_utc']}; 2025 rows only (holdout merge)"))
    # 4. trumpstruth.org cross-check items (2023-2024 window)
    from . import crosscheck_trumpstruth as cc
    run = sorted(p for p in cc.BASE.glob("*/") if p.is_dir())[-1]
    retrieved = {}
    for line in (run / "fetch_log.jsonl").open():
        e = json.loads(line)
        if e.get("file"):
            retrieved[e["file"]] = e["retrieved_at_utc"]
    rows = []
    for oid, it in sorted(cc.parse_run(run).items()):
        rows.append(dict(original_id=oid, original_url=it["original_url"], trumpstruth_url=it["trumpstruth_url"],
                         pub_date_raw=it["pub_date_raw"], published_at_utc=timeutils.iso_z(it["published_at_utc"]),
                         post_type=it["post_type"], removed=it["removed"], text=it["text"],
                         media_urls=json.dumps(it["media_urls"]), source_file=it["source_file"],
                         retrieved_at_utc=retrieved.get(it["source_file"])))
    n = _write(FILES["trumpstruth"], rows)
    manifest.append(dict(file=FILES["trumpstruth"], rows=n, derived_from=f"trumpstruth.org RSS run {run.name}",
                         original_sha256="", note="values supplied by trumpstruth.org; cross-check/context only"))
    # 5. pilot page metadata
    meta = sorted((config.PROCESSED_TEXT / "news_metadata").glob(f"{config.NEWS_METADATA_RUN}/news_page_metadata.csv"))[0]
    rows = list(csv.DictReader(meta.open(encoding="utf-8")))
    n = _write(FILES["pilot_meta"], rows)
    manifest.append(dict(file=FILES["pilot_meta"], rows=n, derived_from=f"article pages fetched {config.NEWS_METADATA_RUN}",
                         original_sha256="", note="current-page publication metadata for the 176 pilot articles"))
    # 6. Ars Technica systematic collection (no body text)
    ars = config.PROCESSED_TEXT / "news_collection/ars_technica/ars-sitemap-1.0/articles.jsonl"
    rows = []
    for line in ars.open(encoding="utf-8"):
        r = json.loads(line)
        r.pop("body_text", None)
        rows.append({k: (";".join(v) if isinstance(v, list) else v) for k, v in r.items()})
    n = _write(FILES["ars"], rows)
    manifest.append(dict(file=FILES["ars"], rows=n, derived_from="Ars Technica sitemaps + article pages (ars-sitemap-1.0)",
                         original_sha256="", note="headline, description, timestamps, eligibility; body text not included"))
    # 7./8. expansion sources from the standardised records
    exp = config.PROCESSED_TEXT / "text-expansion-1.0"
    news, official = [], []
    for fname in ("documents_development.jsonl", "documents_holdout_2025.jsonl"):
        for line in (exp / fname).open(encoding="utf-8"):
            d = json.loads(line)
            row = dict(source_key=d["source"]["source_key"], record_id=d["source_record_id"], url=d["source_url"],
                       title=d["title"], lede=d.get("lede") or "",
                       published_original=d["timestamp"]["original"], published_at_utc=d["timestamp"]["published_at_utc"] or "",
                       published_date=d["timestamp"]["published_date"] or "", precision=d["timestamp"]["precision"],
                       modified_at_utc=d["timestamp"]["modified_at_utc"] or "",
                       retrieved_at_utc=d["timestamp"]["retrieved_at_utc"] or "", language=d["language"],
                       categories=";".join(d.get("categories", [])),
                       outbound_official_links=";".join(d.get("outbound_official_links", [])),
                       release_number=d.get("release_number", ""), time_source=d.get("time_source", ""),
                       raw_file=d["source"]["raw_file"], raw_sha256=d["source"]["raw_sha256"] or "")
            if d["source"]["source_key"] == "newsbtc":
                news.append(row)
            else:
                row["body_first_4000"] = (d.get("body_text") or "")[:4000]
                official.append(row)
    news.sort(key=lambda r: int(r["record_id"]))
    official.sort(key=lambda r: (r["source_key"], r["record_id"]))
    for key, keep in (("newsbtc", lambda r: r["published_date"] < "2025"), ("newsbtc_2025", lambda r: r["published_date"] >= "2025")):
        n = _write(FILES[key], [r for r in news if keep(r)])
        manifest.append(dict(file=FILES[key], rows=n, derived_from="NewsBTC WordPress REST API (all pages)",
                             original_sha256="", note="headline + full excerpt (lede); body text not included"))
    n = _write(FILES["official"], official)
    manifest.append(dict(file=FILES["official"], rows=n, derived_from="Kraken API, SEC/CFTC newsroom pages, "
                         "Ethereum Foundation/Vitalik/Bitcoin Core feeds", original_sha256="",
                         note="headline, lede, first 4000 characters of body"))
    for m in manifest:
        m["sha256"] = _sha(INPUT / m["file"])
    _write("input_manifest.csv", manifest, ["file", "rows", "sha256", "derived_from", "original_sha256", "note"])
    return manifest


def check():
    rows = list(csv.DictReader((INPUT / "input_manifest.csv").open(encoding="utf-8")))
    bad = [r["file"] for r in rows if _sha(INPUT / r["file"]) != r["sha256"]]
    return dict(files=len(rows), checksum_mismatches=bad)


def main(argv=None):
    cmd = (argv or ["check"])[0]
    print(json.dumps(build() if cmd == "build" else check(), indent=2))
