"""Download a newer copy of a third-party archive and compare it with ours.

The original files in data/raw/social/ are never replaced. Each download goes
to data/raw/social/versions/<retrieval_utc>_<label>/ with a provenance file
recording the URL, HTTP headers, genuine retrieval time and checksum.

Usage:
  python -m text_pipeline.archive_versions download <label> <url> <filename>
  python -m text_pipeline.archive_versions compare-truth <old.json> <new.json> <out_dir>
"""
import csv
import hashlib
import json
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import config, timeutils

UA = "BD-Project-university-research/1.0 (archive version check)"


def download(label: str, url: str, filename: str) -> Path:
    started = datetime.now(timezone.utc)
    out = config.RAW_SOCIAL / "versions" / f"{started.strftime('%Y%m%dT%H%M%SZ')}_{label}"
    out.mkdir(parents=True, exist_ok=False)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as resp:
        body = resp.read()
        headers = {k: v for k, v in resp.headers.items()
                   if k.lower() in ("last-modified", "etag", "content-length", "content-type")}
        status = resp.status
    (out / filename).write_bytes(body)
    prov = dict(label=label, url=url, http_status=status, response_headers=headers,
                retrieved_at_utc=timeutils.iso_z(started), file=filename, bytes=len(body),
                sha256=hashlib.sha256(body).hexdigest(),
                note=("Third-party copy as served at retrieval time. Server Last-Modified is "
                      "the publisher's update time, not a publication time for any post."))
    (out / "provenance.json").write_text(json.dumps(prov, indent=2) + "\n")
    print(json.dumps(prov, indent=2))
    return out / filename


def _truth_index(path: Path):
    recs = json.loads(Path(path).read_bytes())
    idx, dups = {}, Counter()
    for r in recs:
        rid = str(r["id"])
        if rid in idx:
            dups[rid] += 1
            continue
        idx[rid] = r
    return recs, idx, dups


def _month(r):
    return timeutils.parse_iso_utc(r["created_at"])["published_at_utc"].strftime("%Y-%m")


def compare_truth(old_path, new_path, out_dir) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    old_recs, old, old_d = _truth_index(old_path)
    new_recs, new, new_d = _truth_index(new_path)
    shared = old.keys() & new.keys()
    changed = Counter()
    change_rows = []
    for rid in sorted(shared):
        a, b = old[rid], new[rid]
        diffs = [k for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)]
        content_fields = [k for k in diffs if k in ("content", "created_at", "url", "media")]
        for k in diffs:
            changed[k] += 1
        if content_fields:
            change_rows.append(dict(id=rid, changed_fields=";".join(content_fields),
                                    old_created_at=a.get("created_at"), new_created_at=b.get("created_at"),
                                    old_content=a.get("content"), new_content=b.get("content")))
    months = Counter()
    for rid in old.keys() - new.keys():
        months[(_month(old[rid]), "only_in_old")] += 1
    for rid in new.keys() - old.keys():
        months[(_month(new[rid]), "only_in_new")] += 1
    for rid in shared:
        months[(_month(old[rid]), "shared")] += 1
    month_rows = []
    for m in sorted({k[0] for k in months}):
        month_rows.append(dict(month=m, shared=months[(m, "shared")],
                               only_in_old=months[(m, "only_in_old")],
                               only_in_new=months[(m, "only_in_new")],
                               period=timeutils.period_for(None, m + "-01")))
    with (out_dir / "monthly_version_comparison.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(month_rows[0])); w.writeheader(); w.writerows(month_rows)
    if change_rows:
        with (out_dir / "changed_shared_records.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(change_rows[0])); w.writeheader(); w.writerows(change_rows)

    def period_counts(ids, idx):
        return dict(Counter(timeutils.period_for(timeutils.parse_iso_utc(idx[i]["created_at"])["published_at_utc"]) for i in ids))

    report = dict(
        old_file=str(old_path), new_file=str(new_path),
        old_records=len(old_recs), new_records=len(new_recs),
        old_duplicate_ids=sum(old_d.values()), new_duplicate_ids=sum(new_d.values()),
        shared_ids=len(shared), only_in_old=len(old.keys() - new.keys()),
        only_in_new=len(new.keys() - old.keys()),
        only_in_old_by_period=period_counts(old.keys() - new.keys(), old),
        only_in_new_by_period=period_counts(new.keys() - old.keys(), new),
        shared_records_with_field_changes=dict(changed),
        shared_records_with_content_time_url_or_media_changes=len(change_rows),
        fields_old=sorted({k for r in old_recs for k in r}),
        fields_new=sorted({k for r in new_recs for k in r}),
        new_min_created_at=min(r["created_at"] for r in new_recs),
        new_max_created_at=max(r["created_at"] for r in new_recs),
    )
    (out_dir / "version_comparison.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "download":
        download(*sys.argv[2:5])
    elif cmd == "compare-truth":
        print(json.dumps(compare_truth(*sys.argv[2:5]), indent=2))
