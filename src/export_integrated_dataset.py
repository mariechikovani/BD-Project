from pathlib import Path

import pandas as pd
import psycopg


# ============================================================
# PROJECT PATHS
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

OUTPUT_DIR = PROJECT_ROOT / "data" / "integrated"

OUTPUT_FILE = OUTPUT_DIR / "integrated_daily_dataset.csv"


# ============================================================
# EXPORT INTEGRATED DAILY DATASET
# ============================================================

print("Connecting to PostgreSQL...")

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

with psycopg.connect("dbname=bd_project") as conn:

    query = """
        SELECT *
        FROM integrated_daily_dataset
        ORDER BY
            crypto_asset,
            prediction_time_utc;
    """

    df = pd.read_sql_query(query, conn)


# ============================================================
# VALIDATE EXPORT
# ============================================================

print("\n--------------------------------")
print("EXPORT CHECK")
print("--------------------------------")

print("Rows:", len(df))
print("Columns:", len(df.columns))

print("\nRows per crypto asset:")
print(df["crypto_asset"].value_counts().sort_index())


# ============================================================
# SAVE CSV
# ============================================================

df.to_csv(
    OUTPUT_FILE,
    index=False
)

print("\nIntegrated dataset exported to:")
print(OUTPUT_FILE)