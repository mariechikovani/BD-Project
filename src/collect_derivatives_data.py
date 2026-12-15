"""
    python src/collect_derivatives_data.py

Downloads Binance USD-M perpetual futures data for BTCUSDT and ETHUSDT from the public
archive (data.binance.vision, no API key):

- fundingRate (monthly files): the funding rate set every 8 hours. Positive funding means
  traders holding long positions pay those holding short positions (crowded longs).
- metrics (daily files): 5-minute snapshots of open interest, the top-trader and
  all-account long/short ratios, and the taker buy/sell volume ratio.

Every file is checked against Binance's published SHA-256 before it is kept, and
already verified files are skipped on a re-run. Each file and each error is logged in
data/raw/derivatives/collection_log.csv. Raw files are not committed (see .gitignore).
"""
import csv
import hashlib
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW = REPO_ROOT / "data" / "raw" / "derivatives"
BASE = "https://data.binance.vision/data/futures/um"
SYMBOLS = ["BTCUSDT", "ETHUSDT"]
FIRST_DAY, LAST_DAY = "2022-12-01", "2025-12-31"
WORKERS = 8


def jobs():
    months = pd.period_range(FIRST_DAY[:7], LAST_DAY[:7], freq="M")
    days = pd.date_range(FIRST_DAY, LAST_DAY, freq="D")
    out = []
    for s in SYMBOLS:
        out += [("fundingRate", s, f"monthly/fundingRate/{s}/{s}-fundingRate-{m}.zip") for m in months]
        out += [("metrics", s, f"daily/metrics/{s}/{s}-metrics-{d:%Y-%m-%d}.zip") for d in days]
    return out


def fetch(url, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "BD-Project"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            time.sleep(2 ** i)
        except (urllib.error.URLError, TimeoutError):
            time.sleep(2 ** i)
    raise RuntimeError(f"failed after {tries} tries: {url}")


def download(job):
    kind, symbol, rel = job
    path = RAW / kind / symbol / Path(rel).name
    ok_marker = path.with_suffix(".zip.verified")
    if path.exists() and ok_marker.exists():
        return dict(kind=kind, symbol=symbol, file=path.name, status="already_verified", sha256=ok_marker.read_text())
    try:
        expected = fetch(f"{BASE}/{rel}.CHECKSUM").decode().split()[0]
        data = fetch(f"{BASE}/{rel}")
    except Exception as e:  # noqa: BLE001 - every failure is logged, nothing is kept
        return dict(kind=kind, symbol=symbol, file=path.name, status=f"error: {e}", sha256="")
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        return dict(kind=kind, symbol=symbol, file=path.name, status="checksum_mismatch", sha256=actual)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    ok_marker.write_text(actual)
    return dict(kind=kind, symbol=symbol, file=path.name, status="verified", sha256=actual)


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    todo = jobs()
    with ThreadPoolExecutor(WORKERS) as pool:
        log = list(pool.map(download, todo))
    with open(RAW / "collection_log.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["kind", "symbol", "file", "status", "sha256"])
        w.writeheader()
        w.writerows(sorted(log, key=lambda r: (r["kind"], r["symbol"], r["file"])))
    bad = [r for r in log if r["status"] not in ("verified", "already_verified")]
    print(f"{len(log) - len(bad):,} of {len(log):,} files verified; log in {RAW.relative_to(REPO_ROOT)}")
    for r in bad[:20]:
        print("  ", r["file"], r["status"])
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
