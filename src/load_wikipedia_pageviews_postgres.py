import csv
from collections import Counter
from pathlib import Path

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PAGEVIEWS_FILE = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "wikipedia"
    / "pageviews_daily.csv"
)
COLUMNS = (
    "crypto_asset",
    "article_title",
    "pageview_date_utc",
    "page_views",
    "available_at_utc",
    "access",
    "agent",
)
EXPECTED_ROWS = 2192
EXPECTED_ASSET_ROWS = {"BTC": 1096, "ETH": 1096}

source_rows = 0
source_asset_rows = Counter()
source_keys = Counter()

with PAGEVIEWS_FILE.open("r", newline="", encoding="utf-8") as source:
    reader = csv.reader(source)
    header = next(reader, None)
    if header != list(COLUMNS):
        raise ValueError(
            f"{PAGEVIEWS_FILE.name} header mismatch: "
            f"expected {list(COLUMNS)}, got {header}"
        )
    for row_number, row in enumerate(reader, start=2):
        if len(row) != len(COLUMNS):
            raise ValueError(
                f"{PAGEVIEWS_FILE.name} row {row_number} has "
                f"{len(row)} columns; expected {len(COLUMNS)}"
            )
        source_rows += 1
        source_asset_rows[row[0]] += 1
        source_keys[(row[0], row[2])] += 1

source_duplicate_keys = sum(count > 1 for count in source_keys.values())
if source_rows != EXPECTED_ROWS:
    raise ValueError(f"Expected {EXPECTED_ROWS} source rows, got {source_rows}")
if dict(source_asset_rows) != EXPECTED_ASSET_ROWS:
    raise ValueError(
        f"Unexpected source rows per asset: {dict(source_asset_rows)}"
    )
if source_duplicate_keys != 0:
    raise ValueError(f"Source has {source_duplicate_keys} duplicate asset/date keys")

print("Connecting to PostgreSQL...")
with psycopg.connect("dbname=bd_project") as conn:
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS wikipedia_pageviews_daily_v2 (
                crypto_asset TEXT,
                article_title TEXT,
                pageview_date_utc DATE,
                page_views BIGINT,
                available_at_utc TIMESTAMPTZ,
                access TEXT,
                agent TEXT
            );
        """)
        cur.execute("TRUNCATE TABLE wikipedia_pageviews_daily_v2;")

        column_list = ", ".join(COLUMNS)
        with cur.copy(
            f"COPY wikipedia_pageviews_daily_v2 ({column_list}) "
            "FROM STDIN WITH (FORMAT CSV, HEADER TRUE)"
        ) as copy:
            with PAGEVIEWS_FILE.open(
                "r",
                newline="",
                encoding="utf-8",
            ) as source:
                while chunk := source.read(1024 * 1024):
                    copy.write(chunk.encode("utf-8"))

        cur.execute("SELECT COUNT(*) FROM wikipedia_pageviews_daily_v2;")
        postgres_rows = cur.fetchone()[0]
        cur.execute("""
            SELECT crypto_asset, COUNT(*)
            FROM wikipedia_pageviews_daily_v2
            GROUP BY crypto_asset;
        """)
        postgres_asset_rows = dict(cur.fetchall())
        cur.execute("""
            SELECT COUNT(*)
            FROM (
                SELECT crypto_asset, pageview_date_utc
                FROM wikipedia_pageviews_daily_v2
                GROUP BY crypto_asset, pageview_date_utc
                HAVING COUNT(*) > 1
            ) duplicate_keys;
        """)
        postgres_duplicate_keys = cur.fetchone()[0]

        if postgres_rows != source_rows or postgres_rows != EXPECTED_ROWS:
            raise RuntimeError(
                f"wikipedia_pageviews_daily_v2 row count mismatch: "
                f"source={source_rows}, PostgreSQL={postgres_rows}, "
                f"expected={EXPECTED_ROWS}"
            )
        if postgres_asset_rows != EXPECTED_ASSET_ROWS:
            raise RuntimeError(
                f"Unexpected PostgreSQL rows per asset: {postgres_asset_rows}"
            )
        if postgres_duplicate_keys != 0:
            raise RuntimeError(
                f"wikipedia_pageviews_daily_v2 has "
                f"{postgres_duplicate_keys} duplicate asset/date keys"
            )

print(
    f"wikipedia_pageviews_daily_v2: source rows = {source_rows}, "
    f"PostgreSQL rows = {postgres_rows}"
)
print(
    "Rows per asset: "
    + ", ".join(
        f"{asset} = {postgres_asset_rows[asset]}"
        for asset in ("BTC", "ETH")
    )
)
print(
    "Duplicate (crypto_asset, pageview_date_utc) keys = "
    f"{postgres_duplicate_keys}"
)
