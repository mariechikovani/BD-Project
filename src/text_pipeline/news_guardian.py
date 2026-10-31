"""Systematic Guardian collection through the official Open Platform content API.

Needs a free developer key in GUARDIAN_API_KEY (environment or git-ignored
.env). The key is never printed or saved: logged URLs show api-key=REDACTED.

Queries (neutral, defined before collection; not chosen from price data):
  company_<TICKER>: q=<Company name>, query-fields=headline
  crypto:           q=<explicit crypto terms joined by OR>, query-fields=headline,trailText
Dates: 2023-01-01..2024-12-31 (development) and 2025-01-01..2025-12-31
(holdout, stored separately). Every result page is requested until
`currentPage == pages`; each raw JSON page is saved.

  python src/run_text_pipeline.py guardian check   # confirms a key is configured (no request)
  python src/run_text_pipeline.py guardian fetch
  python src/run_text_pipeline.py guardian build
"""
import csv
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone

from . import config, timeutils
from .mongo_store import _read_dotenv
from .news_ars import TEXT_CRYPTO, TITLE_COMPANY

API = "https://content.guardianapis.com/search"
DELAY = 1.1          # stay under one request per second
BASE = config.ROOT / "data/raw/news/guardian"
OUT = config.PROCESSED_TEXT / "news_collection/guardian"
COLLECTION_VERSION = "guardian-api-1.0"
FIELDS = "headline,trailText,byline,firstPublicationDate,lastModified,bodyText,wordcount,shortUrl"
QUERIES = {
    "company_AAPL": dict(q="Apple", **{"query-fields": "headline"}),
    "company_MSFT": dict(q="Microsoft", **{"query-fields": "headline"}),
    "company_NVDA": dict(q="Nvidia", **{"query-fields": "headline"}),
    "crypto": dict(q=" OR ".join(["bitcoin", "ethereum", "crypto", "cryptocurrency",
                                  "cryptocurrencies", "blockchain", "stablecoin", "stablecoins",
                                  "NFT", "NFTs", "dogecoin", "CBDC"]),
                   **{"query-fields": "headline,trailText"}),
}
RANGES = {"development": ("2023-01-01", "2024-12-31"), "holdout_2025": ("2025-01-01", "2025-12-31")}


def api_key():
    key = os.environ.get("GUARDIAN_API_KEY") or _read_dotenv().get("GUARDIAN_API_KEY")
    if not key or key.startswith("<"):
        raise SystemExit("GUARDIAN_API_KEY is not set. Add it to the .env file (see docs/text/guardian_setup.md).")
    return key


def _request(params, key):
    url = API + "?" + urllib.parse.urlencode(dict(params, **{"api-key": key}))
    safe = url.replace(key, "REDACTED")
    started = datetime.now(timezone.utc)
    try:
        with urllib.request.urlopen(urllib.request.Request(
                url, headers={"User-Agent": "BD-Project-university-research/1.0"}), timeout=60) as r:
            return dict(ok=True, status=r.status, body=r.read(), url=safe,
                        retrieved_at_utc=timeutils.iso_z(started))
    except urllib.error.HTTPError as exc:
        return dict(ok=False, status=exc.code, url=safe, error=f"HTTP {exc.code}",
                    retrieved_at_utc=timeutils.iso_z(started))
    except Exception as exc:
        return dict(ok=False, status=None, url=safe, error=type(exc).__name__,
                    retrieved_at_utc=timeutils.iso_z(started))


def stage_fetch():
    key = api_key()
    run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = BASE / run
    run_dir.mkdir(parents=True, exist_ok=False)
    with (run_dir / "fetch_log.jsonl").open("w") as log:
        for qname, q in QUERIES.items():
            for period, (frm, to) in RANGES.items():
                page, pages = 1, 1
                while page <= pages:
                    params = dict(q, **{"from-date": frm, "to-date": to, "page-size": 200,
                                        "page": page, "order-by": "oldest",
                                        "use-date": "published", "show-fields": FIELDS})
                    res = _request(params, key)
                    entry = {k: v for k, v in res.items() if k != "body"}
                    entry.update(query=qname, period=period, page=page)
                    if res["ok"]:
                        data = json.loads(res["body"])["response"]
                        pages = data.get("pages", 0)
                        name = f"{qname}_{period}_p{page:03d}.json"
                        (run_dir / name).write_bytes(res["body"])
                        entry.update(file=name, total=data.get("total"), pages=pages,
                                     results=len(data.get("results", [])),
                                     sha256=hashlib.sha256(res["body"]).hexdigest())
                    log.write(json.dumps(entry) + "\n"); log.flush()
                    print(qname, period, page, "/", pages, res["status"], flush=True)
                    if not res["ok"]:
                        break   # recorded as incomplete collection; rerun later
                    page += 1
                    time.sleep(DELAY)


def stage_build():
    run_dir = sorted(p for p in BASE.glob("*/") if p.is_dir())[-1]
    log = [json.loads(l) for l in (run_dir / "fetch_log.jsonl").open()]
    items = {}
    for e in log:
        if not e.get("ok"):
            continue
        payload = json.loads((run_dir / e["file"]).read_bytes())["response"]
        for r in payload["results"]:
            rec = items.setdefault(r["id"], dict(raw=r, queries=set(), files=set(),
                                                 retrieved_at_utc=e["retrieved_at_utc"]))
            rec["queries"].add(e["query"]); rec["files"].add(e["file"])
    rows = []
    for gid, rec in sorted(items.items()):
        r, f = rec["raw"], rec["raw"].get("fields", {})
        pub = timeutils.parse_iso_utc(r["webPublicationDate"])
        headline = f.get("headline") or r.get("webTitle")
        comp = [t for t, rx in TITLE_COMPANY.items() if rx.search(headline or "")]
        crypto = sorted({m.group(0).lower() for m in TEXT_CRYPTO.finditer(
            f"{headline} {re.sub('<[^>]+>', ' ', f.get('trailText') or '')}")})
        rows.append(dict(
            guardian_id=gid, url=r["webUrl"], type=r.get("type"), section=r.get("sectionId"),
            headline=headline, trail_text=f.get("trailText"), byline=f.get("byline"),
            body_text=f.get("bodyText"), wordcount=f.get("wordcount"),
            published_original=r["webPublicationDate"],
            published_at_utc=timeutils.iso_z(pub["published_at_utc"]),
            first_publication_original=f.get("firstPublicationDate"),
            modified_original=f.get("lastModified"), period=timeutils.period_for(pub["published_at_utc"]),
            matched_queries=";".join(sorted(rec["queries"])), raw_files=";".join(sorted(rec["files"])),
            retrieved_at_utc=rec["retrieved_at_utc"],
            company_in_headline=";".join(comp), crypto_terms=";".join(crypto),
            eligible_company_news=bool(comp) and r.get("type") == "article",
            eligible_crypto_news=bool(crypto) and r.get("type") == "article"))
    OUT.joinpath(COLLECTION_VERSION).mkdir(parents=True, exist_ok=True)
    out = OUT / COLLECTION_VERSION
    with (out / "articles.jsonl").open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    summary = dict(run=run_dir.name, requests=len(log), failed=sum(not e.get("ok") for e in log),
                   unique_items=len(rows), by_type=dict(Counter(r["type"] for r in rows)),
                   eligible_company=dict(Counter(f"{t}|{r['period']}" for r in rows if r["eligible_company_news"]
                                                 for t in r["company_in_headline"].split(";"))),
                   eligible_crypto=dict(Counter(r["period"] for r in rows if r["eligible_crypto_news"])))
    (out / "collection_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


def main(argv=None):
    argv = argv or []
    stage = argv[0] if argv else ""
    if stage == "check":
        api_key(); print("GUARDIAN_API_KEY is configured (value not shown).")
    elif stage == "fetch":
        stage_fetch()
    elif stage == "build":
        stage_build()
    else:
        print(__doc__)
