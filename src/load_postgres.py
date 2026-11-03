from pathlib import Path
from zipfile import ZipFile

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

SENTIMENT_HANDOVER_ZIP = (
    PROJECT_ROOT
    / "data"
    / "output"
    / "handover"
    / "sentiment_handover.zip"
)

# ============================================================
# HELPER
# Convert pandas missing values (NaN) into SQL NULL
# ============================================================

def sql_value(value):
    if pd.isna(value):
        return None
    return value

def read_sentiment_handover(filename):
    with ZipFile(SENTIMENT_HANDOVER_ZIP) as archive:
        with archive.open(filename) as file:
            return pd.read_csv(file, low_memory=False)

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
        # 5. LOAD TEXT / EVENT REFERENCES
        # ====================================================

        print("\nLoading text/event references...")

        text_documents = read_sentiment_handover(
            "text_documents.csv"
        )

        text_documents["published_at_utc"] = pd.to_datetime(
            text_documents["published_at_utc"],
            utc=True,
            errors="coerce"
        )

        text_documents["published_date"] = pd.to_datetime(
            text_documents["published_date"],
            errors="coerce"
        ).dt.date

        text_documents["daily_boundary_utc"] = pd.to_datetime(
            text_documents["daily_boundary_utc"],
            errors="coerce"
        ).dt.date

        text_reference_rows = []

        for row in text_documents.itertuples(index=False):

            text_reference_rows.append(
                (
                    row.document_id,
                    sql_value(row.period),
                    row.source_key,
                    row.channel,
                    sql_value(row.actor_id),
                    sql_value(row.actor_name),
                    sql_value(row.actor_type),
                    row.doc_type,
                    sql_value(row.content_type),
                    sql_value(row.language),
                    (
                        row.published_at_utc.to_pydatetime()
                        if pd.notna(row.published_at_utc)
                        else None
                    ),
                    sql_value(row.published_date),
                    sql_value(row.timestamp_precision),
                    sql_value(row.daily_boundary_utc),
                    sql_value(row.modelling_period),
                    sql_value(row.url),
                    sql_value(row.title),
                    (
                        bool(row.eligible)
                        if pd.notna(row.eligible)
                        else None
                    ),
                    sql_value(row.authorship),
                    sql_value(row.post_type),
                    sql_value(row.event_group_id),
                    sql_value(row.duplicate_of),
                    "text_documents.csv",
                )
            )

        cur.executemany("""
            INSERT INTO text_event_references (
                document_id,
                period,
                source_key,
                channel,
                actor_id,
                actor_name,
                actor_type,
                doc_type,
                content_type,
                language,
                published_at_utc,
                published_date,
                timestamp_precision,
                daily_boundary_utc,
                modelling_period,
                url,
                title,
                eligible,
                authorship,
                post_type,
                event_group_id,
                duplicate_of,
                source_file
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s
            )

            ON CONFLICT (document_id)
            DO UPDATE SET
                period = EXCLUDED.period,
                source_key = EXCLUDED.source_key,
                channel = EXCLUDED.channel,
                actor_id = EXCLUDED.actor_id,
                actor_name = EXCLUDED.actor_name,
                actor_type = EXCLUDED.actor_type,
                doc_type = EXCLUDED.doc_type,
                content_type = EXCLUDED.content_type,
                language = EXCLUDED.language,
                published_at_utc = EXCLUDED.published_at_utc,
                published_date = EXCLUDED.published_date,
                timestamp_precision = EXCLUDED.timestamp_precision,
                daily_boundary_utc = EXCLUDED.daily_boundary_utc,
                modelling_period = EXCLUDED.modelling_period,
                url = EXCLUDED.url,
                title = EXCLUDED.title,
                eligible = EXCLUDED.eligible,
                authorship = EXCLUDED.authorship,
                post_type = EXCLUDED.post_type,
                event_group_id = EXCLUDED.event_group_id,
                duplicate_of = EXCLUDED.duplicate_of,
                source_file = EXCLUDED.source_file;
        """, text_reference_rows)

        print(
            f"Processed {len(text_reference_rows)} "
            "text/event reference rows."
        )

                # ====================================================
        # 6. LOAD TEXT DOCUMENT TARGETS
        # ====================================================

        print("\nLoading text document targets...")

        text_targets = read_sentiment_handover(
            "text_document_targets.csv"
        )

        text_target_rows = []

        for row in text_targets.itertuples(index=False):

            text_target_rows.append(
                (
                    row.document_id,
                    row.target,
                    sql_value(row.target_basis),
                    bool(row.sentiment_in_scope),
                )
            )

        cur.executemany("""
            INSERT INTO text_event_targets (
                document_id,
                target,
                target_basis,
                sentiment_in_scope
            )
            VALUES (
                %s, %s, %s, %s
            )

            ON CONFLICT (document_id, target)
            DO UPDATE SET
                target_basis = EXCLUDED.target_basis,
                sentiment_in_scope = EXCLUDED.sentiment_in_scope;
        """, text_target_rows)

        print(
            f"Processed {len(text_target_rows)} "
            "text document target rows."
        )

                # ====================================================
        # 7. LOAD TEXT SENTIMENT ANNOTATIONS
        # ====================================================

        print("\nLoading text sentiment annotations...")

        text_annotations = read_sentiment_handover(
            "text_sentiment_annotations.csv"
        )

        text_annotations["annotated_at"] = pd.to_datetime(
            text_annotations["annotated_at"],
            utc=True,
            errors="coerce"
        )

        annotation_rows = []

        for row in text_annotations.itertuples(index=False):

            annotation_rows.append(
                (
                    row.annotation_id,
                    row.document_id,
                    row.target,
                    sql_value(row.method_id),
                    sql_value(row.method_version),
                    sql_value(row.origin),
                    sql_value(row.label),
                    sql_value(row.status),
                    sql_value(row.review_status),
                    (
                        row.annotated_at.to_pydatetime()
                        if pd.notna(row.annotated_at)
                        else None
                    ),
                )
            )

        cur.executemany("""
            INSERT INTO text_sentiment_annotations (
                annotation_id,
                document_id,
                target,
                method_id,
                method_version,
                origin,
                label,
                status,
                review_status,
                annotated_at
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            )

            ON CONFLICT (annotation_id)
            DO UPDATE SET
                document_id = EXCLUDED.document_id,
                target = EXCLUDED.target,
                method_id = EXCLUDED.method_id,
                method_version = EXCLUDED.method_version,
                origin = EXCLUDED.origin,
                label = EXCLUDED.label,
                status = EXCLUDED.status,
                review_status = EXCLUDED.review_status,
                annotated_at = EXCLUDED.annotated_at;
        """, annotation_rows)

        print(
            f"Processed {len(annotation_rows)} "
            "text sentiment annotation rows."
        )

                # ====================================================
        # 8. LOAD DAILY TEXT FEATURES
        # ====================================================

        print("\nLoading daily text features...")

        daily_text = read_sentiment_handover(
            "text_daily_features.csv"
        )

        daily_text["boundary_utc"] = pd.to_datetime(
            daily_text["boundary_utc"],
            errors="raise"
        ).dt.date

        daily_text_rows = []

        for row in daily_text.itertuples(index=False):

            daily_text_rows.append(
                (
                    row.boundary_utc,
                    row.modelling_period,
                    row.channel,
                    row.actor_type,
                    row.target,
                    row.content_group,
                    row.coverage_status,
                    int(row.n_documents),
                    int(row.n_distinct_events),
                    int(row.sentiment_denominator_scored),
                    int(row.n_positive),
                    int(row.n_negative),
                    int(row.n_neutral),
                    int(row.n_unclear),
                    int(row.n_not_processed),
                    int(row.n_failed_processing),
                    sql_value(row.share_positive),
                    sql_value(row.share_negative),
                    sql_value(row.net_tone),
                    sql_value(row.annotation_status),
                    sql_value(row.timestamp_basis),
                    sql_value(row.validation_status),
                    "text_daily_features.csv",
                )
            )

        cur.executemany("""
            INSERT INTO text_daily_features (
                boundary_utc,
                modelling_period,
                channel,
                actor_type,
                target,
                content_group,
                coverage_status,
                n_documents,
                n_distinct_events,
                sentiment_denominator_scored,
                n_positive,
                n_negative,
                n_neutral,
                n_unclear,
                n_not_processed,
                n_failed_processing,
                share_positive,
                share_negative,
                net_tone,
                annotation_status,
                timestamp_basis,
                validation_status,
                source_file
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s
            )

            ON CONFLICT (
                boundary_utc,
                channel,
                actor_type,
                target,
                content_group
            )
            DO UPDATE SET
                modelling_period = EXCLUDED.modelling_period,
                coverage_status = EXCLUDED.coverage_status,
                n_documents = EXCLUDED.n_documents,
                n_distinct_events = EXCLUDED.n_distinct_events,
                sentiment_denominator_scored =
                    EXCLUDED.sentiment_denominator_scored,
                n_positive = EXCLUDED.n_positive,
                n_negative = EXCLUDED.n_negative,
                n_neutral = EXCLUDED.n_neutral,
                n_unclear = EXCLUDED.n_unclear,
                n_not_processed = EXCLUDED.n_not_processed,
                n_failed_processing = EXCLUDED.n_failed_processing,
                share_positive = EXCLUDED.share_positive,
                share_negative = EXCLUDED.share_negative,
                net_tone = EXCLUDED.net_tone,
                annotation_status = EXCLUDED.annotation_status,
                timestamp_basis = EXCLUDED.timestamp_basis,
                validation_status = EXCLUDED.validation_status,
                source_file = EXCLUDED.source_file;
        """, daily_text_rows)

        print(
            f"Processed {len(daily_text_rows)} "
            "daily text feature rows."
        )

                # ====================================================
        # 9. LOAD DAILY SOCIAL FEATURES
        # ====================================================

        print("\nLoading daily social features...")

        daily_social = read_sentiment_handover(
            "text_daily_social.csv"
        )

        daily_social["boundary_utc"] = pd.to_datetime(
            daily_social["boundary_utc"],
            errors="raise"
        ).dt.date

        daily_social_rows = []

        for row in daily_social.itertuples(index=False):

            daily_social_rows.append(
                (
                    row.boundary_utc,
                    row.modelling_period,
                    row.actor_id,
                    row.coverage_status,
                    int(row.n_posts_in_archive),
                    int(row.n_explicit_crypto_posts),
                    int(row.n_explicit_own_or_comment_text),
                    int(row.n_explicit_pure_repost),
                    "text_daily_social.csv",
                )
            )

        cur.executemany("""
            INSERT INTO text_daily_social (
                boundary_utc,
                modelling_period,
                actor_id,
                coverage_status,
                n_posts_in_archive,
                n_explicit_crypto_posts,
                n_explicit_own_or_comment_text,
                n_explicit_pure_repost,
                source_file
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s
            )

            ON CONFLICT (
                boundary_utc,
                actor_id
            )
            DO UPDATE SET
                modelling_period = EXCLUDED.modelling_period,
                coverage_status = EXCLUDED.coverage_status,
                n_posts_in_archive = EXCLUDED.n_posts_in_archive,
                n_explicit_crypto_posts =
                    EXCLUDED.n_explicit_crypto_posts,
                n_explicit_own_or_comment_text =
                    EXCLUDED.n_explicit_own_or_comment_text,
                n_explicit_pure_repost =
                    EXCLUDED.n_explicit_pure_repost,
                source_file = EXCLUDED.source_file;
        """, daily_social_rows)

        print(
            f"Processed {len(daily_social_rows)} "
            "daily social feature rows."
        )

        # ====================================================
        # 10. VERIFY DATABASE COUNTS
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

        cur.execute("""
            SELECT COUNT(*)
            FROM text_event_references;
        """)
        text_reference_count = cur.fetchone()[0]

        cur.execute("""
            SELECT COUNT(*)
            FROM text_event_targets;
        """)
        text_target_count = cur.fetchone()[0]

        cur.execute("""
            SELECT COUNT(*)
            FROM text_sentiment_annotations;
        """)
        annotation_count = cur.fetchone()[0]

        cur.execute("""
            SELECT COUNT(*)
            FROM text_daily_features;
        """)
        daily_text_count = cur.fetchone()[0]

        cur.execute("""
            SELECT COUNT(*)
            FROM text_daily_social;
        """)
        daily_social_count = cur.fetchone()[0]

        print("\n--------------------------------")
        print("DATABASE CHECK")
        print("--------------------------------")
        print("equity_observations:", observation_count)
        print("equity_features:", feature_count)
        print("crypto_observations:", crypto_count)
        print("crypto_targets:", target_count)
        print("text_event_references:", text_reference_count)
        print("text_event_targets:", text_target_count)
        print("text_sentiment_annotations:", annotation_count)
        print("text_daily_features:", daily_text_count)
        print("text_daily_social:", daily_social_count)


print("\nPostgreSQL data load complete.")