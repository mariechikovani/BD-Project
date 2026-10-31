"""Step 8a: retrieve current publication metadata for news-pilot articles.

Approved by Jade (2026-10-31). Each article page is fetched once, politely,
and saved unchanged (gzip) as evidence. The pilot headline and date are never
replaced; page metadata is stored as a separate, timestamped observation.

Important limits (recorded in every output row):
- A current page's publication timestamp does not prove that today's headline
  or text existed at that time.
- Fetch time is the genuine retrieval time; it is not a publication time.

Outputs:
  data/raw/news_metadata/<run_id>/<article_id>.html.gz   (git-ignored)
  data/raw/news_metadata/<run_id>/fetch_log.jsonl         (git-ignored)
  data/processed/text/news_metadata/<run_id>/news_page_metadata.csv
  data/processed/text/news_metadata/<run_id>/run_summary.json
"""
import csv
import gzip
import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import config, timeutils

USER_AGENT = ("BD-Project-university-research/1.0 (metadata check of 176 cited articles; "
              "contact via course team)")
DELAY_SECONDS = 1.5
META = re.compile(r"<meta\s+[^>]*>", re.I)
ATTR = re.compile(r'(\w[\w:-]*)\s*=\s*"([^"]*)"|(\w[\w:-]*)\s*=\s*\'([^\']*)\'')
JSONLD = re.compile(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', re.I | re.S)
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


def fetch(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                               "Accept": "text/html"})
    started = datetime.now(timezone.utc)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            return dict(ok=True, status=resp.status, final_url=resp.geturl(), body=body,
                        retrieved_at_utc=timeutils.iso_z(started),
                        last_modified_header=resp.headers.get("Last-Modified"))
    except urllib.error.HTTPError as exc:
        return dict(ok=False, status=exc.code, error=f"HTTP {exc.code}",
                    retrieved_at_utc=timeutils.iso_z(started))
    except Exception as exc:  # network errors are logged, never hidden
        return dict(ok=False, status=None, error=f"{type(exc).__name__}: {exc}",
                    retrieved_at_utc=timeutils.iso_z(started))


def _metas(page: str) -> dict:
    out = {}
    for tag in META.findall(page):
        attrs = {}
        for a, b, c, d in ATTR.findall(tag):
            attrs[(a or c).lower()] = html.unescape(b or d)
        key = attrs.get("property") or attrs.get("name") or attrs.get("itemprop")
        if key and "content" in attrs and key.lower() not in out:
            out[key.lower()] = attrs["content"]
    return out


def _jsonld_objects(page: str):
    for block in JSONLD.findall(page):
        try:
            data = json.loads(block.strip())
        except json.JSONDecodeError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            obj = stack.pop(0)
            if isinstance(obj, dict):
                yield obj
                if "@graph" in obj and isinstance(obj["@graph"], list):
                    stack.extend(obj["@graph"])
            elif isinstance(obj, list):
                stack.extend(obj)


def extract(page: str) -> dict:
    metas = _metas(page)
    ld = {}
    for obj in _jsonld_objects(page):
        types = obj.get("@type")
        types = types if isinstance(types, list) else [types]
        if any(t and "Article" in str(t) for t in types):
            for k in ("datePublished", "dateModified", "headline"):
                if k in obj and k not in ld:
                    ld[k] = obj[k]
    title = TITLE.search(page)
    return dict(
        meta_published=metas.get("article:published_time"),
        meta_modified=metas.get("article:modified_time"),
        og_title=metas.get("og:title"),
        jsonld_published=ld.get("datePublished"),
        jsonld_modified=ld.get("dateModified"),
        jsonld_headline=ld.get("headline"),
        html_title=html.unescape(title.group(1).strip()) if title else None,
    )


def _utc(value):
    if not value:
        return None, None, None
    try:
        p = timeutils.parse_iso_utc(value)
    except timeutils.TimestampError:
        return None, None, "unparseable_or_no_offset"
    offset_date = value[:10]  # calendar date in the offset the page states
    return timeutils.iso_z(p["published_at_utc"]), offset_date, p["precision"]


def _norm(s):
    return re.sub(r"\s+", " ", html.unescape(s or "")).strip().casefold()


def pilot_articles():
    with config.NEWS_PILOT_LABELS.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    seen = {}
    for r in rows:
        seen.setdefault(r["article_id"], r)
    return list(seen.values())


def run(limit: int | None = None) -> Path:
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    raw_dir = config.ROOT / "data/raw/news_metadata" / run_id
    out_dir = config.PROCESSED_TEXT / "news_metadata" / run_id
    raw_dir.mkdir(parents=True, exist_ok=False)
    out_dir.mkdir(parents=True, exist_ok=False)
    articles = pilot_articles()[: limit or None]
    rows = []
    with (raw_dir / "fetch_log.jsonl").open("w", encoding="utf-8") as log:
        for i, a in enumerate(articles):
            if i:
                time.sleep(DELAY_SECONDS)
            res = fetch(a["source_url"])
            entry = {k: v for k, v in res.items() if k != "body"}
            entry.update(article_id=a["article_id"], url=a["source_url"])
            row = dict(article_id=a["article_id"], document_id=f"news:{a['article_id']}",
                       publisher=a["publisher"], source_url=a["source_url"],
                       pilot_headline=a["headline"], pilot_publication_date=a["publication_date"],
                       retrieved_at_utc=res["retrieved_at_utc"], http_status=res["status"],
                       fetch_ok=res["ok"], final_url=res.get("final_url"),
                       error=res.get("error"))
            if res["ok"]:
                body = res["body"]
                sha = hashlib.sha256(body).hexdigest()
                with gzip.open(raw_dir / f"{a['article_id']}.html.gz", "wb") as f:
                    f.write(body)
                entry["html_sha256"] = sha
                meta = extract(body.decode("utf-8", errors="replace"))
                pub_raw = meta["meta_published"] or meta["jsonld_published"]
                mod_raw = meta["meta_modified"] or meta["jsonld_modified"]
                pub_utc, pub_offset_date, pub_prec = _utc(pub_raw)
                mod_utc, _, _ = _utc(mod_raw)
                current_headline = meta["jsonld_headline"] or meta["og_title"]
                row.update(
                    html_sha256=sha, html_file=f"data/raw/news_metadata/{run_id}/{a['article_id']}.html.gz",
                    redirected=res["final_url"].rstrip("/") != a["source_url"].rstrip("/"),
                    page_published_original=pub_raw,
                    page_published_source="meta:article:published_time" if meta["meta_published"]
                    else ("json-ld:datePublished" if meta["jsonld_published"] else None),
                    page_published_utc=pub_utc, page_published_precision=pub_prec,
                    page_published_date_in_stated_offset=pub_offset_date,
                    page_modified_original=mod_raw, page_modified_utc=mod_utc,
                    meta_vs_jsonld_published_agree=(None if not (meta["meta_published"] and meta["jsonld_published"])
                                                    else _utc(meta["meta_published"])[0] == _utc(meta["jsonld_published"])[0]),
                    current_headline=current_headline,
                    headline_matches_pilot=None if current_headline is None
                    else _norm(current_headline) == _norm(a["headline"]),
                    pilot_date_matches_stated_offset_date=None if pub_offset_date is None
                    else pub_offset_date == a["publication_date"],
                    pilot_date_matches_utc_date=None if pub_utc is None
                    else pub_utc[:10] == a["publication_date"],
                    historical_version_note=("Current page metadata; does not establish the "
                                             "headline/text wording at original publication."),
                )
            log.write(json.dumps(entry) + "\n")
            rows.append(row)
            print(f"{i + 1}/{len(articles)} {a['article_id']} {res['status']}", flush=True)
    fields = sorted({k for r in rows for k in r}, key=lambda k: list(rows[0]).index(k)
                    if k in rows[0] else 100 + sorted({k for r in rows for k in r}).index(k))
    with (out_dir / "news_page_metadata.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader(); w.writerows(rows)
    summary = dict(
        run_id=run_id, articles_requested=len(articles),
        fetched_ok=sum(r["fetch_ok"] for r in rows),
        http_status=dict(Counter(str(r["http_status"]) for r in rows)),
        with_published_time=sum(bool(r.get("page_published_utc")) for r in rows),
        with_modified_time=sum(bool(r.get("page_modified_utc")) for r in rows),
        headline_matches_pilot=dict(Counter(str(r.get("headline_matches_pilot")) for r in rows)),
        pilot_date_matches_stated_offset_date=dict(Counter(str(r.get("pilot_date_matches_stated_offset_date")) for r in rows)),
        pilot_date_matches_utc_date=dict(Counter(str(r.get("pilot_date_matches_utc_date")) for r in rows)),
        redirected=sum(bool(r.get("redirected")) for r in rows),
        user_agent=USER_AGENT, delay_seconds=DELAY_SECONDS,
        processing_version=config.PROCESSING_VERSION,
    )
    (out_dir / "run_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return out_dir


def main(argv=None):
    argv = argv or []
    limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else None
    run(limit)
