"""Systematic Ars Technica collection via the publisher's own sitemaps.

Why sitemaps: the WordPress JSON API answered 403 (we do not work around
blocks); robots.txt lists sitemap.xml for crawlers and allows article pages.

Stages (each saves raw responses with genuine retrieval times):
  sitemaps  download every post sitemap listed in sitemap.xml
  select    list 2023-2025 article URLs and pre-select by URL slug terms
            (neutral company names / explicit crypto terms); also draw a
            seeded random audit of NON-selected URLs to measure misses
  pages     fetch selected + audit pages; extract title, dates, description,
            body text; apply headline eligibility rules

Run order:
  python src/run_text_pipeline.py ars sitemaps
  python src/run_text_pipeline.py ars select
  python src/run_text_pipeline.py ars pages
  python src/run_text_pipeline.py ars build
"""
import csv
import gzip
import hashlib
import html
import json
import random
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import config, timeutils
from .news_metadata import _jsonld_objects, _metas, fetch

UA_NOTE = "polite sequential requests, 1.5 s apart"
DELAY = 1.5
BASE = config.ROOT / "data/raw/news/ars_technica"
OUT = config.PROCESSED_TEXT / "news_collection/ars_technica"
COLLECTION_VERSION = "ars-sitemap-1.0"
AUDIT_SEED = 20261031
AUDIT_PER_YEAR = 60

# Neutral query terms. Company: the company name only. Crypto: explicit terms.
COMPANY_TERMS = {"AAPL": r"apple", "MSFT": r"microsoft", "NVDA": r"nvidia"}
CRYPTO_TERMS = (r"bitcoins?|btc|ethereum|ether|crypto\w*|blockchains?|nfts?|stablecoins?|"
                r"dogecoin|cbdcs?|defi|coinbase|binance|ftx|tether|usdc|web3|"
                r"bankman-fried|satoshi|altcoins?|memecoins?")
# URL pre-selection is wider than eligibility: product/brand words catch headlines
# that name the company although the URL slug does not. Eligibility still needs
# the company name in the headline (see classify).
SLUG_PRODUCTS = {
    "AAPL": r"iphones?|ipads?|ipados|macs?|macbooks?|imacs?|airpods|ios|macos|watchos|visionos|"
            r"vision-pro|siri|app-store|icloud|safari|tim-cook|wwdc|m[1-5]|airtags?|homepod",
    "MSFT": r"windows|xbox|copilot|azure|bing|office|teams|outlook|edge|github|activision|nadella|"
            r"surface|linkedin|minecraft|bethesda",
    "NVDA": r"geforce|rtx|gtx|gpus?|cuda|jensen|dlss|blackwell|h100|h200|hopper|grace|ada",
}
SLUG_COMPANY = {t: re.compile(rf"(?:^|-)(?:{p}|{SLUG_PRODUCTS[t]})(?:s?-|$)")
                for t, p in COMPANY_TERMS.items()}
SLUG_CRYPTO = re.compile(rf"(?:^|-)(?:{CRYPTO_TERMS})(?:-|$)")
TITLE_COMPANY = {t: re.compile(rf"\b{p}(?:'s|’s)?\b", re.I) for t, p in COMPANY_TERMS.items()}
TEXT_CRYPTO = re.compile(rf"\b(?:{CRYPTO_TERMS})\b", re.I)
URL_RE = re.compile(r"^https://arstechnica\.com/([a-z-]+)/(\d{4})/(\d{2})/([^/?#]+)/?$")


def _get(url):
    return fetch(url)


def stage_sitemaps():
    run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = BASE / "sitemaps" / run
    out.mkdir(parents=True, exist_ok=False)
    idx = _get("https://arstechnica.com/sitemap.xml")
    (out / "sitemap.xml").write_bytes(idx["body"])
    locs = [l for l in re.findall(r"<loc>([^<]+)</loc>", idx["body"].decode())
            if "/post-sitemap" in l]
    log = [dict(url="https://arstechnica.com/sitemap.xml", status=idx["status"],
                retrieved_at_utc=idx["retrieved_at_utc"])]
    for i, loc in enumerate(locs):
        time.sleep(DELAY)
        r = _get(loc)
        entry = dict(url=loc, status=r["status"], retrieved_at_utc=r["retrieved_at_utc"],
                     error=r.get("error"))
        if r["ok"]:
            name = loc.rsplit("/", 1)[1]
            (out / name).write_bytes(r["body"])
            entry["sha256"] = hashlib.sha256(r["body"]).hexdigest()
        log.append(entry)
        print(f"{i + 1}/{len(locs)} {loc} {r['status']}", flush=True)
    (out / "fetch_log.json").write_text(json.dumps(log, indent=2) + "\n")
    return out


def latest(sub):
    runs = sorted((BASE / sub).glob("*/"))
    if not runs:
        raise SystemExit(f"No {sub} run yet")
    return runs[-1]


def stage_select():
    sm = latest("sitemaps")
    urls = {}
    for f in sorted(sm.glob("post-sitemap*.xml")):
        for block in re.findall(r"<url>(.*?)</url>", f.read_text(encoding="utf-8"), re.S):
            loc = re.search(r"<loc>([^<]+)</loc>", block)
            lastmod = re.search(r"<lastmod>([^<]+)</lastmod>", block)
            if loc:
                urls[loc.group(1).strip()] = dict(lastmod=lastmod.group(1) if lastmod else None,
                                                  sitemap=f.name)
    rows, non_selected = [], []
    for url, info in sorted(urls.items()):
        m = URL_RE.match(url)
        if not m or m.group(2) not in ("2023", "2024", "2025"):
            continue
        slug = m.group(4)
        comp = [t for t, rx in SLUG_COMPANY.items() if rx.search(slug)]
        crypto = bool(SLUG_CRYPTO.search(slug))
        row = dict(url=url, section=m.group(1), url_year=m.group(2), url_month=m.group(3),
                   slug=slug, sitemap=info["sitemap"], sitemap_lastmod=info["lastmod"],
                   slug_company_terms=";".join(comp), slug_crypto_term=crypto,
                   selection="slug_match" if comp or crypto else "not_selected")
        rows.append(row)
        if not (comp or crypto):
            non_selected.append(row)
    rng = random.Random(AUDIT_SEED)
    for year in ("2023", "2024", "2025"):
        pool = sorted((r for r in non_selected if r["url_year"] == year), key=lambda r: r["url"])
        for r in rng.sample(pool, min(AUDIT_PER_YEAR, len(pool))):
            r["selection"] = "random_audit_of_not_selected"
    out = OUT / COLLECTION_VERSION
    out.mkdir(parents=True, exist_ok=True)
    with (out / "url_frame.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    summary = dict(sitemap_run=sm.name, article_urls_2023_2025=len(rows),
                   by_year=dict(Counter(r["url_year"] for r in rows)),
                   selection=dict(Counter(r["selection"] for r in rows)),
                   audit_seed=AUDIT_SEED, audit_per_year=AUDIT_PER_YEAR)
    (out / "selection_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


# Ars republishes partner stories under the partner's name as author.
SYNDICATED_AUTHORS = {"WIRED", "Financial Times", "The Conversation", "Wired", "Reuters",
                      "Associated Press", "Bloomberg", "Knowable Magazine", "Quanta Magazine",
                      "Inside Climate News", "Grist", "Undark", "The Verge"}
BODY_P = re.compile(r"<p[^>]*>(.*?)</p>", re.S | re.I)
TAG = re.compile(r"<[^>]+>")


def extract_article(page: str) -> dict:
    metas = _metas(page)
    ld = {}
    for obj in _jsonld_objects(page):
        t = obj.get("@type")
        t = t if isinstance(t, list) else [t]
        if any(x and "Article" in str(x) for x in t):
            for k in ("headline", "datePublished", "dateModified", "description", "articleBody",
                      "articleSection", "author"):
                if k in obj and k not in ld:
                    ld[k] = obj[k]
    body = ld.get("articleBody")
    body_source = "json-ld:articleBody" if body else None
    if not body:
        m = re.search(r'<div[^>]+class="[^"]*(?:post-content|article-content|entry-content)[^"]*"[^>]*>(.*)',
                      page, re.S)
        chunk = m.group(1) if m else ""
        paras = [html.unescape(TAG.sub("", p)).strip() for p in BODY_P.findall(chunk)]
        paras = [p for p in paras if p]
        body = "\n\n".join(paras) if paras else None
        body_source = "html:paragraphs_in_content_div" if body else None
    author = ld.get("author")
    if isinstance(author, list):
        author = "; ".join(a.get("name", "") for a in author if isinstance(a, dict))
    elif isinstance(author, dict):
        author = author.get("name")
    shortlink = re.search(r"\bpostid-(\d+)\b", page) or re.search(r'"post_id"\s*:\s*(\d+)', page)
    syndicated = re.search(r"(?i)this (?:story|article) originally appeared (?:on|in) ([^.<]{2,60})", page)
    return dict(
        headline=ld.get("headline") or metas.get("og:title"),
        published_original=metas.get("article:published_time") or ld.get("datePublished"),
        modified_original=metas.get("article:modified_time") or ld.get("dateModified"),
        description=ld.get("description") or metas.get("og:description") or metas.get("description"),
        section=ld.get("articleSection") or metas.get("article:section"),
        author=author, body_text=body, body_source=body_source,
        syndication_note=syndicated.group(0) if syndicated else None,
        wp_post_id=shortlink.group(1) if shortlink else None,
        republished_from=author if author in SYNDICATED_AUTHORS else None,
    )


def stage_pages(limit=None):
    out = OUT / COLLECTION_VERSION
    with (out / "url_frame.csv").open(encoding="utf-8", newline="") as f:
        frame = [r for r in csv.DictReader(f) if r["selection"] != "not_selected"]
    run_dir = BASE / "pages" / COLLECTION_VERSION
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "fetch_log.jsonl"
    done = set()
    if log_path.exists():  # resumable: skip URLs already fetched successfully
        for line in log_path.open():
            e = json.loads(line)
            if e.get("ok"):
                done.add(e["url"])
    todo = [r for r in frame if r["url"] not in done][: limit or None]
    with log_path.open("a", encoding="utf-8") as log:
        for i, r in enumerate(todo):
            if i:
                time.sleep(DELAY)
            res = fetch(r["url"])
            e = dict(url=r["url"], ok=res["ok"], status=res["status"],
                     retrieved_at_utc=res["retrieved_at_utc"], error=res.get("error"),
                     final_url=res.get("final_url"))
            if res["ok"]:
                key = hashlib.sha1(r["url"].encode()).hexdigest()[:16]
                with gzip.open(run_dir / f"{key}.html.gz", "wb") as g:
                    g.write(res["body"])
                e.update(html_file=f"{key}.html.gz", html_sha256=hashlib.sha256(res["body"]).hexdigest())
            log.write(json.dumps(e) + "\n"); log.flush()
            if i % 50 == 0:
                print(f"{i + 1}/{len(todo)} {r['url']} {res['status']}", flush=True)
    print("fetch complete:", len(todo), "requested this run;", len(done), "already done")


def classify(rec: dict) -> dict:
    title = rec.get("headline") or ""
    desc = rec.get("description") or ""
    comp_title = [t for t, rx in TITLE_COMPANY.items() if rx.search(title)]
    comp_body = [t for t, rx in TITLE_COMPANY.items() if rx.search(rec.get("body_text") or "")]
    crypto_title = sorted({m.group(0).lower() for m in TEXT_CRYPTO.finditer(title)})
    crypto_desc = sorted({m.group(0).lower() for m in TEXT_CRYPTO.finditer(desc)})
    return dict(company_in_headline=";".join(comp_title),
                company_in_body_only=";".join(t for t in comp_body if t not in comp_title),
                crypto_terms_headline=";".join(crypto_title),
                crypto_terms_description=";".join(crypto_desc),
                eligible_company_news=bool(comp_title),
                eligible_crypto_news=bool(crypto_title or crypto_desc))


def stage_build():
    out = OUT / COLLECTION_VERSION
    run_dir = BASE / "pages" / COLLECTION_VERSION
    with (out / "url_frame.csv").open(encoding="utf-8", newline="") as f:
        frame = {r["url"]: r for r in csv.DictReader(f)}
    fetched = {}
    for line in (run_dir / "fetch_log.jsonl").open():
        e = json.loads(line)
        if e.get("ok") or e["url"] not in fetched:
            fetched[e["url"]] = e
    articles, failures = [], []
    for url, e in sorted(fetched.items()):
        fr = frame[url]
        if not e.get("ok"):
            failures.append(dict(url=url, status=e["status"], error=e.get("error"),
                                 retrieved_at_utc=e["retrieved_at_utc"]))
            continue
        page = gzip.open(run_dir / e["html_file"]).read().decode("utf-8", "replace")
        rec = extract_article(page)
        pub = mod = None
        try:
            pub = timeutils.parse_iso_utc(rec["published_original"])
        except (timeutils.TimestampError, TypeError):
            pass
        try:
            mod = timeutils.parse_iso_utc(rec["modified_original"])
        except (timeutils.TimestampError, TypeError):
            pass
        cls = classify(rec)
        final_host = (e.get("final_url") or url).split("/")[2]
        articles.append(dict(
            url=url, final_url=e.get("final_url"), redirected_off_site=final_host != "arstechnica.com",
            selection=fr["selection"], slug_company_terms=fr["slug_company_terms"],
            slug_crypto_term=fr["slug_crypto_term"], section_url=fr["section"],
            wp_post_id=rec["wp_post_id"], republished_from=rec["republished_from"],
            publisher="Ars Technica", original_publisher=rec["republished_from"] or "Ars Technica",
            syndication_status="republished_partner_story" if rec["republished_from"] else "ars_original_or_unknown",
            headline=rec["headline"], description=rec["description"], author=rec["author"],
            section=rec["section"], body_text=rec["body_text"], body_source=rec["body_source"],
            body_chars=len(rec["body_text"] or ""), syndication_note=rec["syndication_note"],
            published_original=rec["published_original"],
            published_at_utc=timeutils.iso_z(pub["published_at_utc"]) if pub else None,
            published_precision=pub["precision"] if pub else None,
            modified_original=rec["modified_original"],
            modified_at_utc=timeutils.iso_z(mod["published_at_utc"]) if mod else None,
            period=timeutils.period_for(pub["published_at_utc"]) if pub else "unknown",
            retrieved_at_utc=e["retrieved_at_utc"], html_sha256=e["html_sha256"],
            html_file=f"data/raw/news/ars_technica/pages/{COLLECTION_VERSION}/{e['html_file']}",
            **cls))
    with (out / "articles.jsonl").open("w", encoding="utf-8") as f:
        for a in articles:
            f.write(json.dumps(a, ensure_ascii=False, sort_keys=True) + "\n")
    meta_fields = [k for k in articles[0] if k != "body_text"]
    with (out / "articles_metadata.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=meta_fields)
        w.writeheader(); w.writerows({k: a[k] for k in meta_fields} for a in articles)
    if not failures and (out / "fetch_failures.csv").exists():
        (out / "fetch_failures.csv").unlink()   # earlier failures were since fetched successfully
    if failures:
        with (out / "fetch_failures.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(failures[0])); w.writeheader(); w.writerows(failures)
    audit = [a for a in articles if a["selection"] == "random_audit_of_not_selected"]
    sel = [a for a in articles if a["selection"] == "slug_match"]
    summary = dict(
        collection_version=COLLECTION_VERSION, fetched_ok=len(articles), failed=len(failures),
        selected_fetched=len(sel), audit_fetched=len(audit),
        eligible_company_by_period=dict(Counter(
            (a["period"]) for a in sel if a["eligible_company_news"])),
        eligible_company_by_ticker_period=dict(Counter(
            f"{t}|{a['period']}" for a in sel for t in a["company_in_headline"].split(";") if t)),
        eligible_crypto_by_period=dict(Counter(a["period"] for a in sel if a["eligible_crypto_news"])),
        audit_misses_company_in_headline=sum(a["eligible_company_news"] for a in audit),
        audit_misses_crypto=sum(a["eligible_crypto_news"] for a in audit),
        audit_miss_examples=[dict(url=a["url"], headline=a["headline"]) for a in audit
                             if a["eligible_company_news"] or a["eligible_crypto_news"]][:20],
        missing_published_time=sum(a["published_at_utc"] is None for a in articles),
        missing_body=sum(a["body_text"] is None for a in articles),
        syndicated_notes=sum(bool(a["syndication_note"]) for a in articles),
        republished_partner_articles=dict(Counter(a["republished_from"] for a in articles if a["republished_from"])),
        missing_wp_post_id=sum(a["wp_post_id"] is None for a in articles),
        redirected_off_site=sum(a["redirected_off_site"] for a in articles),
    )
    summary.update(miss_audit(frame, audit), population_statement=(
        "Sitemap-discovered Ars Technica article URLs (2023-2025) that passed the documented "
        "URL pre-selection and headline eligibility rules; not all Ars reporting."))
    months = Counter()
    for a in sel:
        for t in filter(None, a["company_in_headline"].split(";")):
            months[(a["period"], (a["published_at_utc"] or "")[:7], t)] += 1
        if a["eligible_crypto_news"]:
            months[(a["period"], (a["published_at_utc"] or "")[:7], "crypto_topic")] += 1
    with (out / "eligible_by_month_target.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["period", "month", "target", "eligible_article_target_observations"])
        for k, n in sorted(months.items()):
            w.writerow([*k, n])
    (out / "collection_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


def miss_audit(frame, audit):
    """Weighted estimate of eligible articles missed by URL pre-selection.

    Frame per URL year = non-selected URLs; audit = seeded simple random sample
    of AUDIT_PER_YEAR from each. Exact (Clopper-Pearson) 95% bounds.
    """
    from scipy.stats import beta
    not_sel = Counter(r["url_year"] for r in frame.values() if r["selection"] != "slug_match")
    by_year = {}
    for y in sorted(not_sel):
        aud = [a for a in audit if a["url"].split("/")[4] == y]
        n = len(aud)
        k = sum(a["eligible_company_news"] or a["eligible_crypto_news"] for a in aud)
        lo = 0.0 if k == 0 else float(beta.ppf(0.025, k, n - k + 1))
        hi = 1.0 if k == n else float(beta.ppf(0.975, k + 1, n - k))
        by_year[y] = dict(non_selected_urls=not_sel[y], audited=n, eligible_found=k,
                          est_missed=round(not_sel[y] * k / n, 1) if n else None,
                          ci95_missed=[round(not_sel[y] * lo), round(not_sel[y] * hi)] if n else None,
                          found=[dict(url=a["url"], headline=a["headline"],
                                      company=a["company_in_headline"], crypto=a["crypto_terms_headline"])
                                 for a in aud if a["eligible_company_news"] or a["eligible_crypto_news"]])
    return dict(miss_audit=dict(seed=AUDIT_SEED, per_year=AUDIT_PER_YEAR,
                                frame="URLs from post sitemaps, 2023-2025 paths, not pre-selected",
                                by_year=by_year))


def main(argv=None):
    argv = argv or []
    stage = argv[0] if argv else ""
    if stage == "sitemaps":
        stage_sitemaps()
    elif stage == "select":
        stage_select()
    elif stage == "pages":
        lim = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else None
        stage_pages(lim)
    elif stage == "build":
        stage_build()
    else:
        print(__doc__)
