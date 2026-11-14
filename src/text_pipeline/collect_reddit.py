"""
    python src/run_text_pipeline.py reddit collect
    python src/run_text_pipeline.py reddit status
"""
import gzip
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from . import config

API = "https://arctic-shift.photon-reddit.com/api/posts/search"
SUBREDDITS = ["CryptoCurrency", "Bitcoin", "CryptoMarkets", "ethereum", "btc", "ethfinance"]
FIELDS = ["id", "created_utc", "retrieved_on", "subreddit", "author", "title", "selftext",
          "score", "num_comments", "link_flair_text", "over_18"]
OUT = config.ROOT / "data/raw/social/reddit"
UA = {"User-Agent": "BD-Project university research (Arctic Shift archive reader)"}
PAUSE = 0.7


def months():
    for y in (2023, 2024, 2025):
        for m in range(1, 13):
            start = datetime(y, m, 1, tzinfo=timezone.utc)
            end = datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc)
            yield f"{y}-{m:02d}", int(start.timestamp()), int(end.timestamp())


def fetch(params):
    url = API + "?" + urllib.parse.urlencode(params)
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                body = json.load(r)
            if body.get("error"):
                raise RuntimeError(body["error"])
            return body.get("data") or []
        except urllib.error.HTTPError as exc:
            if exc.code == 400:
                raise
            wait = 5 * (attempt + 1)
            print(f"  retry in {wait}s: {exc}", flush=True)
            time.sleep(wait)
        except (urllib.error.URLError, RuntimeError, TimeoutError, json.JSONDecodeError) as exc:
            wait = 5 * (attempt + 1)
            print(f"  retry in {wait}s: {exc}", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"failed after retries: {url}")


def collect_month(sub, label, start, end):
    path = OUT / sub / f"{label}.jsonl.gz"
    done = path.with_suffix(".done")
    if done.exists():
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    seen, after, n = set(), start, 0
    tmp = path.with_suffix(".part")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        while True:
            rows = fetch(dict(subreddit=sub, after=after, before=end, limit=100, sort="asc",
                              fields=",".join(FIELDS)))
            time.sleep(PAUSE)
            new = [r for r in rows if r["id"] not in seen]
            for r in new:
                seen.add(r["id"])
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += len(new)
            if len(rows) < 100:
                break
            last = int(rows[-1]["created_utc"])
            after = last if new else last + 1
    tmp.rename(path)
    done.write_text(json.dumps(dict(posts=n, finished_at_utc=datetime.now(timezone.utc).isoformat(
        timespec="seconds"))))
    return n


def status():
    total = 0
    for sub in SUBREDDITS:
        files = sorted((OUT / sub).glob("*.done")) if (OUT / sub).exists() else []
        n = sum(json.loads(p.read_text())["posts"] for p in files)
        total += n
        print(f"r/{sub}: {len(files)}/36 months, {n:,} posts")
    print(f"total {total:,} posts")


def main(argv=None):
    argv = argv or []
    if argv[:1] == ["status"]:
        return status()
    if argv[:1] != ["collect"]:
        print(__doc__)
        return
    subs = argv[1:] or SUBREDDITS
    for sub in subs:
        for label, start, end in months():
            n = collect_month(sub, label, start, end)
            if n is not None:
                print(f"r/{sub} {label}: {n:,} posts", flush=True)
    status()
