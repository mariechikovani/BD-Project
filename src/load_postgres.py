from pathlib import Path

import pandas as pd
import psycopg


# ============================================================
# PROJECT PATHS
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

EQUITY_DAILY_FILE = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "financial"
    / "equity_daily_clean.csv"
)

EQUITY_FEATURES_FILE = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "financial"
    / "equity_features.csv"
)

CRYPTO_DAILY_FILE = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "crypto"
    / "crypto_daily_clean.csv"
)

CRYPTO_TARGETS_FILE = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "crypto"
    / "crypto_targets.csv"
)

# ============================================================
# HELPER
# Convert pandas missing values (NaN) into SQL NULL
# ============================================================

def sql_value(value):
    if pd.isna(value):
        return None
    return value


# ============================================================
# CONNECT TO POSTGRESQL
# ============================================================

print("Connecting to PostgreSQL...")

with psycopg.connect("dbname=bd_project") as conn:
    with conn.cursor() as cur:

        # ----------------------------------------------------
        # Get asset IDs from the assets table
        # ----------------------------------------------------

        cur.execute("""
            SELECT symbol, asset_id
            FROM assets;
        """)

        asset_map = {
            symbol: asset_id
            for symbol, asset_id in cur.fetchall()
        }

        print("Asset mapping:", asset_map)


        # ====================================================
        # 1. LOAD EQUITY OBSERVATIONS
        # ====================================================

        print("\nLoading equity observations...")

        equity = pd.read_csv(EQUITY_DAILY_FILE)

        equity["session_date"] = pd.to_datetime(
            equity["session_date"]
        ).dt.date

        observation_rows = []

        for _, row in equity.iterrows():

            asset_id = asset_map[row["ticker"]]

            observation_rows.append(
                (
                    asset_id,
                    row["session_date"],
                    row["open"],
                    row["high"],
                    row["low"],
                    row["close"],
                    row["adj_close"],
                    int(row["volume"]),
                    row["dividends"],
                    row["stock_splits"],
                )
            )

        cur.executemany("""
            INSERT INTO equity_observations (
                asset_id,
                session_date,
                open_price,
                high_price,
                low_price,
                close_price,
                adjusted_close,
                volume,
                dividends,
                stock_splits
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            )

            ON CONFLICT (asset_id, session_date)
            DO UPDATE SET
                open_price = EXCLUDED.open_price,
                high_price = EXCLUDED.high_price,
                low_price = EXCLUDED.low_price,
                close_price = EXCLUDED.close_price,
                adjusted_close = EXCLUDED.adjusted_close,
                volume = EXCLUDED.volume,
                dividends = EXCLUDED.dividends,
                stock_splits = EXCLUDED.stock_splits;
        """, observation_rows)

        print(f"Processed {len(observation_rows)} equity observations.")


        # ====================================================
        # 2. LOAD EQUITY FEATURES
        # ====================================================

        print("\nLoading equity features...")

        features = pd.read_csv(EQUITY_FEATURES_FILE)

        features["session_date"] = pd.to_datetime(
            features["session_date"]
        ).dt.date

        features["available_at_utc"] = pd.to_datetime(
            features["available_at_utc"],
            utc=True
        )

        feature_rows = []

        for _, row in features.iterrows():

            asset_id = asset_map[row["ticker"]]

            feature_rows.append(
                (
                    asset_id,
                    row["session_date"],
                    sql_value(row["daily_return"]),
                    sql_value(row["volatility_20d"]),
                    row["available_at_utc"].to_pydatetime(),
                )
            )

        cur.executemany("""
            INSERT INTO equity_features (
                asset_id,
                session_date,
                daily_return,
                volatility_20d,
                available_at_utc
            )
            VALUES (%s, %s, %s, %s, %s)

            ON CONFLICT (asset_id, session_date)
            DO UPDATE SET
                daily_return = EXCLUDED.daily_return,
                volatility_20d = EXCLUDED.volatility_20d,
                available_at_utc = EXCLUDED.available_at_utc;
        """, feature_rows)

        print(f"Processed {len(feature_rows)} equity feature rows.")

        # ====================================================
        # 3. LOAD CRYPTO OBSERVATIONS
        # ====================================================

        print("\nLoading crypto observations...")

        crypto = pd.read_csv(CRYPTO_DAILY_FILE)

        crypto["candle_open_utc"] = pd.to_datetime(
            crypto["candle_open_utc"],
            utc=True
        )

        crypto["period_end_utc"] = pd.to_datetime(
            crypto["period_end_utc"],
            utc=True
        )

        crypto["source_close_time_utc"] = pd.to_datetime(
            crypto["source_close_time_utc"],
            utc=True
        )

        crypto_rows = []

        for _, row in crypto.iterrows():

            asset_id = asset_map[row["asset"]]

            crypto_rows.append(
                (
                    asset_id,
                    row["symbol"],
                    row["quote_currency"],
                    row["candle_open_utc"].to_pydatetime(),
                    row["period_end_utc"].to_pydatetime(),
                    row["source_close_time_utc"].to_pydatetime(),
                    row["open"],
                    row["high"],
                    row["low"],
                    row["close"],
                    row["volume_base"],
                    row["volume_quote"],
                    int(row["trade_count"]),
                    row["source_file"],
                )
            )

        cur.executemany("""
            INSERT INTO crypto_observations (
                asset_id,
                source_symbol,
                quote_currency,
                candle_open_utc,
                period_end_utc,
                source_close_time_utc,
                open_price,
                high_price,
                low_price,
                close_price,
                volume_base,
                volume_quote,
                trade_count,
                source_file
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s
            )

            ON CONFLICT (asset_id, candle_open_utc)
            DO UPDATE SET
                source_symbol = EXCLUDED.source_symbol,
                quote_currency = EXCLUDED.quote_currency,
                period_end_utc = EXCLUDED.period_end_utc,
                source_close_time_utc = EXCLUDED.source_close_time_utc,
                open_price = EXCLUDED.open_price,
                high_price = EXCLUDED.high_price,
                low_price = EXCLUDED.low_price,
                close_price = EXCLUDED.close_price,
                volume_base = EXCLUDED.volume_base,
                volume_quote = EXCLUDED.volume_quote,
                trade_count = EXCLUDED.trade_count,
                source_file = EXCLUDED.source_file;
        """, crypto_rows)

        print(f"Processed {len(crypto_rows)} crypto observations.")

        # ====================================================
        # 4. LOAD CRYPTO TARGETS
        # ====================================================

        print("\nLoading crypto targets...")

        targets = pd.read_csv(CRYPTO_TARGETS_FILE)

        timestamp_columns = [
            "prediction_time_utc",
            "target_end_1d_utc",
            "target_end_7d_utc",
            "target_end_30d_utc",
        ]

        for column in timestamp_columns:
            targets[column] = pd.to_datetime(
                targets[column],
                utc=True
            )

        target_rows = []

        for _, row in targets.iterrows():

            asset_id = asset_map[row["asset"]]

            target_rows.append(
                (
                    asset_id,
                    row["symbol"],
                    row["prediction_time_utc"].to_pydatetime(),
                    row["reference_price"],
                    row["target_end_1d_utc"].to_pydatetime(),
                    row["target_end_7d_utc"].to_pydatetime(),
                    row["target_end_30d_utc"].to_pydatetime(),
                    sql_value(row["future_price_1d"]),
                    sql_value(row["future_price_7d"]),
                    sql_value(row["future_price_30d"]),
                    sql_value(row["target_1d"]),
                    sql_value(row["target_7d"]),
                    sql_value(row["target_30d"]),
                )
            )

        cur.executemany("""
            INSERT INTO crypto_targets (
                asset_id,
                source_symbol,
                prediction_time_utc,
                reference_price,
                target_end_1d_utc,
                target_end_7d_utc,
                target_end_30d_utc,
                future_price_1d,
                future_price_7d,
                future_price_30d,
                target_1d,
                target_7d,
                target_30d
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s
            )

            ON CONFLICT (asset_id, prediction_time_utc)
            DO UPDATE SET
                source_symbol = EXCLUDED.source_symbol,
                reference_price = EXCLUDED.reference_price,
                target_end_1d_utc = EXCLUDED.target_end_1d_utc,
                target_end_7d_utc = EXCLUDED.target_end_7d_utc,
                target_end_30d_utc = EXCLUDED.target_end_30d_utc,
                future_price_1d = EXCLUDED.future_price_1d,
                future_price_7d = EXCLUDED.future_price_7d,
                future_price_30d = EXCLUDED.future_price_30d,
                target_1d = EXCLUDED.target_1d,
                target_7d = EXCLUDED.target_7d,
                target_30d = EXCLUDED.target_30d;
        """, target_rows)

        print(f"Processed {len(target_rows)} crypto target rows.")

        # ====================================================
        # . VERIFY DATABASE COUNTS
        # ====================================================

        cur.execute("""
            SELECT COUNT(*)
            FROM equity_observations;
        """)

        observation_count = cur.fetchone()[0]

        cur.execute("""
            SELECT COUNT(*)
            FROM equity_features;
        """)

        feature_count = cur.fetchone()[0]

        cur.execute("""
            SELECT COUNT(*)
            FROM crypto_observations;
        """)

        crypto_count = cur.fetchone()[0]

        cur.execute("""
            SELECT COUNT(*)
            FROM crypto_targets;
        """)

        target_count = cur.fetchone()[0]

        print("\n--------------------------------")
        print("DATABASE CHECK")
        print("--------------------------------")
        print("equity_observations:", observation_count)
        print("equity_features:", feature_count)
        print("crypto_observations:", crypto_count)
        print("crypto_targets:", target_count)


print("\nPostgreSQL data load complete.")