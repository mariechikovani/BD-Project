"""Systematic collection of additional public-information sources (expansion v1).

Every source is collected for 2023-01-01 .. 2025-12-31 (2025 kept separate
downstream). All result pages within the documented scope are requested,
raw responses are saved gzip-compressed with genuine retrieval times, and
every request is logged. Collection is resumable: successful pages are skipped.

    python src/run_text_pipeline.py collect wp newsbtc
    python src/run_text_pipeline.py collect wp kraken_blog
    python src/run_text_pipeline.py collect rss ethereum_foundation|vitalik_blog|bitcoin_core
    python src/run_text_pipeline.py collect cftc

Access rules followed: robots.txt allows these paths; requests are sequential
with a delay; no bot-detection, login or paywall is bypassed (sources that
challenged automated access were excluded).
"""
import gzip
import hashlib
import json
import re
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from . import config, timeutils
UA = "BD-Project-university-research/1.0 (systematic public-information collection; university project)"


def fetch(url):
    """GET with an identifying User-Agent; returns body, status and WordPress paging headers."""
    import gzip as _gz
    import urllib.error
    import urllib.request
    started = datetime.now(timezone.utc)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*",
                                               "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                body = _gz.decompress(body)
            ctype = resp.headers.get("Content-Type", "")
            ok = resp.status == 200 and not (b"challenges.cloudflare.com" in body[:3000])
            return dict(ok=ok, status=resp.status, body=body, content_type=ctype,
                        total=resp.headers.get("X-WP-Total"), total_pages=resp.headers.get("X-WP-TotalPages"),
                        retrieved_at_utc=timeutils.iso_z(started),
                        error=None if ok else "bot-check page returned; not bypassed")
    except urllib.error.HTTPError as exc:
        return dict(ok=False, status=exc.code, error=f"HTTP {exc.code}", retrieved_at_utc=timeutils.iso_z(started))
    except Exception as exc:
        return dict(ok=False, status=None, error=f"{type(exc).__name__}: {exc}",
                    retrieved_at_utc=timeutils.iso_z(started))

BASE = config.ROOT / "data/raw/text_sources"
DELAY = 2.0
START, END = "2023-01-01T00:00:00", "2026-01-01T00:00:00"

WP_SOURCES = {
    "newsbtc": dict(api="https://www.newsbtc.com/wp-json/wp/v2", publisher="NewsBTC",
                    channel="news", actor_type="publisher"),
    "kraken_blog": dict(api="https://blog.kraken.com/wp-json/wp/v2", publisher="Kraken",
                        channel="official_website", actor_type="exchange"),
}
RSS_SOURCES = {
    "ethereum_foundation": dict(url="https://blog.ethereum.org/en/feed.xml", fetch_items=True),
    # The feed still lists vitalik.ca links; that domain no longer resolves (DNS failure,
    # 2026-11-01). The same paths are served at vitalik.eth.limo; the mapping is logged.
    "vitalik_blog": dict(url="https://vitalik.eth.limo/feed.xml", fetch_items=True,
                         host_map={"https://vitalik.ca/": "https://vitalik.eth.limo/"}),
    "bitcoin_core": dict(url="https://bitcoincore.org/en/rss.xml", fetch_items=False),
}
WP_FIELDS = "id,date,date_gmt,modified,modified_gmt,link,title,excerpt,content,categories,tags,author,type,status,lang"


def _log(path, entry):
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def _done(log_path):
    done = set()
    if log_path.exists():
        for line in log_path.open():
            e = json.loads(line)
            if e.get("ok"):
                done.add(e["key"])
    return done


def _save(path, body: bytes):
    with gzip.open(path, "wb") as g:
        g.write(body)
    return hashlib.sha256(body).hexdigest()


def collect_wp(name):
    spec = WP_SOURCES[name]
    out = BASE / name
    out.mkdir(parents=True, exist_ok=True)
    log = out / "fetch_log.jsonl"
    done = _done(log)
    for kind in ("categories", "tags", "users"):
        key = f"taxonomy:{kind}"
        if key in done:
            continue
        page, pages = 1, 1
        while page <= pages:
            url = f"{spec['api']}/{kind}?per_page=100&page={page}"
            r = fetch(url)
            e = dict(key=f"{key}:p{page}", url=url, ok=r["ok"], status=r["status"],
                     retrieved_at_utc=r["retrieved_at_utc"], error=r.get("error"))
            if r["ok"]:
                pages = min(int(r.get("total_pages") or 1), 300)
                e["sha256"] = _save(out / f"{kind}_p{page:03d}.json.gz", r["body"])
            _log(log, e)
            page += 1
            time.sleep(DELAY)
            if not r["ok"]:
                break
        _log(log, dict(key=key, ok=True, note="taxonomy complete"))
    page, total_pages = 1, None
    while total_pages is None or page <= total_pages:
        key = f"posts:p{page}"
        qs = urllib.parse.urlencode(dict(per_page=100, page=page, after=START, before=END, orderby="date",
                                         order="asc", _fields=WP_FIELDS))
        url = f"{spec['api']}/posts?{qs}"
        if key in done and (out / f"posts_p{page:04d}.json.gz").exists() and total_pages is not None:
            page += 1
            continue
        r = fetch(url)
        e = dict(key=key, url=url, ok=r["ok"], status=r["status"], retrieved_at_utc=r["retrieved_at_utc"],
                 error=r.get("error"))
        if r["ok"]:
            total_pages = int(r.get("total_pages") or 1)
            e.update(sha256=_save(out / f"posts_p{page:04d}.json.gz", r["body"]),
                     total=r.get("total"), total_pages=total_pages, items=len(json.loads(r["body"])))
        _log(log, e)
        print(name, key, r["status"], f"/{total_pages}", flush=True)
        if not r["ok"]:
            if total_pages is None:
                raise SystemExit(f"first page failed: {r.get('error')}")
            time.sleep(DELAY * 5)      # one retry, then move on (logged as incomplete)
            r = fetch(url)
            if r["ok"]:
                e2 = dict(key=key, url=url, ok=True, status=r["status"], retrieved_at_utc=r["retrieved_at_utc"],
                          sha256=_save(out / f"posts_p{page:04d}.json.gz", r["body"]),
                          items=len(json.loads(r["body"])), retry=True)
                _log(log, e2)
        page += 1
        time.sleep(DELAY)


def collect_rss(name):
    spec = RSS_SOURCES[name]
    out = BASE / name
    out.mkdir(parents=True, exist_ok=True)
    log = out / "fetch_log.jsonl"
    done = _done(log)
    r = fetch(spec["url"])
    _log(log, dict(key="feed", url=spec["url"], ok=r["ok"], status=r["status"],
                   retrieved_at_utc=r["retrieved_at_utc"],
                   sha256=_save(out / "feed.xml.gz", r["body"]) if r["ok"] else None))
    if not r["ok"] or not spec["fetch_items"]:
        return
    feed = r["body"].decode("utf-8", "replace")
    for it in re.findall(r"<item>(.*?)</item>", feed, re.S):
        link = re.search(r"<link>([^<]+)</link>", it)
        date = re.search(r"<pubDate>([^<]+)</pubDate>", it)
        if not link or not date or not re.search(r"\b202[345]\b", date.group(1)):
            continue
        listed = link.group(1).strip()
        url = listed
        for old, new in spec.get("host_map", {}).items():
            url = url.replace(old, new)
        key = "item:" + hashlib.sha1(listed.encode()).hexdigest()[:16]
        if key in done:
            continue
        time.sleep(DELAY)
        p = fetch(url)
        _log(log, dict(key=key, url=url, listed_url=listed, ok=p["ok"], status=p["status"],
                       retrieved_at_utc=p["retrieved_at_utc"],
                       error=p.get("error"),
                       sha256=_save(out / f"{key[5:]}.html.gz", p["body"]) if p["ok"] else None))
        print(name, url, p["status"], flush=True)


CFTC_LIST = "https://www.cftc.gov/PressRoom/PressReleases?page={page}"


def collect_cftc():
    out = BASE / "cftc_press_releases"
    out.mkdir(parents=True, exist_ok=True)
    log = out / "fetch_log.jsonl"
    done = _done(log)
    ids, page = [], 0
    while True:
        url = CFTC_LIST.format(page=page)
        r = fetch(url)
        _log(log, dict(key=f"list:p{page}:{datetime.now(timezone.utc).date()}", url=url, ok=r["ok"],
                       status=r["status"], retrieved_at_utc=r["retrieved_at_utc"],
                       sha256=_save(out / f"list_p{page:03d}.html.gz", r["body"]) if r["ok"] else None))
        if not r["ok"]:
            break
        found = re.findall(r'href="/PressRoom/PressReleases/(\d+-(\d\d))"', r["body"].decode("utf-8", "replace"))
        yrs = {int(y) for _, y in found}
        ids += [i for i, y in found if y in ("23", "24", "25")]
        print("cftc list", page, sorted(yrs), flush=True)
        if found and max(yrs) < 23:
            break
        page += 1
        time.sleep(DELAY)
    for pid in sorted(set(ids)):
        key = f"release:{pid}"
        if key in done:
            continue
        time.sleep(DELAY)
        url = f"https://www.cftc.gov/PressRoom/PressReleases/{pid}"
        p = fetch(url)
        _log(log, dict(key=key, url=url, ok=p["ok"], status=p["status"], retrieved_at_utc=p["retrieved_at_utc"],
                       error=p.get("error"),
                       sha256=_save(out / f"{pid}.html.gz", p["body"]) if p["ok"] else None))
        print("cftc", pid, p["status"], flush=True)


# ------------------------------------------------------------------ SEC
# SEC fair-access policy: automated requests must declare a contact. Approved by
# Jade (2026-11-01) to use her address, for SEC requests only. Max ~0.5 req/s here.
SEC_UA = "BD-Project-university-research/1.0 jadebks8@gmail.com"
SEC_SECTIONS = {
    # 2025 URLs append a title slug ("2025-146-deputy-director-..."); capture it too.
    "press-releases": r'href="/newsroom/press-releases/(20\d\d-\d+(?:-[a-z0-9-]+)?)"',
    "speeches-statements": r'href="/newsroom/speeches-statements/([a-z0-9-]+)"',
}


def _sec_fetch(url):
    global UA
    saved, UA = UA, SEC_UA
    try:
        return fetch(url)
    finally:
        UA = saved


def collect_sec():
    out = BASE / "sec_newsroom"
    out.mkdir(parents=True, exist_ok=True)
    log = out / "fetch_log.jsonl"
    done = _done(log)
    for section, pat in SEC_SECTIONS.items():
        for year in (2023, 2024, 2025):
            ids, page, empty = [], 0, 0
            while page < 120:
                url = f"https://www.sec.gov/newsroom/{section}?year={year}&page={page}"
                r = _sec_fetch(url)
                _log(log, dict(key=f"list:{section}:{year}:p{page}", url=url, ok=r["ok"], status=r["status"],
                               retrieved_at_utc=r["retrieved_at_utc"], error=r.get("error"),
                               sha256=_save(out / f"list_{section}_{year}_p{page:03d}.html.gz", r["body"])
                               if r["ok"] else None))
                if not r["ok"]:
                    break
                found = [x for x in dict.fromkeys(re.findall(pat, r["body"].decode("utf-8", "replace")))
                         if x != "speeches-statements-archive"]
                new = [x for x in found if x not in ids]
                print("sec list", section, year, page, len(new), flush=True)
                if not new:
                    empty += 1
                    if empty >= 1:
                        break
                ids += new
                page += 1
                time.sleep(DELAY)
            for item in ids:
                key = f"item:{section}:{item}"
                if key in done:
                    continue
                time.sleep(DELAY)
                url = f"https://www.sec.gov/newsroom/{section}/{item}"
                p = _sec_fetch(url)
                _log(log, dict(key=key, url=url, ok=p["ok"], status=p["status"], retrieved_at_utc=p["retrieved_at_utc"],
                               error=p.get("error"), list_year=year,
                               sha256=_save(out / f"{section}__{item}.html.gz", p["body"]) if p["ok"] else None))


def main(argv=None):
    argv = argv or []
    if argv[:1] == ["wp"]:
        collect_wp(argv[1])
    elif argv[:1] == ["rss"]:
        collect_rss(argv[1])
    elif argv[:1] == ["cftc"]:
        collect_cftc()
    elif argv[:1] == ["sec"]:
        collect_sec()
    else:
        print(__doc__)
