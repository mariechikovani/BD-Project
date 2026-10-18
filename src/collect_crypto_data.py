"""Step 1 of 3: download Binance monthly daily-candle archives for BTCUSDT and ETHUSDT.

What it does
------------
For every month from 2022-11 to 2026-01 (39 months) and both symbols (78 files):
  1. Download the ZIP and its .CHECKSUM file from data.binance.vision.
  2. Verify the ZIP's SHA-256 against the published checksum.
  3. Write one row per file to data/raw/crypto/collection_log.csv.
  4. Stop with a clear error if any file is missing or fails verification.

ZIP files are saved byte-for-byte and never modified. If a ZIP already exists
locally and still matches its checksum, it is kept instead of re-downloaded.

Usage (from the repository root):
    python src/collect_crypto_data.py
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://data.binance.vision/data/spot/monthly/klines"
SYMBOLS = ["BTCUSDT", "ETHUSDT"]
INTERVAL = "1d"
FIRST_MONTH = (2022, 11)
LAST_MONTH = (2026, 1)

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = REPO_ROOT / "data" / "raw" / "crypto"
LOG_PATH = RAW_DIR / "collection_log.csv"
LOG_COLUMNS = [
    "symbol",
    "archive_month",
    "source_url",
    "retrieved_at_utc",
    "local_filename",
    "checksum_verified",
    "download_status",
]


def month_range(first: tuple[int, int], last: tuple[int, int]) -> list[str]:
    """Return ['2022-11', '2022-12', ..., '2026-01'] inclusive."""
    year, month = first
    months = []
    while (year, month) <= last:
        months.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return months


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url: str, timeout: int = 60) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "BD-Project crypto collector"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def parse_checksum(text: str, expected_filename: str) -> str:
    """Binance .CHECKSUM files look like: '<sha256>  BTCUSDT-1d-2023-01.zip'."""
    parts = text.strip().split()
    if len(parts) < 1 or len(parts[0]) != 64:
        raise ValueError(f"unrecognised checksum file content: {text!r}")
    if len(parts) >= 2 and parts[1].lstrip("*") != expected_filename:
        raise ValueError(f"checksum file names {parts[1]!r}, expected {expected_filename!r}")
    return parts[0].lower()


def collect_one(symbol: str, month: str, base_url: str, refresh: bool) -> dict:
    filename = f"{symbol}-{INTERVAL}-{month}.zip"
    zip_url = f"{base_url}/{symbol}/{INTERVAL}/{filename}"
    target_dir = RAW_DIR / symbol
    target_dir.mkdir(parents=True, exist_ok=True)
    zip_path = target_dir / filename
    checksum_path = target_dir / f"{filename}.CHECKSUM"

    row = {
        "symbol": symbol,
        "archive_month": month,
        "source_url": zip_url,
        "retrieved_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "local_filename": str(zip_path.relative_to(REPO_ROOT)),
        "checksum_verified": False,
        "download_status": "",
    }

    try:
        checksum_bytes = fetch(f"{zip_url}.CHECKSUM")
        expected = parse_checksum(checksum_bytes.decode("utf-8"), filename)
        checksum_path.write_bytes(checksum_bytes)

        if zip_path.exists() and not refresh and sha256_of(zip_path) == expected:
            row["download_status"] = "already_present_verified"
            row["checksum_verified"] = True
            return row

        data = fetch(zip_url)
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected:
            row["download_status"] = f"checksum_mismatch expected={expected} got={actual}"
            return row  # do not write a corrupt file

        zip_path.write_bytes(data)
        row["checksum_verified"] = True
        row["download_status"] = "downloaded"
    except urllib.error.HTTPError as err:
        row["download_status"] = f"http_error {err.code}"
    except urllib.error.URLError as err:
        row["download_status"] = f"network_error {err.reason}"
    except (ValueError, OSError) as err:
        row["download_status"] = f"error {err}"
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default=BASE_URL, help="archive root (only change for testing)")
    parser.add_argument("--refresh", action="store_true", help="re-download even if a verified ZIP exists")
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    months = month_range(FIRST_MONTH, LAST_MONTH)
    rows = []
    for symbol in SYMBOLS:
        for month in months:
            row = collect_one(symbol, month, args.base_url.rstrip("/"), args.refresh)
            rows.append(row)
            print(f"{symbol} {month}: {row['download_status']}")

    with LOG_PATH.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LOG_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    failures = [r for r in rows if not r["checksum_verified"]]
    expected_total = len(SYMBOLS) * len(months)
    print(f"\nLog written to {LOG_PATH.relative_to(REPO_ROOT)}")
    print(f"{len(rows) - len(failures)}/{expected_total} files verified.")
    if failures:
        print("\nFAILED downloads (fix these before cleaning):", file=sys.stderr)
        for r in failures:
            print(f"  {r['symbol']} {r['archive_month']}: {r['download_status']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
