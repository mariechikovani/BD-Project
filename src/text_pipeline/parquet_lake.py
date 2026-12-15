"""Partitioned Parquet lake of the scored texts.

    python src/run_text_pipeline.py parquet-lake

Writes every scored text (sentiment_items.csv.gz) and the hourly sentiment to
data/lake/, partitioned Hive-style by source group, year and month:

    data/lake/sentiment_items/source_group=reddit/year=2024/month=3/part-0.parquet

A query that needs one source or one month then reads only those files, and new months
are added as new partitions without rewriting the rest. DuckDB reads the lake directly:

    SELECT source_group, avg(score)
    FROM read_parquet('data/lake/sentiment_items/**/*.parquet', hive_partitioning = true)
    WHERE year = 2024 GROUP BY 1;

The lake is rebuilt from the scored files, so it is not committed (see .gitignore).
"""
import shutil

import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds

from . import config

SRC = config.ROOT / "data/processed/text/sentiment-v2"
LAKE = config.ROOT / "data/lake"


def write(df, name, time_col, partition_cols):
    df = df.copy()
    t = pd.to_datetime(df[time_col], utc=True, format="ISO8601")
    df[time_col] = t
    df["year"] = t.dt.year.astype("int16")
    df["month"] = t.dt.month.astype("int8")
    path = LAKE / name
    if path.exists():
        shutil.rmtree(path)
    ds.write_dataset(pa.Table.from_pandas(df, preserve_index=False), path, format="parquet",
                     partitioning=partition_cols, partitioning_flavor="hive",
                     existing_data_behavior="overwrite_or_ignore")
    files = list(path.rglob("*.parquet"))
    size = sum(f.stat().st_size for f in files) / 1e6
    print(f"{name}: {len(df):,} rows in {len(files)} files ({size:.1f} MB) -> {path.relative_to(config.ROOT)}")


def main(argv=None):
    items = pd.read_csv(SRC / "sentiment_items.csv.gz")
    write(items, "sentiment_items", "published_at_utc", ["source_group", "year", "month"])
    hourly = pd.read_csv(SRC / "sentiment_hourly.csv.gz")
    write(hourly, "sentiment_hourly", "hour_utc", ["year", "month"])
