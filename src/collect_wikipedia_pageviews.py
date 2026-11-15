"""Collect daily Wikipedia Pageviews for Bitcoin and Ethereum."""

import csv
import json
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

BASE_URL = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article"
PROJECT = "en.wikipedia.org"
ACCESS = "all-access"
AGENT = "user"
GRANULARITY = "daily"
USER_AGENT = "BD-Project Wikipedia pageviews collector/1.0 (https://github.com/mchikovaniieu2024-create/BD-Project)"
START_DATE = date(2022, 12, 31)
END_DATE = date(2025, 12, 30)
ASSETS = [("BTC", "Bitcoin"), ("ETH", "Ethereum")]
COLUMNS = [
    "crypto_asset",
    "article_title",
    "pageview_date_utc",
    "page_views",
    "available_at_utc",
    "access",
    "agent",
]

REPO_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_PATH = REPO_ROOT / "data" / "processed" / "wikipedia" / "pageviews_daily.csv"


def fetch_pageviews(article_title: str) -> dict[date, int]:
    article = urllib.parse.quote(article_title.replace(" ", "_"), safe="")
    start = START_DATE.strftime("%Y%m%d") + "00"
    end = END_DATE.strftime("%Y%m%d") + "00"
    url = (
        f"{BASE_URL}/{PROJECT}/{ACCESS}/{AGENT}/{article}/"
        f"{GRANULARITY}/{start}/{end}"
    )
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(
            f"Wikimedia Pageviews request for {article_title!r} "
            f"failed with HTTP {error.code}"
        ) from error
    except urllib.error.URLError as error:
        raise RuntimeError(
            f"Wikimedia Pageviews request for {article_title!r} failed: {error}"
        ) from error

    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError(f"Unexpected Pageviews response for {article_title!r}")

    pageviews = {}
    for item in payload["items"]:
        timestamp = datetime.strptime(item["timestamp"], "%Y%m%d%H")
        if timestamp.hour != 0:
            raise ValueError(
                f"Unexpected non-midnight Pageviews timestamp: {item['timestamp']!r}"
            )
        pageview_date = timestamp.date()
        if not START_DATE <= pageview_date <= END_DATE:
            raise ValueError(
                f"Pageviews response date {pageview_date} is outside the requested range"
            )
        if pageview_date in pageviews:
            raise ValueError(
                f"Duplicate Pageviews date {pageview_date} for {article_title!r}"
            )
        views = item["views"]
        if not isinstance(views, int):
            raise ValueError(
                f"Unexpected Pageviews value for {article_title!r} on {pageview_date}"
            )
        pageviews[pageview_date] = views

    return pageviews


def main() -> None:
    rows = []
    expected_rows_per_asset = (END_DATE - START_DATE).days + 1

    for crypto_asset, article_title in ASSETS:
        pageviews = fetch_pageviews(article_title)
        current_date = START_DATE
        while current_date <= END_DATE:
            available_at = datetime.combine(
                current_date + timedelta(days=1),
                time.min,
                tzinfo=timezone.utc,
            )
            rows.append(
                {
                    "crypto_asset": crypto_asset,
                    "article_title": article_title,
                    "pageview_date_utc": current_date.isoformat(),
                    "page_views": pageviews.get(current_date),
                    "available_at_utc": available_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "access": ACCESS,
                    "agent": AGENT,
                }
            )
            current_date += timedelta(days=1)

    counts = Counter(
        (row["crypto_asset"], row["pageview_date_utc"]) for row in rows
    )
    duplicate_keys = sum(count - 1 for count in counts.values() if count > 1)

    for crypto_asset, _ in ASSETS:
        asset_rows = [row for row in rows if row["crypto_asset"] == crypto_asset]
        if len(asset_rows) != expected_rows_per_asset:
            raise ValueError(
                f"{crypto_asset} calendar has {len(asset_rows)} rows; "
                f"expected {expected_rows_per_asset}"
            )
        if (
            asset_rows[0]["pageview_date_utc"] != START_DATE.isoformat()
            or asset_rows[-1]["pageview_date_utc"] != END_DATE.isoformat()
        ):
            raise ValueError(f"{crypto_asset} calendar does not cover the requested range")

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_PATH.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    for crypto_asset, _ in ASSETS:
        asset_rows = [row for row in rows if row["crypto_asset"] == crypto_asset]
        missing_values = sum(row["page_views"] is None for row in asset_rows)
        print(
            f"{crypto_asset}: rows = {len(asset_rows)}, "
            f"earliest = {asset_rows[0]['pageview_date_utc']}, "
            f"latest = {asset_rows[-1]['pageview_date_utc']}, "
            f"missing pageview values = {missing_values}"
        )
    print(f"Duplicate (crypto_asset, pageview_date_utc) keys: {duplicate_keys}")
    print(f"Saved {len(rows)} rows to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
