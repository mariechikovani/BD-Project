"""Systematic 2023-2024 cross-check of the Trump archive against trumpstruth.org.

Approved by Jade (2026-10-31) as a coverage check only: records found only in
trumpstruth.org are reported, not silently added to the dataset.

Access: public RSS feed (robots.txt allows all; no terms page found). Requests
are sequential, 2 s apart, in overlapping weekly windows; any window that hits
the 500-item cap is split into single days. Raw XML responses are saved.

  python src/run_text_pipeline.py trumpstruth fetch
  python src/run_text_pipeline.py trumpstruth compare
"""
import csv
import hashlib
import html
import json
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import config, textclean, timeutils
from .news_metadata import fetch

FEED = "https://www.trumpstruth.org/feed?start_date={s}&end_date={e}&limit=500"
DELAY = 2.0
BASE = config.ROOT / "data/raw/crosscheck/trumpstruth"
OUT = config.MANIFESTS / "crosscheck_trumpstruth"
NS = {"ts": "https://truthsocial.com/ns", "tt": "https://www.trumpstruth.org/rss-extensions",
      "media": "http://search.yahoo.com/mrss/"}
START, END = date(2022, 12, 30), date(2025, 1, 2)   # padded; filtered to UTC dev period later


def _windows():
    d = START
    while d <= END:
        yield d, min(d + timedelta(days=7), END)   # overlapping by one day; deduplicated later
        d += timedelta(days=7)


def _get_window(run_dir, s, e, log):
    url = FEED.format(s=s.isoformat(), e=e.isoformat())
    res = fetch(url)
    entry = dict(url=url, start=s.isoformat(), end=e.isoformat(), status=res["status"],
                 ok=res["ok"], retrieved_at_utc=res["retrieved_at_utc"], error=res.get("error"))
    n = None
    if res["ok"]:
        name = f"{s.isoformat()}_{e.isoformat()}.xml"
        (run_dir / name).write_bytes(res["body"])
        n = res["body"].count(b"<item>")
        entry.update(file=name, items=n, sha256=hashlib.sha256(res["body"]).hexdigest())
    log.write(json.dumps(entry) + "\n"); log.flush()
    print(entry["start"], entry["end"], entry["status"], n, flush=True)
    return n


def stage_fetch():
    run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = BASE / run
    run_dir.mkdir(parents=True, exist_ok=False)
    with (run_dir / "fetch_log.jsonl").open("w") as log:
        first = True
        for s, e in _windows():
            if not first:
                time.sleep(DELAY)
            first = False
            n = _get_window(run_dir, s, e, log)
            if n is not None and n >= 500:      # cap reached: split into days
                d = s
                while d <= e:
                    time.sleep(DELAY)
                    _get_window(run_dir, d, d, log)
                    d += timedelta(days=1)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"https?://\S+", " ", s)
    return re.sub(r"\s+", " ", s).strip().casefold()


def _tt_text(desc: str) -> str:
    desc = re.sub(r"<p>\s*<a [^>]*>View (?:image|video)[^<]*</a>\s*</p>", " ", desc or "", flags=re.I)
    desc = re.sub(r"</p>\s*<p>", "\n", desc)
    return html.unescape(re.sub(r"<[^>]+>", "", desc)).strip()


def parse_run(run_dir: Path) -> dict:
    items = {}
    for f in sorted(run_dir.glob("*.xml")):
        for it in ET.parse(f).getroot().findall(".//item"):
            oid = it.findtext("ts:originalId", namespaces=NS)
            if not oid:
                continue
            items[oid] = dict(
                original_id=oid, original_url=it.findtext("ts:originalUrl", namespaces=NS),
                trumpstruth_url=it.findtext("link"),
                pub_date_raw=it.findtext("pubDate"),
                published_at_utc=parsedate_to_datetime(it.findtext("pubDate")).astimezone(timezone.utc),
                post_type=it.findtext("tt:postType", namespaces=NS),
                removed=it.findtext("tt:removed", namespaces=NS),
                text=_tt_text(it.findtext("description")),
                media_urls=[m.get("url") for m in it.findall("media:content", NS)],
                source_file=f.name)
    return items


def stage_compare():
    run_dir = sorted(p for p in BASE.glob("*/") if p.is_dir())[-1]
    tt = parse_run(run_dir)
    start, end = config.PERIODS["development"]
    tt_dev = {k: v for k, v in tt.items() if start <= v["published_at_utc"] < end}
    ours = {}
    for r in json.loads((config.RAW_SOCIAL / "truth_archive.json").read_bytes()):
        p = timeutils.parse_iso_utc(r["created_at"])["published_at_utc"]
        if start <= p < end:
            ours[str(r["id"])] = dict(r, published=p)
    shared = ours.keys() & tt_dev.keys()
    only_ours = sorted(ours.keys() - tt.keys())          # not in trumpstruth at any date
    only_tt = sorted(tt_dev.keys() - ours.keys())
    edge_ours = sorted((ours.keys() - tt_dev.keys()) & tt.keys())   # boundary-date mismatch
    text_cmp, dt_diffs, rows = Counter(), [], []
    mojibake_shared = 0
    for oid in sorted(shared):
        a, b = ours[oid], tt_dev[oid]
        ours_clean = textclean.clean_text(a["content"])["text_clean"] or ""
        diff_s = (b["published_at_utc"] - a["published"]).total_seconds()
        dt_diffs.append(diff_s)
        if (a["content"] or "") == b["text"]:
            kind = "identical_raw"
        elif ours_clean == b["text"]:
            kind = "identical_after_our_cleaning"
        elif _norm(ours_clean) == _norm(b["text"]):
            kind = "same_after_quote_url_space_normalisation"
        elif not ours_clean and not b["text"]:
            kind = "both_blank"
        elif not ours_clean or not b["text"]:
            kind = "one_side_blank"
        elif _norm(b["text"]).startswith(_norm(ours_clean)) and re.search(
                r"\n(?:Quoted|Reposted) ", b["text"][max(len(ours_clean) - 3, 0):]):
            # trumpstruth appends the quoted/reposted post; our archive lacks that context.
            kind = "trumpstruth_appends_quoted_or_reposted_post"
        elif _norm(b["text"]).startswith(_norm(ours_clean)):
            kind = "ours_is_prefix_of_longer_trumpstruth_text"
        elif _norm(b["text"]).startswith(_norm(ours_clean)[:60]) or _norm(ours_clean).startswith(_norm(b["text"])[:60]):
            kind = "same_start_differs_later"
        else:
            kind = "different"
        if re.search(r"[\x80-\x9f]", b["text"]) and re.search(r"[\x80-\x9f]", a["content"] or ""):
            mojibake_shared += 1
        text_cmp[kind] += 1
        if kind in ("different", "same_start_differs_later", "one_side_blank") or abs(diff_s) >= 2:
            rows.append(dict(original_id=oid, text_comparison=kind, seconds_trumpstruth_minus_ours=diff_s,
                             ours_created_at=a["created_at"], trumpstruth_pubdate=b["pub_date_raw"],
                             ours_text=(a["content"] or "")[:300], trumpstruth_text=b["text"][:300]))
    OUT.mkdir(parents=True, exist_ok=True)

    def dump(name, recs):
        if recs:
            with (OUT / name).open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(recs[0])); w.writeheader(); w.writerows(recs)

    dump("shared_differences.csv", rows)
    dump("only_in_our_archive.csv", [dict(original_id=k, created_at=ours[k]["created_at"],
                                          content=(ours[k]["content"] or "")[:300],
                                          media=len(ours[k].get("media") or [])) for k in only_ours])
    dump("only_in_trumpstruth.csv", [dict(original_id=k, published_at_utc=timeutils.iso_z(tt_dev[k]["published_at_utc"]),
                                          post_type=tt_dev[k]["post_type"], removed=tt_dev[k]["removed"],
                                          original_url=tt_dev[k]["original_url"], text=tt_dev[k]["text"][:300])
                                     for k in only_tt])
    months = Counter()
    for k in shared:
        months[(ours[k]["published"].strftime("%Y-%m"), "shared")] += 1
    for k in only_ours:
        months[(ours[k]["published"].strftime("%Y-%m"), "only_ours")] += 1
    for k in only_tt:
        months[(tt_dev[k]["published_at_utc"].strftime("%Y-%m"), "only_trumpstruth")] += 1
    dump("monthly_crosscheck.csv", [dict(month=m, shared=months[(m, "shared")],
                                         only_ours=months[(m, "only_ours")],
                                         only_trumpstruth=months[(m, "only_trumpstruth")])
                                    for m in sorted({k[0] for k in months})])
    log = [json.loads(l) for l in (run_dir / "fetch_log.jsonl").open()]
    absd = sorted(abs(x) for x in dt_diffs)
    report = dict(
        run=run_dir.name, requests=len(log), failed_requests=sum(not e["ok"] for e in log),
        windows_at_cap=sum((e.get("items") or 0) >= 500 for e in log),
        trumpstruth_items_all_dates=len(tt), trumpstruth_items_dev=len(tt_dev),
        our_records_dev=len(ours), shared=len(shared),
        only_in_our_archive=len(only_ours), only_in_trumpstruth=len(only_tt),
        ours_dev_but_trumpstruth_outside_dev=len(edge_ours),
        only_in_trumpstruth_removed_flag=dict(Counter(tt_dev[k]["removed"] for k in only_tt)),
        only_in_trumpstruth_post_type=dict(Counter(tt_dev[k]["post_type"] for k in only_tt)),
        text_comparison=dict(text_cmp),
        timestamp_abs_diff_seconds=dict(
            exact_0=sum(x == 0 for x in absd), under_1=sum(x < 1 for x in absd),
            under_60=sum(x < 60 for x in absd), max=max(absd) if absd else None),
        shared_records_with_same_mojibake=mojibake_shared,
        trumpstruth_media_hosts=dict(Counter(re.sub(r"^https?://([^/]+)/.*", r"\1", u)
                                             for v in tt_dev.values() for u in v["media_urls"]).most_common(5)),
        trumpstruth_text_has_c1_mojibake=sum(bool(re.search(r"[\x80-\x9f]", v["text"])) for v in tt_dev.values()),
    )
    (OUT / "crosscheck_summary.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    print(json.dumps(report, indent=2, default=str))


def main(argv=None):
    argv = argv or []
    {"fetch": stage_fetch, "compare": stage_compare}.get(argv[0] if argv else "", lambda: print(__doc__))()
