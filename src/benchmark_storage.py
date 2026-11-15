"""Compare development-period CSV/GZ, Parquet, and PostgreSQL query performance."""

import csv
from pathlib import Path
import time

import duckdb
import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = PROJECT_ROOT / "data" / "processed" / "text" / "sentiment-v2"
PARQUET_DIR = PROJECT_ROOT / "data" / "parquet"
RESULTS_DIR = PROJECT_ROOT / "results"
RESULTS_PATH = RESULTS_DIR / "storage_benchmark.csv"
RUNS = 3

DATASETS = (
    (
        "sentiment_items",
        SOURCE_DIR / "sentiment_items.csv.gz",
        PARQUET_DIR / "sentiment_items.parquet",
        "period = 'development'",
        "score",
    ),
    (
        "reddit",
        SOURCE_DIR / "reddit.csv.gz",
        PARQUET_DIR / "reddit.parquet",
        "CAST(published_at_utc AS TIMESTAMPTZ) >= "
        "TIMESTAMPTZ '2023-01-01 00:00:00+00' AND "
        "CAST(published_at_utc AS TIMESTAMPTZ) < "
        "TIMESTAMPTZ '2025-01-01 00:00:00+00'",
        "score",
    ),
    (
        "hourly_prices",
        SOURCE_DIR / "hourly_prices.csv.gz",
        PARQUET_DIR / "hourly_prices.parquet",
        "CAST(hour_open_utc AS TIMESTAMPTZ) >= "
        "TIMESTAMPTZ '2023-01-01 00:00:00+00' AND "
        "CAST(hour_open_utc AS TIMESTAMPTZ) < "
        "TIMESTAMPTZ '2025-01-01 00:00:00+00'",
        "close",
    ),
)


def sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def main() -> None:
    connection = duckdb.connect()
    connection.execute("SET TimeZone='UTC'")
    summaries = []

    try:
        for dataset, source_path, parquet_path, date_filter, average_column in DATASETS:
            for format_name, file_path, reader in (
                ("CSV/GZ", source_path, "read_csv_auto"),
                ("Parquet", parquet_path, "read_parquet"),
            ):
                query = (
                    f"SELECT COUNT(*), AVG({average_column}) "
                    f"FROM {reader}({sql_string(str(file_path))}) "
                    f"WHERE {date_filter}"
                )
                durations = []
                rows_processed = 0

                for _ in range(RUNS):
                    start_time = time.perf_counter()
                    result = connection.execute(query).fetchone()
                    durations.append(time.perf_counter() - start_time)
                    rows_processed = result[0]

                average_time = sum(durations) / RUNS
                size_mb = file_path.stat().st_size / (1024 * 1024)
                summaries.append(
                    (dataset, format_name, rows_processed, average_time, size_mb)
                )

            if dataset == "sentiment_items":
                query = (
                    "SELECT COUNT(*), AVG(score) FROM sentiment_items_v2 "
                    "WHERE period = 'development'"
                )
                durations = []

                with psycopg.connect("dbname=bd_project") as postgres_connection:
                    with postgres_connection.cursor() as cursor:
                        for _ in range(RUNS):
                            start_time = time.perf_counter()
                            cursor.execute(query)
                            result = cursor.fetchone()
                            durations.append(time.perf_counter() - start_time)
                            rows_processed = result[0]

                        cursor.execute(
                            "SELECT pg_total_relation_size('sentiment_items_v2');"
                        )
                        size_bytes = cursor.fetchone()[0]

                csv_rows, parquet_rows = (
                    summary[2] for summary in summaries[-2:]
                )
                if rows_processed != csv_rows or rows_processed != parquet_rows:
                    raise RuntimeError(
                        "sentiment_items development row counts do not match: "
                        f"CSV/GZ={csv_rows}, Parquet={parquet_rows}, "
                        f"PostgreSQL={rows_processed}"
                    )

                average_time = sum(durations) / RUNS
                size_mb = size_bytes / (1024 * 1024)
                summaries.append(
                    (
                        dataset,
                        "PostgreSQL",
                        rows_processed,
                        average_time,
                        size_mb,
                    )
                )
    finally:
        connection.close()

    print(
        f"{'Dataset':<20} {'Format':<10} {'Rows processed':>14} "
        f"{'Avg query (s)':>14} {'Size (MB)':>11}"
    )
    for dataset, format_name, rows, average_time, size_mb in summaries:
        print(
            f"{dataset:<20} {format_name:<10} {rows:>14} "
            f"{average_time:>14.4f} {size_mb:>11.2f}"
        )

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with RESULTS_PATH.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.writer(output_file)
        writer.writerow(
            [
                "dataset",
                "format",
                "rows_processed",
                "average_query_time_seconds",
                "file_size_mb",
            ]
        )
        writer.writerows(
            (
                dataset,
                format_name,
                rows,
                f"{average_time:.4f}",
                f"{size_mb:.2f}",
            )
            for dataset, format_name, rows, average_time, size_mb in summaries
        )


if __name__ == "__main__":
    main()
