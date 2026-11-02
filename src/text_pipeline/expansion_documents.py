"""Standardise the expansion sources into versioned documents (text-expansion-1.0).

    python src/run_text_pipeline.py expansion-docs

Output: data/processed/text/text-expansion-1.0/
  documents_development.jsonl  2023-2024 (all collected records; eligibility flagged)
  documents_holdout_2025.jsonl 2025 (stored separately; not annotated)
  coverage_monthly.csv, coverage_summary.json, event_groups.csv

Never invents text or timestamps: date-only sources keep precision "date" and
get no daily boundary. Current page wording is not proof of historical wording.
"""
import csv
import gzip
import hashlib
import html
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from . import config, expansion_rules as R, textclean, timeutils

EXP_VERSION = "text-expansion-1.0"
SCHEMA = "text-schema-2.0-expansion"
RAW = config.ROOT / "data/raw/text_sources"
OUT = config.PROCESSED_TEXT / EXP_VERSION

SOURCES = {
    "newsbtc": dict(channel="news", actor_id="newsbtc", actor="NewsBTC", actor_type="publisher",
                    doc_type="news_article", scope_default=None),
    "kraken_blog": dict(channel="official_website", actor_id="kraken", actor="Kraken", actor_type="exchange",
                        doc_type="company_announcement", scope_default=None),
    "cftc_press_releases": dict(channel="official_website", actor_id="cftc", actor="CFTC", actor_type="regulator",
                                doc_type="regulatory_press_release", scope_default=None),
    "sec_press_releases": dict(channel="official_website", actor_id="sec", actor="SEC", actor_type="regulator",
                               doc_type="regulatory_press_release", scope_default=None),
    "sec_speeches_statements": dict(channel="transcript_or_statement", actor_id="sec", actor="SEC",
                                    actor_type="regulator", doc_type="speech_or_statement", scope_default=None),
    "ethereum_foundation": dict(channel="official_website", actor_id="ethereum_foundation",
                                actor="Ethereum Foundation", actor_type="other", doc_type="organisation_blog",
                                scope_default="ETH"),
    "vitalik_blog": dict(channel="official_website", actor_id="vitalik_buterin", actor="Vitalik Buterin",
                         actor_type="individual", doc_type="personal_blog", scope_default="ETH"),
    "bitcoin_core": dict(channel="official_website", actor_id="bitcoin_core", actor="Bitcoin Core",
                         actor_type="other", doc_type="software_project_announcement", scope_default="BTC"),
}
TAG = re.compile(r"<[^>]+>")


def _text(s):
    # Decode entities first: some feeds escape their HTML (&lt;p&gt;), which must
    # become real tags before stripping. Decode again after stripping.
    s = html.unescape(s or "")
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</h\d>|</li>", "\n", s)
    return re.sub(r"[ \t]+", " ", html.unescape(TAG.sub(" ", s))).strip()


def _log(src_dir):
    by_key, by_file = {}, {}
    p = src_dir / "fetch_log.jsonl"
    if p.exists():
        for line in p.open():
            e = json.loads(line)
            if e.get("ok"):
                by_key[e["key"]] = e
    return by_key


def _gz(path):
    return gzip.open(path).read()


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _utc_from_gmt(s):
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "")).replace(tzinfo=timezone.utc)


def _base(src_key, rec_id, url, title, lede, body, published, precision, original_ts, raw_file, raw_sha,
          retrieved, modified=None, categories=(), language="en", extra=None):
    spec = SOURCES[src_key]
    doc_id = f"{src_key}:{rec_id}"
    full = f"{title or ''}\n{lede or ''}\n{(body or '')[:4000]}"
    if published is not None and precision == "second":
        period = timeutils.period_for(published)
        boundary, dstatus = timeutils.daily_boundary(published), "assigned_from_precise_utc_timestamp"
    else:
        day = original_ts if precision == "date" and re.match(r"\d{4}-\d\d-\d\d$", original_ts or "") else \
            (published.date().isoformat() if published else None)
        period = timeutils.period_for(None, day) if day else "unknown"
        boundary, dstatus = None, "excluded_date_only_precision"
    named = R.targets_for(f"{title or ''}\n{lede or ''}")
    body_only = [t for t in R.targets_for(full) if t not in named]
    targets = named or ([spec["scope_default"]] if spec["scope_default"] else [])
    if not targets and body_only and spec["channel"] != "news":
        targets = ["crypto_general"]          # official document mentions crypto only in the body
    ctype = R.content_type(title, categories) if src_key == "newsbtc" else "news_or_statement"
    reasons = []
    if language != "en":
        reasons.append("non_english")
    if ctype == "sponsored_or_press_release":
        reasons.append("sponsored_or_press_release")
    if not targets:
        reasons.append("no_crypto_term")
    eligible = not reasons
    cleaned = textclean.clean_text(title)
    return dict(
        _id=doc_id, document_id=doc_id, schema_version=SCHEMA, processing_version=EXP_VERSION,
        doc_type=spec["doc_type"], channel=spec["channel"],
        source=dict(source_key=src_key, publisher_or_platform=spec["actor"], raw_file=raw_file, raw_sha256=raw_sha,
                    collection=f"collect_expansion {src_key}", rules_version=R.RULES_VERSION),
        source_record_id=str(rec_id), source_url=url,
        actor=dict(actor_id=spec["actor_id"], name=spec["actor"], actor_type=spec["actor_type"]),
        language=language, text_format="headline+lede+body",
        title=title, text_original=title, text_clean=cleaned["text_clean"], lede=lede, body_text=body,
        categories=list(categories), content_type=ctype,
        timestamp=dict(original=original_ts, published_at_utc=timeutils.iso_z(published) if precision == "second" else None,
                       published_date=(published.date().isoformat() if published else
                                       (original_ts if precision == "date" else None)),
                       precision=precision, timezone_basis="explicit_utc_in_source" if precision == "second" else "unknown",
                       modified_at_utc=timeutils.iso_z(modified) if modified else None,
                       modification_after_publication=bool(modified and published and modified > published),
                       retrieved_at_utc=retrieved, historical_wording_verified=False),
        period=period, daily=dict(boundary_utc=boundary, interval="[boundary - 1 day, boundary)", status=dstatus),
        relationship=dict(post_type="original", authorship="organisation_or_author_own_text"),
        eligibility=dict(eligible=eligible, reasons=reasons, rules_version=R.RULES_VERSION),
        targets=targets, target_basis=("named_in_headline_or_lede" if named else
                                       "publisher_scope_not_named" if targets and spec["scope_default"] else
                                       "crypto_mentioned_in_body_only" if targets else None),
        targets_mentioned_in_body_only=body_only,
        # Sentiment is scored only toward BTC, ETH or crypto in general (the research question);
        # other named assets (XRP, SOL, DOGE, NFTs...) stay as targets without sentiment.
        sentiment_targets=[t for t in targets if t in ("BTC", "ETH", "crypto_general")],
        related_groups=dict(duplicate_of=None, event_group_id=None, event_group_method=None),
        quality_flags=dict(body_missing=not body, lede_missing=not lede), **(extra or {}))


def parse_wp(src_key):
    d = RAW / src_key
    log = _log(d)
    cats = {}
    for f in sorted(d.glob("categories_p*.json.gz")):
        for c in json.loads(_gz(f)):
            cats[c["id"]] = html.unescape(c["name"])
    docs = []
    for f in sorted(d.glob("posts_p*.json.gz")):
        raw = _gz(f)
        page_no = int(re.search(r"p(\d+)", f.name).group(1))
        retrieved = (log.get(f"posts:p{page_no}") or {}).get("retrieved_at_utc")
        for p in json.loads(raw):
            names = [cats.get(c, str(c)) for c in p.get("categories", [])]
            lang = "de" if "Deutsch" in names else "en"
            pub = _utc_from_gmt(p.get("date_gmt"))
            hrefs = re.findall(r'href="(https?://[^"]+)"', p.get("content", {}).get("rendered") or "")
            off = sorted({h for h in hrefs if re.search(r"sec\.gov|cftc\.gov|kraken\.com|ethereum\.org|bitcoincore\.org|vitalik", h)})
            docs.append(_base(src_key, p["id"], p.get("link"), _text(p["title"]["rendered"]),
                              _text(p.get("excerpt", {}).get("rendered")), _text(p.get("content", {}).get("rendered")),
                              pub, "second", p.get("date_gmt"), f"{d.name}/{f.name}", _sha(raw), retrieved,
                              modified=_utc_from_gmt(p.get("modified_gmt")), categories=names, language=lang,
                              extra=dict(outbound_official_links=off)))
    return docs


def _rss_items(path):
    x = _gz(path).decode("utf-8", "replace")
    for it in re.findall(r"<item>(.*?)</item>", x, re.S):
        g = lambda tag: (re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", it, re.S) or [None, None])[1]
        yield dict(title=_text(re.sub(r"<!\[CDATA\[|\]\]>", "", g("title") or "")), link=(g("link") or "").strip(),
                   pubdate=(g("pubDate") or "").strip(),
                   description=re.sub(r"<!\[CDATA\[|\]\]>", "", g("description") or ""))


def parse_rss(src_key):
    d = RAW / src_key
    log = _log(d)
    feed_e = log.get("feed", {})
    by_url = {}
    for e in log.values():
        if e["key"].startswith("item:"):
            by_url[e.get("listed_url") or e["url"]] = e
    docs = []
    for it in _rss_items(d / "feed.xml.gz"):
        if not it["pubdate"]:
            continue
        local = parsedate_to_datetime(it["pubdate"])
        dt = local.astimezone(timezone.utc)
        if local.year not in (2023, 2024, 2025):
            continue
        # A clock time of exactly 00:00:00 in the feed's own offset means "date only";
        # converting it to UTC would invent a time (e.g. 00:00 -0400 -> 04:00Z).
        midnight_local = local.time() == datetime.min.time()
        e = by_url.get(it["link"])
        body, raw_file, raw_sha, retrieved = _text(it["description"]), f"{d.name}/feed.xml.gz", feed_e.get("sha256"), \
            feed_e.get("retrieved_at_utc")
        precision, original = (("date", local.date().isoformat()) if midnight_local else ("second", it["pubdate"]))
        if midnight_local:
            dt = datetime(local.year, local.month, local.day, tzinfo=timezone.utc)   # calendar date only
        if e:
            page = _gz(d / f"{e['key'][5:]}.html.gz").decode("utf-8", "replace")
            paras = re.findall(r"<p[^>]*>(.*?)</p>", page, re.S)
            body = _text("\n".join(paras)) or body
            raw_file, raw_sha, retrieved = f"{d.name}/{e['key'][5:]}.html.gz", e.get("sha256"), e["retrieved_at_utc"]
            m = re.search(r'"datePublished":"([^"]+)"', page)
            if m and "T00:00:00" not in m.group(1):
                dt, precision, original = timeutils.parse_iso_utc(m.group(1))["published_at_utc"], "second", m.group(1)
        lede = body.split("\n")[0][:600] if body else None
        docs.append(_base(src_key, hashlib.sha1(it["link"].encode()).hexdigest()[:16], it["link"], it["title"], lede,
                          body, dt, precision, original, raw_file, raw_sha, retrieved,
                          extra=dict(feed_pubdate_original=it["pubdate"])))
    return docs


MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}
ABBR = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sept": 9, "sep": 9,
        "oct": 10, "nov": 11, "dec": 12}


def parse_cftc():
    d = RAW / "cftc_press_releases"
    log = _log(d)
    docs = []
    for key, e in log.items():
        if not key.startswith("release:"):
            continue
        pid = key.split(":", 1)[1]
        raw = _gz(d / f"{pid}.html.gz")
        page = raw.decode("utf-8", "replace")
        i = page.find('class="press-release-title"')
        after = page[i:] if i >= 0 else page
        heads = re.findall(r"<h1[^>]*>(.*?)</h1>", after, re.S)
        title = _text(heads[1] if len(heads) > 1 else (heads[0] if heads else ""))
        stop = min([x for x in (after.find("<footer"), after.find("Last Updated")) if x > 0] or [len(after)])
        body = _text("\n".join(re.findall(r"<p[^>]*>(.*?)</p>", after[:stop], re.S)))
        m = re.search(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2}),\s+(20\d\d)", _text(after[:20000]), re.I)
        date = f"{m.group(3)}-{MONTHS[m.group(1).lower()]:02d}-{int(m.group(2)):02d}" if m else None
        dt = datetime.fromisoformat(date).replace(tzinfo=timezone.utc) if date else None
        docs.append(_base("cftc_press_releases", pid, e["url"], title, body.split("\n")[0][:600] if body else None,
                          body, dt, "date" if date else "unknown", date, f"{d.name}/{pid}.html.gz", e.get("sha256"),
                          e["retrieved_at_utc"], extra=dict(release_number=pid)))
    return docs


def parse_sec():
    d = RAW / "sec_newsroom"
    log = _log(d)
    listed_time = {}
    for f in sorted(d.glob("list_*.html.gz")):
        page = _gz(f).decode("utf-8", "replace")
        for m in re.finditer(r'<time[^>]*datetime="([^"]+)"[^>]*>.*?href="/newsroom/(press-releases|speeches-statements)/([^"]+)"',
                             page, re.S):
            listed_time.setdefault((m.group(2), m.group(3)), m.group(1))
    docs = []
    for key, e in log.items():
        if not key.startswith("item:"):
            continue
        _, section, item = key.split(":", 2)
        raw = _gz(d / f"{section}__{item}.html.gz")
        page = raw.decode("utf-8", "replace")
        title = _text((re.search(r'og:title" content="([^"]+)"', page) or [None, ""])[1])
        body_m = re.search(r'field--name-body[^>]*>(.*?)</div>', page, re.S)
        body = _text(body_m.group(1) if body_m else "")
        t = re.search(r'<time datetime="([^"]+)"', page)
        ts = (t.group(1) if t else None) or listed_time.get((section, item))
        src = "sec_press_releases" if section == "press-releases" else "sec_speeches_statements"
        if ts:
            dt, prec = timeutils.parse_iso_utc(ts)["published_at_utc"], "second"
        else:
            m = re.search(r"Washington D\.C\.,\s+([A-Z][a-z]+)\.?\s+(\d{1,2}),\s+(20\d\d)", _text(page))
            dt = datetime(int(m.group(3)), ABBR.get(m.group(1).lower()[:4].rstrip("."), ABBR.get(m.group(1).lower()[:3], 1)),
                          int(m.group(2)), tzinfo=timezone.utc) if m else None
            prec, ts = ("date", dt.date().isoformat()) if dt else ("unknown", None)
        docs.append(_base(src, item, e["url"], title, body.split("\n")[0][:600] if body else None, body, dt, prec, ts,
                          f"{d.name}/{section}__{item}.html.gz", e.get("sha256"), e["retrieved_at_utc"],
                          extra=dict(time_source="sec_page_or_listing_time_element" if t or listed_time.get((section, item))
                                     else "page_dateline_text")))
    return docs


def _norm_title(t):
    return set(w for w in re.sub(r"[^a-z0-9 ]", " ", (t or "").lower()).split() if len(w) > 3)


def group_events(docs):
    """Duplicates and related documents. Explicit links are certain; title similarity is flagged uncertain."""
    by_url = {}
    for d in docs:
        by_url[(d["source_url"] or "").rstrip("/").split("?")[0]] = d["document_id"]
    gid = {}
    # 1. exact duplicate titles within a source and day
    seen = {}
    for d in sorted(docs, key=lambda x: x["document_id"]):
        k = (d["source"]["source_key"], (d["title"] or "").strip().lower(), d["timestamp"]["published_date"])
        if k[1] and k in seen:
            d["related_groups"]["duplicate_of"] = seen[k]
        else:
            seen[k] = d["document_id"]
    # 2. news article links to an official document we collected -> same event (certain)
    official = {u: i for u, i in by_url.items() if re.search(r"sec\.gov|cftc\.gov|kraken\.com|ethereum\.org|bitcoincore|vitalik", u)}
    links = 0
    for d in docs:
        if d["channel"] != "news":
            continue
        for u in d.get("outbound_official_links") or []:
            u = u.split("?")[0].split("#")[0].rstrip("/")
            if u in official:
                g = gid.setdefault(official[u], f"evt:{official[u]}")
                d["related_groups"].update(event_group_id=g, event_group_method="explicit_link_to_official_document",
                                           event_group_certainty="certain")
                links += 1
                break
    # 3. official doc <-> news headline similarity within 2 days (uncertain)
    off_docs = [d for d in docs if d["channel"] != "news" and d["eligibility"]["eligible"] and d["timestamp"]["published_date"]]
    news = [d for d in docs if d["channel"] == "news" and d["eligibility"]["eligible"] and d["timestamp"]["published_date"]]
    by_day = defaultdict(list)
    for n in news:
        by_day[n["timestamp"]["published_date"]].append(n)
    sim = 0
    for o in off_docs:
        ot = _norm_title(o["title"])
        if len(ot) < 4:
            continue
        day = datetime.fromisoformat(o["timestamp"]["published_date"])
        for k in range(0, 3):
            for n in by_day.get((day + timedelta(days=k)).date().isoformat(), []):
                if n["related_groups"]["event_group_id"]:
                    continue
                nt = _norm_title(n["title"])
                if nt and len(ot & nt) / len(ot | nt) >= 0.5:
                    g = gid.setdefault(o["document_id"], f"evt:{o['document_id']}")
                    n["related_groups"].update(event_group_id=g, event_group_method="title_similarity_jaccard>=0.5_within_2_days",
                                               event_group_certainty="uncertain")
                    sim += 1
    for oid, g in gid.items():
        for d in docs:
            if d["document_id"] == oid:
                d["related_groups"].update(event_group_id=g, event_group_method="official_document_anchor",
                                           event_group_certainty="anchor")
    return dict(explicit_link_members=links, title_similarity_members=sim, groups=len(gid))


def from_inputs():
    """Rebuild documents from the compact input CSVs (the pipeline's starting point).
    parse_* functions above are kept to regenerate those CSVs from raw downloads."""
    from . import inputs
    docs = []
    for key in ("newsbtc", "official"):
        for r in inputs.read(key):
            prec = r["precision"]
            if prec == "second":
                pub = datetime.fromisoformat(r["published_at_utc"].replace("Z", "+00:00"))
            elif r["published_date"]:
                pub = datetime.fromisoformat(r["published_date"]).replace(tzinfo=timezone.utc)
            else:
                pub = None
            mod = datetime.fromisoformat(r["modified_at_utc"].replace("Z", "+00:00")) if r["modified_at_utc"] else None
            extra = {}
            if r["source_key"] == "newsbtc":
                extra["outbound_official_links"] = [u for u in r["outbound_official_links"].split(";") if u]
            if r["release_number"]:
                extra["release_number"] = r["release_number"]
            if r["time_source"]:
                extra["time_source"] = r["time_source"]
            docs.append(_base(r["source_key"], r["record_id"], r["url"], r["title"], r["lede"] or None,
                              r.get("body_first_4000") or None, pub, prec, r["published_original"], r["raw_file"],
                              r["raw_sha256"] or None, r["retrieved_at_utc"] or None, modified=mod,
                              categories=[c for c in r["categories"].split(";") if c], language=r["language"],
                              extra=extra))
    return docs


def build(from_raw=False):
    if from_raw:
        docs = parse_wp("newsbtc") + parse_wp("kraken_blog") + parse_cftc() + parse_sec()
        for s in ("ethereum_foundation", "vitalik_blog", "bitcoin_core"):
            docs += parse_rss(s)
    else:
        docs = from_inputs()
    # de-duplicate downloads of the same record (same document_id)
    uniq, dup_dl = {}, 0
    for d in docs:
        if d["document_id"] in uniq:
            dup_dl += 1
            continue
        uniq[d["document_id"]] = d
    docs = list(uniq.values())
    ev = group_events(docs)
    OUT.mkdir(parents=True, exist_ok=True)
    dev = sorted((d for d in docs if d["period"] == "development"), key=lambda d: d["document_id"])
    hold = sorted((d for d in docs if d["period"] == "holdout_2025"), key=lambda d: d["document_id"])
    other = [d for d in docs if d["period"] not in ("development", "holdout_2025")]
    for name, rows in (("documents_development.jsonl", dev), ("documents_holdout_2025.jsonl", hold)):
        with (OUT / name).open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    cov = Counter()
    for d in dev + hold:
        for t in (d["targets"] or ["none"]):
            cov[(d["period"], (d["timestamp"]["published_date"] or "unknown")[:7], d["source"]["source_key"],
                 d["channel"], d["actor"]["actor_type"], t, d["eligibility"]["eligible"])] += 1
    with (OUT / "coverage_monthly.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["period", "month", "source_key", "channel", "actor_type", "target", "eligible", "document_target_rows"])
        for k, n in sorted(cov.items(), key=lambda kv: [str(x) for x in kv[0]]):
            w.writerow([*k, n])
    def by(rows, f):
        return dict(Counter(f(d) for d in rows))
    summary = dict(
        processing_version=EXP_VERSION, rules_version=R.RULES_VERSION,
        collected_records=len(docs) + dup_dl, duplicate_downloads_removed=dup_dl,
        outside_2023_2025=len(other),
        development=dict(documents=len(dev), eligible=sum(d["eligibility"]["eligible"] for d in dev),
                         by_source=by(dev, lambda d: d["source"]["source_key"]),
                         eligible_by_source=by([d for d in dev if d["eligibility"]["eligible"]], lambda d: d["source"]["source_key"]),
                         ineligible_reasons=dict(Counter(r for d in dev for r in d["eligibility"]["reasons"])),
                         eligible_by_content_type=by([d for d in dev if d["eligibility"]["eligible"]], lambda d: d["content_type"]),
                         eligible_by_precision=by([d for d in dev if d["eligibility"]["eligible"]], lambda d: d["timestamp"]["precision"]),
                         eligible_document_target_pairs=sum(len(d["targets"]) for d in dev if d["eligibility"]["eligible"]),
                         eligible_targets=dict(Counter(t for d in dev if d["eligibility"]["eligible"] for t in d["targets"])),
                         target_basis=by([d for d in dev if d["eligibility"]["eligible"]], lambda d: d["target_basis"]),
                         duplicates_flagged=sum(bool(d["related_groups"]["duplicate_of"]) for d in dev)),
        holdout_2025=dict(documents=len(hold), eligible=sum(d["eligibility"]["eligible"] for d in hold),
                          by_source=by(hold, lambda d: d["source"]["source_key"])),
        event_grouping=ev)
    (OUT / "coverage_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    with (OUT / "event_groups.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["event_group_id", "document_id", "source_key", "published_date", "method", "certainty", "title"])
        for d in dev + hold:
            g = d["related_groups"]
            if g["event_group_id"]:
                w.writerow([g["event_group_id"], d["document_id"], d["source"]["source_key"], d["timestamp"]["published_date"],
                            g["event_group_method"], g.get("event_group_certainty"), (d["title"] or "")[:120]])
    return summary


def main(argv=None):
    print(json.dumps(build(from_raw="--from-raw" in (argv or [])), indent=2))
