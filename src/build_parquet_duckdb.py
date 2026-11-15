"""Build Parquet files and DuckDB views for the project datasets.

Requires the ``duckdb`` Python package. Run from any directory with:
    python src/build_parquet_duckdb.py
"""

from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = PROJECT_ROOT / "data" / "processed" / "text" / "sentiment-v2"
PARQUET_DIR = PROJECT_ROOT / "data" / "parquet"
PAT_CANDLE_DIR = PROJECT_ROOT / "pat_for_github" / "data" / "processed" / "candles"
DATABASE_PATH = PROJECT_ROOT / "database" / "platform.duckdb"
PAT_CANDLES = (
    ("btc_1h", PAT_CANDLE_DIR / "BTC_1h.parquet"),
    ("eth_1h", PAT_CANDLE_DIR / "ETH_1h.parquet"),
)

DATASETS = (
    ("sentiment_items", SOURCE_DIR / "sentiment_items.csv.gz"),
    ("hourly_prices", SOURCE_DIR / "hourly_prices.csv.gz"),
    ("reddit", SOURCE_DIR / "reddit.csv.gz"),
    ("fear_greed_daily", SOURCE_DIR / "fear_greed_daily.csv"),
    (
        "equity_features",
        PROJECT_ROOT / "data" / "processed" / "financial" / "equity_features.csv",
    ),
)


def sql_string(value: str) -> str:
    """Return a safely quoted SQL string literal."""
    return "'" + value.replace("'", "''") + "'"


def main() -> None:
    PARQUET_DIR.mkdir(parents=True, exist_ok=True)
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    connection = duckdb.connect(str(DATABASE_PATH))
    connection.execute("SET TimeZone='UTC'")
    summaries = []
    try:
        for dataset, source_path in DATASETS:
            parquet_path = PARQUET_DIR / f"{dataset}.parquet"

            source_sql = sql_string(str(source_path))
            parquet_sql = sql_string(str(parquet_path))
            source_rows = connection.execute(
                f"SELECT COUNT(*) FROM read_csv_auto({source_sql})"
            ).fetchone()[0]

            if parquet_path.exists():
                parquet_path.unlink()

            connection.execute(
                f"COPY (SELECT * FROM read_csv_auto({source_sql})) "
                f"TO {parquet_sql} "
                "(FORMAT PARQUET, COMPRESSION ZSTD)"
            )
            parquet_rows = connection.execute(
                f"SELECT COUNT(*) FROM read_parquet({parquet_sql})"
            ).fetchone()[0]

            if source_rows != parquet_rows:
                raise RuntimeError(
                    f"{dataset}: source has {source_rows} rows but Parquet has "
                    f"{parquet_rows} rows"
                )

            size_mb = parquet_path.stat().st_size / (1024 * 1024)
            summaries.append((dataset, source_rows, parquet_rows, size_mb))

            connection.execute(
                f"CREATE OR REPLACE VIEW {dataset} AS "
                f"SELECT * FROM read_parquet({parquet_sql})"
            )

        connection.execute(
            "CREATE OR REPLACE VIEW sentiment_items_development AS "
            "SELECT * FROM sentiment_items WHERE period = 'development'"
        )

        connection.execute(
            "CREATE OR REPLACE VIEW hourly_prices_development AS "
            "SELECT * FROM hourly_prices "
            "WHERE CAST(hour_open_utc AS TIMESTAMPTZ) >= "
            "TIMESTAMPTZ '2023-01-01 00:00:00+00' "
            "AND CAST(hour_open_utc AS TIMESTAMPTZ) < "
            "TIMESTAMPTZ '2025-01-01 00:00:00+00'"
        )

        connection.execute(
            "CREATE OR REPLACE VIEW equity_features_development AS "
            "SELECT * FROM equity_features "
            "WHERE available_at_utc >= TIMESTAMPTZ '2023-01-01 00:00:00+00' "
            "AND available_at_utc < TIMESTAMPTZ '2025-01-01 00:00:00+00'"
        )

        connection.execute(
            "CREATE OR REPLACE VIEW fear_greed_daily_development AS "
            "SELECT * FROM fear_greed_daily "
            "WHERE date_utc >= DATE '2023-01-01' "
            "AND date_utc < DATE '2025-01-01'"
        )

        candle_summaries = []
        for view_name, candle_path in PAT_CANDLES:
            candle_sql = sql_string(str(candle_path))
            candle_rows = connection.execute(
                f"SELECT COUNT(*) FROM read_parquet({candle_sql})"
            ).fetchone()[0]
            if candle_rows == 0:
                raise RuntimeError(
                    f"{candle_path.name}: no rows found"
                )

            connection.execute(
                f"CREATE OR REPLACE VIEW {view_name} AS "
                f"SELECT * FROM read_parquet({candle_sql})"
            )
            connection.execute(
                f"CREATE OR REPLACE VIEW {view_name}_development AS "
                f"SELECT * FROM {view_name} "
                "WHERE CAST(timestamp AS TIMESTAMPTZ) >= "
                "TIMESTAMPTZ '2023-01-01 00:00:00+00' "
                "AND CAST(timestamp AS TIMESTAMPTZ) < "
                "TIMESTAMPTZ '2025-01-01 00:00:00+00'"
            )
            candle_summaries.append((candle_path.name, candle_rows))
    finally:
        connection.close()

    print(f"{'Dataset':<20} {'Source rows':>12} {'Parquet rows':>13} {'Size (MB)':>11}")
    for dataset, source_rows, parquet_rows, size_mb in summaries:
        print(f"{dataset:<20} {source_rows:>12} {parquet_rows:>13} {size_mb:>11.2f}")
    for candle_file, candle_rows in candle_summaries:
        print(f"{candle_file}: {candle_rows} rows")


if __name__ == "__main__":
    main()
