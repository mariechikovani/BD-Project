import csv
from pathlib import Path

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FEAR_GREED_FILE = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "text"
    / "sentiment-v2"
    / "fear_greed_daily.csv"
)
COLUMNS = ("date_utc", "fear_greed", "fear_greed_label")

with FEAR_GREED_FILE.open("r", newline="", encoding="utf-8") as source:
    reader = csv.reader(source)
    header = next(reader, None)
    if header != list(COLUMNS):
        raise ValueError(
            f"{FEAR_GREED_FILE.name} header mismatch: "
            f"expected {list(COLUMNS)}, got {header}"
        )
    source_rows = sum(1 for _ in reader)

print("Connecting to PostgreSQL...")
with psycopg.connect("dbname=bd_project") as conn:
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS fear_greed_daily_v2 (
                date_utc DATE,
                fear_greed INTEGER,
                fear_greed_label TEXT
            );
        """)
        cur.execute("TRUNCATE TABLE fear_greed_daily_v2;")

        column_list = ", ".join(COLUMNS)
        with cur.copy(
            f"COPY fear_greed_daily_v2 ({column_list}) "
            "FROM STDIN WITH (FORMAT CSV, HEADER TRUE)"
        ) as copy:
            with FEAR_GREED_FILE.open(
                "r",
                newline="",
                encoding="utf-8",
            ) as source:
                while chunk := source.read(1024 * 1024):
                    copy.write(chunk.encode("utf-8"))

        cur.execute("SELECT COUNT(*) FROM fear_greed_daily_v2;")
        postgres_rows = cur.fetchone()[0]
        if source_rows != postgres_rows:
            raise RuntimeError(
                f"fear_greed_daily_v2 row count mismatch: "
                f"source={source_rows}, PostgreSQL={postgres_rows}"
            )

print(
    f"fear_greed_daily_v2: source rows = {source_rows}, "
    f"PostgreSQL rows = {postgres_rows}"
)
