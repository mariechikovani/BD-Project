"""Compare read-only PostgreSQL queries with DuckDB over monthly Parquet."""

import csv
import math
import statistics
import tempfile
import time
from pathlib import Path

import duckdb
import matplotlib
import psycopg

matplotlib.use("Agg")
import matplotlib.pyplot as plt

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PARQUET_DIR = (
    PROJECT_ROOT
    / "data"
    / "benchmark"
    / "sentiment_items_v2_full"
)
RESULTS_DIR = PROJECT_ROOT / "results" / "sentiment_items_v2_full"
RESULTS_CSV = RESULTS_DIR / "benchmark_results.csv"
TIMINGS_CHART = RESULTS_DIR / "query_timings.png"
PARQUET_GLOB = PARQUET_DIR / "**" / "*.parquet"

EXPECTED_ROWS = 459_884
RUNS = 5
WARMUP_RUNS = 1
POSTGRES_OPTIONS = "-c default_transaction_read_only=on -c timezone=UTC"

QUERIES = (
    {
        "name": "count_by_asset_source",
        "count_column": 2,
        "postgres": """
            SELECT asset, source_group, COUNT(*) AS item_count
            FROM sentiment_items_v2
            GROUP BY asset, source_group
            ORDER BY asset, source_group NULLS FIRST
        """,
        "duckdb": """
            SELECT asset, source_group, COUNT(*) AS item_count
            FROM read_parquet({parquet_glob}, hive_partitioning = true)
            GROUP BY asset, source_group
            ORDER BY asset, source_group NULLS FIRST
        """,
    },
    {
        "name": "sentiment_by_asset_source_period",
        "count_column": 3,
        "postgres": """
            SELECT
                asset,
                source_group,
                period,
                COUNT(*) AS item_count,
                AVG(score) AS mean_score,
                COUNT(*) FILTER (WHERE label = 'positive') AS positive_items,
                COUNT(*) FILTER (WHERE label = 'negative') AS negative_items
            FROM sentiment_items_v2
            GROUP BY asset, source_group, period
            ORDER BY asset, source_group NULLS FIRST, period
        """,
        "duckdb": """
            SELECT
                asset,
                source_group,
                period,
                COUNT(*) AS item_count,
                AVG(score) AS mean_score,
                COUNT(*) FILTER (WHERE label = 'positive') AS positive_items,
                COUNT(*) FILTER (WHERE label = 'negative') AS negative_items
            FROM read_parquet({parquet_glob}, hive_partitioning = true)
            GROUP BY asset, source_group, period
            ORDER BY asset, source_group NULLS FIRST, period
        """,
    },
    {
        "name": "monthly_2024_sentiment_by_asset",
        "count_column": 2,
        "postgres": """
            WITH monthly_items AS (
                SELECT
                    date_trunc(
                        'month',
                        published_at_utc AT TIME ZONE 'UTC'
                    )::date AS publication_month,
                    asset,
                    score
                FROM sentiment_items_v2
            )
            SELECT
                publication_month,
                asset,
                COUNT(*) AS item_count,
                AVG(score) AS mean_score
            FROM monthly_items
            WHERE publication_month >= DATE '2024-01-01'
              AND publication_month < DATE '2025-01-01'
            GROUP BY publication_month, asset
            ORDER BY publication_month, asset
        """,
        "duckdb": """
            SELECT
                CAST(publication_month AS DATE) AS publication_month,
                asset,
                COUNT(*) AS item_count,
                AVG(score) AS mean_score
            FROM read_parquet({parquet_glob}, hive_partitioning = true)
            WHERE CAST(publication_month AS DATE) >= DATE '2024-01-01'
              AND CAST(publication_month AS DATE) < DATE '2025-01-01'
            GROUP BY publication_month, asset
            ORDER BY publication_month, asset
        """,
    },
)


def sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def export_parquet(connection: psycopg.Connection) -> tuple[int, list[str]]:
    PARQUET_DIR.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="sentiment_items_v2_export_",
        dir=PARQUET_DIR.parent,
    ) as temporary_dir:
        csv_path = Path(temporary_dir) / "sentiment_items_v2.csv"
        with connection.cursor() as cursor:
            with cursor.copy(
                "COPY (SELECT * FROM sentiment_items_v2) "
                "TO STDOUT WITH (FORMAT CSV, HEADER TRUE)"
            ) as copy:
                with csv_path.open("wb") as output:
                    while chunk := copy.read():
                        output.write(chunk)

        parquet_path = sql_string(str(PARQUET_DIR))
        csv_source = sql_string(str(csv_path))
        with duckdb.connect() as database:
            database.execute("SET TimeZone='UTC'")
            database.execute(f"""
                COPY (
                    SELECT
                        *,
                        CAST(date_trunc('month', published_at_utc) AS DATE)
                            AS publication_month
                    FROM read_csv_auto({csv_source}, header = true)
                )
                TO {parquet_path}
                (FORMAT PARQUET, PARTITION_BY (publication_month),
                 COMPRESSION ZSTD)
            """)

    parquet_source = (
        f"read_parquet({sql_string(str(PARQUET_GLOB))}, "
        "hive_partitioning = true)"
    )
    with duckdb.connect() as database:
        database.execute("SET TimeZone='UTC'")
        database.execute(f"SELECT * FROM {parquet_source} LIMIT 0")
        parquet_columns = [column[0] for column in database.description]
        database.execute(f"SELECT COUNT(*) FROM {parquet_source}")
        parquet_rows = database.fetchone()[0]

    return parquet_rows, parquet_columns


def clear_parquet_output() -> None:
    if not PARQUET_DIR.exists():
        return

    paths = list(PARQUET_DIR.rglob("*"))
    unexpected_files = [
        path for path in paths if path.is_file() and path.suffix != ".parquet"
    ]
    unexpected_directories = [
        path
        for path in paths
        if path.is_dir() and not path.name.startswith("publication_month=")
    ]
    if unexpected_files or unexpected_directories:
        raise RuntimeError(
            f"Unexpected files in benchmark Parquet directory {PARQUET_DIR}"
        )

    for path in sorted(paths, key=lambda item: len(item.parts), reverse=True):
        if path.is_file():
            path.unlink()
        elif path.is_dir():
            path.rmdir()
    PARQUET_DIR.rmdir()


def results_match(left: list[tuple], right: list[tuple]) -> bool:
    if len(left) != len(right):
        return False
    for left_row, right_row in zip(left, right):
        if len(left_row) != len(right_row):
            return False
        for left_value, right_value in zip(left_row, right_row):
            if isinstance(left_value, float) or isinstance(right_value, float):
                if not math.isclose(
                    float(left_value),
                    float(right_value),
                    rel_tol=1e-9,
                    abs_tol=1e-12,
                ):
                    return False
            elif left_value != right_value:
                return False
    return True


def input_rows(result: list[tuple], count_column: int) -> int:
    return sum(int(row[count_column]) for row in result)


def run_benchmarks() -> list[dict]:
    parquet_source = (
        f"read_parquet({sql_string(str(PARQUET_GLOB))}, "
        "hive_partitioning = true)"
    )
    records = []
    with psycopg.connect(
        "dbname=bd_project",
        options=POSTGRES_OPTIONS,
    ) as postgres:
        with postgres.cursor() as cursor, duckdb.connect() as duckdb_connection:
            duckdb_connection.execute("SET TimeZone='UTC'")

            for query in QUERIES:
                postgres_sql = query["postgres"]
                duckdb_sql = query["duckdb"].format(
                    parquet_glob=sql_string(str(PARQUET_GLOB))
                )

                cursor.execute(postgres_sql)
                postgres_reference = cursor.fetchall()
                duckdb_reference = duckdb_connection.execute(duckdb_sql).fetchall()
                if not results_match(postgres_reference, duckdb_reference):
                    raise RuntimeError(
                        f"{query['name']}: PostgreSQL and DuckDB results differ"
                    )

                scope_rows = input_rows(
                    postgres_reference,
                    query["count_column"],
                )
                if scope_rows != input_rows(
                    duckdb_reference,
                    query["count_column"],
                ):
                    raise RuntimeError(
                        f"{query['name']}: input row scopes differ"
                    )

                durations = {
                    "PostgreSQL": [],
                    "DuckDB/Parquet": [],
                }
                for _ in range(WARMUP_RUNS):
                    cursor.execute(postgres_sql)
                    cursor.fetchall()
                    duckdb_connection.execute(duckdb_sql).fetchall()

                for run_number in range(RUNS):
                    systems = (
                        ("PostgreSQL", "DuckDB/Parquet")
                        if run_number % 2 == 0
                        else ("DuckDB/Parquet", "PostgreSQL")
                    )
                    for system in systems:
                        started = time.perf_counter()
                        if system == "PostgreSQL":
                            cursor.execute(postgres_sql)
                            result = cursor.fetchall()
                        else:
                            result = duckdb_connection.execute(
                                duckdb_sql
                            ).fetchall()
                        elapsed = time.perf_counter() - started

                        reference = (
                            postgres_reference
                            if system == "PostgreSQL"
                            else duckdb_reference
                        )
                        if not results_match(reference, result):
                            raise RuntimeError(
                                f"{query['name']}: {system} result changed "
                                f"during timed runs"
                            )
                        durations[system].append(elapsed)

                for system, system_durations in durations.items():
                    mean_elapsed = statistics.mean(system_durations)
                    for run_number, elapsed in enumerate(
                        system_durations,
                        start=1,
                    ):
                        records.append(
                            {
                                "query_name": query["name"],
                                "system": system,
                                "input_rows": scope_rows,
                                "run": run_number,
                                "elapsed_seconds": elapsed,
                                "mean_elapsed_seconds": mean_elapsed,
                            }
                        )

    return records


def write_results(records: list[dict]) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    columns = (
        "query_name",
        "system",
        "input_rows",
        "run",
        "elapsed_seconds",
        "mean_elapsed_seconds",
    )
    with RESULTS_CSV.open(
        "w",
        newline="",
        encoding="utf-8",
    ) as output:
        writer = csv.DictWriter(output, fieldnames=columns)
        writer.writeheader()
        writer.writerows(records)


def write_chart(records: list[dict]) -> None:
    query_names = [query["name"] for query in QUERIES]
    systems = ("PostgreSQL", "DuckDB/Parquet")
    means = {
        (record["query_name"], record["system"]):
            record["mean_elapsed_seconds"]
        for record in records
        if record["run"] == 1
    }

    positions = list(range(len(query_names)))
    width = 0.36
    figure, axis = plt.subplots(figsize=(10, 5.5))
    for offset, system in enumerate(systems):
        axis.bar(
            [position + (offset - 0.5) * width for position in positions],
            [means[(query_name, system)] for query_name in query_names],
            width,
            label=system,
        )
    axis.set_xticks(positions, query_names, rotation=12, ha="right")
    axis.set_ylabel("Mean elapsed time (seconds)")
    axis.set_title(f"Sentiment items query benchmark ({RUNS} timed runs)")
    axis.legend()
    axis.grid(axis="y", alpha=0.25)
    figure.tight_layout()
    figure.savefig(TIMINGS_CHART, dpi=160)
    plt.close(figure)


def main() -> None:
    print("Connecting to PostgreSQL in read-only mode...")
    with psycopg.connect(
        "dbname=bd_project",
        options=POSTGRES_OPTIONS,
    ) as postgres:
        with postgres.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM sentiment_items_v2")
            source_rows = cursor.fetchone()[0]
            cursor.execute("""
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'sentiment_items_v2'
                ORDER BY ordinal_position
            """)
            source_columns = [row[0] for row in cursor.fetchall()]
            if source_rows != EXPECTED_ROWS:
                raise RuntimeError(
                    f"Expected {EXPECTED_ROWS} PostgreSQL rows, got {source_rows}"
                )
            if "published_at_utc" not in source_columns:
                raise RuntimeError(
                    "sentiment_items_v2 has no published_at_utc column"
                )
            cursor.execute("""
                SELECT COUNT(*)
                FROM sentiment_items_v2
                WHERE published_at_utc IS NULL
            """)
            if cursor.fetchone()[0] != 0:
                raise RuntimeError(
                    "Cannot partition rows with NULL published_at_utc"
                )

        clear_parquet_output()
        parquet_rows, parquet_columns = export_parquet(postgres)

    if parquet_rows != source_rows:
        raise RuntimeError(
            f"Parquet has {parquet_rows} rows; PostgreSQL has {source_rows}"
        )
    if set(parquet_columns) != set(source_columns) | {"publication_month"}:
        raise RuntimeError(
            "Parquet schema does not match the PostgreSQL source columns "
            "plus its month partition key"
        )

    records = run_benchmarks()
    write_results(records)
    write_chart(records)

    print(f"PostgreSQL source rows: {source_rows}")
    print(f"Parquet rows: {parquet_rows}")
    print(f"Month partitions: {len(list(PARQUET_DIR.glob('publication_month=*')))}")
    for query in QUERIES:
        for system in ("PostgreSQL", "DuckDB/Parquet"):
            mean_elapsed = next(
                record["mean_elapsed_seconds"]
                for record in records
                if record["query_name"] == query["name"]
                and record["system"] == system
            )
            print(
                f"{query['name']} | {system}: "
                f"{mean_elapsed:.6f} seconds mean"
            )
    print(f"Results CSV: {RESULTS_CSV}")
    print(f"Timings chart: {TIMINGS_CHART}")


if __name__ == "__main__":
    main()
