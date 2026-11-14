"""
    python src/run_text_pipeline.py telegram collect
    python src/run_text_pipeline.py telegram status
"""
import gzip
import html
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from . import config

CHANNELS = {
    "wublockchainenglish": "journalist",
    "lookonchainchannel": "onchain_analyst",
    "cointelegraph": "news_outlet",
    "CoinDeskGlobal": "news_outlet",
    "binance_announcements": "exchange",
    "whale_alert_io": "automated_transfer_alerts",
}
START, END = "2023-01-01", "2026-01-01"
OUT = config.ROOT / "data/raw/social/telegram"
UA = {"User-Agent": "Mozilla/5.0 (BD-Project university research)"}
PAUSE = 1.0

MSG = re.compile(r'<div class="tgme_widget_message_wrap.*?(?=<div class="tgme_widget_message_wrap|\Z)', re.S)


def get(url):
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
                return r.read().decode("utf-8", "ignore")
        except (urllib.error.URLError, TimeoutError) as exc:
            wait = 5 * (attempt + 1)
            print(f"  retry in {wait}s: {exc}", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"failed after retries: {url}")


def text_of(fragment):
    fragment = re.sub(r"<br\s*/?>", "\n", fragment)
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def parse(page, channel):
    out = []
    for block in MSG.findall(page):
        pid = re.search(rf'data-post="{re.escape(channel)}/(\d+)"', block, re.I)
        when = re.search(r'<time[^>]*datetime="([^"]+)"', block)
        if not pid or not when:
            continue
        body = re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', block, re.S)
        views = re.search(r'<span class="tgme_widget_message_views">([^<]+)</span>', block)
        fwd = re.search(r'tgme_widget_message_forwarded_from_name[^>]*>(?:<[^>]+>)*([^<]+)', block)
        out.append(dict(
            message_id=int(pid.group(1)),
            published_at=when.group(1),
            text=text_of(body.group(1)) if body else "",
            views=views.group(1).strip() if views else None,
            forwarded_from=html.unescape(fwd.group(1)).strip() if fwd else None,
            has_media=("tgme_widget_message_photo" in block or "tgme_widget_message_video" in block),
        ))
    return out


def to_utc(stamp):
    return datetime.fromisoformat(stamp).astimezone(timezone.utc)


def collect_channel(channel):
    folder = OUT / channel
    done = folder / "done.json"
    if done.exists():
        return None
    (folder / "pages").mkdir(parents=True, exist_ok=True)
    rows, before, page_no = {}, None, 0
    while True:
        url = f"https://t.me/s/{channel}" + (f"?before={before}" if before else "")
        page = get(url)
        page_no += 1
        with gzip.open(folder / "pages" / f"{page_no:05d}.html.gz", "wt", encoding="utf-8") as f:
            f.write(page)
        msgs = parse(page, channel)
        time.sleep(PAUSE)
        if not msgs:
            break
        for m in msgs:
            day = to_utc(m["published_at"]).date().isoformat()
            if START <= day < END:
                m["published_at_utc"] = to_utc(m["published_at"]).isoformat().replace("+00:00", "Z")
                rows[m["message_id"]] = m
        oldest = min(m["message_id"] for m in msgs)
        if to_utc(min(msgs, key=lambda m: m["message_id"])["published_at"]).date().isoformat() < START:
            break
        if before is not None and oldest >= before:
            break
        before = oldest
        if page_no % 50 == 0:
            print(f"  {channel}: {page_no} pages, {len(rows):,} messages kept", flush=True)
    with gzip.open(folder / "messages.jsonl.gz", "wt", encoding="utf-8") as f:
        for mid in sorted(rows):
            f.write(json.dumps(dict(channel=channel, channel_type=CHANNELS.get(channel), **rows[mid]),
                               ensure_ascii=False) + "\n")
    done.write_text(json.dumps(dict(messages=len(rows), pages=page_no,
                                    finished_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"))))
    return len(rows)


def status():
    total = 0
    for ch in CHANNELS:
        d = OUT / ch / "done.json"
        n = json.loads(d.read_text())["messages"] if d.exists() else 0
        total += n
        print(f"{ch}: {'done' if d.exists() else 'not finished'}, {n:,} messages")
    print(f"total {total:,} messages")


def main(argv=None):
    argv = argv or []
    if argv[:1] == ["status"]:
        return status()
    if argv[:1] != ["collect"]:
        print(__doc__)
        return
    for ch in argv[1:] or list(CHANNELS):
        n = collect_channel(ch)
        if n is not None:
            print(f"{ch}: {n:,} messages in 2023-2025", flush=True)
    status()
