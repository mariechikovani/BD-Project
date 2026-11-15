"""
    python src/run_text_pipeline.py hourly-prices
"""
import csv
import gzip
import hashlib
import io
import urllib.request
import zipfile
from datetime import datetime, timezone

from . import config

BASE = "https://data.binance.vision/data/spot/monthly/klines"
SYMBOLS = {"BTCUSDT": "BTC", "ETHUSDT": "ETH"}
FIRST, LAST = (2022, 12), (2026, 1)
RAW = config.ROOT / "data/raw/crypto_hourly"
OUT = config.ROOT / "data/processed/text/sentiment-v2/hourly_prices.csv.gz"


def months():
    y, m = FIRST
    while (y, m) <= LAST:
        yield f"{y}-{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "BD-Project"}), timeout=60) as r:
        return r.read()


def get_month(symbol, month):
    name = f"{symbol}-1h-{month}.zip"
    path = RAW / symbol / name
    expected = fetch(f"{BASE}/{symbol}/1h/{name}.CHECKSUM").decode().split()[0]
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(fetch(f"{BASE}/{symbol}/1h/{name}"))
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected:
        path.unlink()
        raise RuntimeError(f"checksum mismatch for {name}")
    return path


def to_utc(value):
    v = int(value)
    seconds = v / 1_000_000 if v >= 10**14 else v / 1000
    return datetime.fromtimestamp(seconds, timezone.utc)


def main(argv=None):
    rows = []
    for symbol, asset in SYMBOLS.items():
        for month in months():
            with zipfile.ZipFile(get_month(symbol, month)) as z:
                text = z.read(z.namelist()[0]).decode()
            for rec in csv.reader(io.StringIO(text)):
                if not rec or not rec[0].isdigit():
                    continue
                rows.append(dict(asset=asset, hour_open_utc=to_utc(rec[0]).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                 open=rec[1], high=rec[2], low=rec[3], close=rec[4],
                                 volume_base=rec[5], volume_quote=rec[7], trades=rec[8]))
        print(f"{asset}: {sum(r['asset'] == asset for r in rows):,} hours")
    rows.sort(key=lambda r: (r["asset"], r["hour_open_utc"]))
    keys = [(r["asset"], r["hour_open_utc"]) for r in rows]
    if len(keys) != len(set(keys)):
        raise RuntimeError("duplicate hours")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT, "wt", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {OUT.relative_to(config.ROOT)} ({len(rows):,} rows)")
