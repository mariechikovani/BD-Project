import csv
import gzip
from pathlib import Path

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SENTIMENT_V2_DIR = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "text"
    / "sentiment-v2"
)
SENTIMENT_DAILY_FILE = SENTIMENT_V2_DIR / "sentiment_daily.csv"
SENTIMENT_ITEMS_FILE = SENTIMENT_V2_DIR / "sentiment_items.csv.gz"

DAILY_COLUMNS = (
    "crypto_asset",
    "prediction_time_utc",
    "period",
    "all_n",
    "all_mean_score",
    "all_share_positive",
    "all_share_negative",
    "news_n",
    "news_mean_score",
    "news_share_positive",
    "news_share_negative",
    "telegram_n",
    "telegram_mean_score",
    "telegram_share_positive",
    "telegram_share_negative",
    "reddit_n",
    "reddit_mean_score",
    "reddit_share_positive",
    "reddit_share_negative",
    "general_n",
    "general_mean_score",
    "general_share_positive",
    "general_share_negative",
)

ITEMS_COLUMNS = (
    "doc_id",
    "asset",
    "n_assets",
    "source_group",
    "sub_source",
    "actor_type",
    "content_type",
    "price_commentary",
    "published_at_utc",
    "hour_utc",
    "period",
    "finbert_score",
    "twitter_score",
    "score",
    "label",
    "influence",
)

with SENTIMENT_DAILY_FILE.open("r", newline="", encoding="utf-8") as source:
    reader = csv.reader(source)
    daily_header = next(reader, None)
    if daily_header != list(DAILY_COLUMNS):
        raise ValueError(
            f"{SENTIMENT_DAILY_FILE.name} header mismatch: "
            f"expected {list(DAILY_COLUMNS)}, got {daily_header}"
        )
    daily_source_rows = sum(1 for _ in reader)

with gzip.open(SENTIMENT_ITEMS_FILE, "rt", newline="", encoding="utf-8") as source:
    reader = csv.reader(source)
    items_header = next(reader, None)
    if items_header != list(ITEMS_COLUMNS):
        raise ValueError(
            f"{SENTIMENT_ITEMS_FILE.name} header mismatch: "
            f"expected {list(ITEMS_COLUMNS)}, got {items_header}"
        )
    items_source_rows = sum(1 for _ in reader)

print("Connecting to PostgreSQL...")
with psycopg.connect("dbname=bd_project") as conn:
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS sentiment_daily_v2;")
        cur.execute("DROP TABLE IF EXISTS sentiment_items_v2;")

        cur.execute("""
            CREATE TABLE sentiment_daily_v2 (
                crypto_asset TEXT,
                prediction_time_utc TIMESTAMPTZ,
                period TEXT,
                all_n INTEGER,
                all_mean_score DOUBLE PRECISION,
                all_share_positive DOUBLE PRECISION,
                all_share_negative DOUBLE PRECISION,
                news_n INTEGER,
                news_mean_score DOUBLE PRECISION,
                news_share_positive DOUBLE PRECISION,
                news_share_negative DOUBLE PRECISION,
                telegram_n INTEGER,
                telegram_mean_score DOUBLE PRECISION,
                telegram_share_positive DOUBLE PRECISION,
                telegram_share_negative DOUBLE PRECISION,
                reddit_n INTEGER,
                reddit_mean_score DOUBLE PRECISION,
                reddit_share_positive DOUBLE PRECISION,
                reddit_share_negative DOUBLE PRECISION,
                general_n INTEGER,
                general_mean_score DOUBLE PRECISION,
                general_share_positive DOUBLE PRECISION,
                general_share_negative DOUBLE PRECISION
            );
        """)
        cur.execute("""
            CREATE TABLE sentiment_items_v2 (
                doc_id TEXT,
                asset TEXT,
                n_assets INTEGER,
                source_group TEXT,
                sub_source TEXT,
                actor_type TEXT,
                content_type TEXT,
                price_commentary BOOLEAN,
                published_at_utc TIMESTAMPTZ,
                hour_utc TIMESTAMPTZ,
                period TEXT,
                finbert_score DOUBLE PRECISION,
                twitter_score DOUBLE PRECISION,
                score DOUBLE PRECISION,
                label TEXT,
                influence DOUBLE PRECISION
            );
        """)

        daily_column_list = ", ".join(DAILY_COLUMNS)
        with cur.copy(
            f"COPY sentiment_daily_v2 ({daily_column_list}) "
            "FROM STDIN WITH (FORMAT CSV, HEADER TRUE)"
        ) as copy:
            with SENTIMENT_DAILY_FILE.open(
                "r",
                newline="",
                encoding="utf-8",
            ) as source:
                while chunk := source.read(1024 * 1024):
                    copy.write(chunk.encode("utf-8"))

        items_column_list = ", ".join(ITEMS_COLUMNS)
        with cur.copy(
            f"COPY sentiment_items_v2 ({items_column_list}) "
            "FROM STDIN WITH (FORMAT CSV, HEADER TRUE)"
        ) as copy:
            with gzip.open(
                SENTIMENT_ITEMS_FILE,
                "rt",
                newline="",
                encoding="utf-8",
            ) as source:
                while chunk := source.read(1024 * 1024):
                    copy.write(chunk.encode("utf-8"))

        cur.execute("SELECT COUNT(*) FROM sentiment_daily_v2;")
        daily_postgres_rows = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM sentiment_items_v2;")
        items_postgres_rows = cur.fetchone()[0]

print(
    f"sentiment_daily_v2: source rows = {daily_source_rows}, "
    f"PostgreSQL rows = {daily_postgres_rows}"
)
print(
    f"sentiment_items_v2: source rows = {items_source_rows}, "
    f"PostgreSQL rows = {items_postgres_rows}"
)
