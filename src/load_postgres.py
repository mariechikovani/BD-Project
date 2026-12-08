import os
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zipfile import ZipFile

import pandas as pd
import psycopg

# ============================================================
# PROJECT PATHS
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATABASE_NAME = os.environ.get(
    "BD_PROJECT_DATABASE",
    "bd_project_midterm_resubmission",
)

if (
    not DATABASE_NAME.startswith("bd_project_midterm")
    or DATABASE_NAME.endswith("_v2")
):
    raise RuntimeError(
        "Refusing to load data into a Part 2 database; "
        "use the isolated midterm database"
    )

PERIOD_EXPECTATIONS = {
    "weekly": {
        "crypto": 312,
        "equity": 156,
        "text": 312,
        "per_asset": 156,
        "period_counts": {
            "development": 103,
            "crosses_into_2025": 1,
            "holdout_2025": 52,
        },
        "days": 7,
    },
    "biweekly": {
        "crypto": 156,
        "equity": 78,
        "text": 156,
        "per_asset": 78,
        "period_counts": {
            "development": 51,
            "crosses_into_2025": 1,
            "holdout_2025": 26,
        },
        "days": 14,
    },
}

TEXT_PERIOD_NUMERIC_COLUMNS = (
    "target_text_n_documents",
    "target_text_n_scored",
    "target_text_n_positive",
    "target_text_n_negative",
    "target_text_n_neutral",
    "target_text_n_unclear",
    "target_text_n_not_processed",
    "target_text_share_positive",
    "target_text_share_negative",
    "target_text_net_tone",
    "general_text_n_documents",
    "general_text_n_scored",
    "general_text_n_positive",
    "general_text_n_negative",
    "general_text_n_neutral",
    "general_text_n_unclear",
    "general_text_n_not_processed",
    "general_text_share_positive",
    "general_text_share_negative",
    "general_text_net_tone",
    "musk_n_posts_in_archive",
    "musk_n_explicit_crypto_posts",
    "musk_n_explicit_own_or_comment_text",
    "trump_n_posts_in_archive",
    "trump_n_explicit_crypto_posts",
    "trump_n_explicit_own_or_comment_text",
)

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


def validate_numeric_columns(
    frame,
    columns,
    context,
    nullable_columns=(),
    integer_columns=(),
):
    nullable_columns = set(nullable_columns)
    integer_columns = set(integer_columns)
    for column in columns:
        for index, value in frame[column].items():
            if pd.isna(value):
                if column not in nullable_columns:
                    raise ValueError(f"{context}: missing required {column} at row {index}")
                continue
            try:
                number = Decimal(str(value))
            except (InvalidOperation, ValueError) as error:
                raise ValueError(
                    f"{context}: invalid numeric {column} at row {index}: {value!r}"
                ) from error
            if not number.is_finite():
                raise ValueError(
                    f"{context}: non-finite {column} at row {index}: {value!r}"
                )
            if column in integer_columns and number != number.to_integral_value():
                raise ValueError(
                    f"{context}: non-integer count {column} at row {index}: {value!r}"
                )


def read_sentiment_handover(filename):
    with ZipFile(SENTIMENT_HANDOVER_ZIP) as archive:
        with archive.open(filename) as file:
            return pd.read_csv(file, low_memory=False)

# ============================================================
# CONNECT TO POSTGRESQL
# ============================================================

print("Connecting to PostgreSQL...")

with psycopg.connect(dbname=DATABASE_NAME) as conn:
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
        # 10. LOAD WEEKLY AND BI-WEEKLY SOURCE FEATURES
        # ====================================================

        period_sources = {
            "weekly": {
                "crypto": PROJECT_ROOT / "data" / "processed" / "crypto"
                / "crypto_weekly_targets.csv",
                "equity": PROJECT_ROOT / "data" / "processed" / "financial"
                / "equity_weekly_features.csv",
                "text": PROJECT_ROOT / "data" / "processed" / "text"
                / "text-expansion-1.0" / "exports" / "weekly_text_features.csv",
            },
            "biweekly": {
                "crypto": PROJECT_ROOT / "data" / "processed" / "crypto"
                / "crypto_biweekly_targets.csv",
                "equity": PROJECT_ROOT / "data" / "processed" / "financial"
                / "equity_biweekly_features.csv",
                "text": PROJECT_ROOT / "data" / "processed" / "text"
                / "text-expansion-1.0" / "exports" / "biweekly_text_features.csv",
            },
        }
        period_source_keys = {}

        for frequency, paths in period_sources.items():
            print(f"\nLoading {frequency} integration sources...")

            crypto_period = pd.read_csv(
                paths["crypto"],
                dtype={
                    "reference_price": str,
                    "future_price": str,
                    "volume_quote": str,
                },
            )
            equity_period = pd.read_csv(paths["equity"])
            text_period = pd.read_csv(paths["text"])

            for frame in (crypto_period, equity_period, text_period):
                frame["prediction_time_utc"] = pd.to_datetime(
                    frame["prediction_time_utc"],
                    utc=True,
                    errors="raise",
                )

            for ticker in ("aapl", "msft", "nvda", "spy"):
                date_column = f"{ticker}_session_date"
                equity_period[date_column] = pd.to_datetime(
                    equity_period[date_column],
                    errors="raise",
                ).dt.date

            crypto_period["target_end_utc"] = pd.to_datetime(
                crypto_period["target_end_utc"],
                utc=True,
                errors="raise",
            )
            if crypto_period["target_end_utc"].isna().any():
                raise ValueError(f"{frequency}: crypto has missing target endpoints")

            expected = PERIOD_EXPECTATIONS[frequency]
            for source_name, frame in (
                ("crypto", crypto_period),
                ("equity", equity_period),
                ("text", text_period),
            ):
                if len(frame) != expected[source_name]:
                    raise ValueError(
                        f"{frequency}: expected {expected[source_name]} "
                        f"{source_name} rows, found {len(frame)}"
                    )
                if frame["prediction_time_utc"].isna().any():
                    raise ValueError(
                        f"{frequency}: {source_name} has missing prediction timestamps"
                    )

            if set(crypto_period["asset"]) != {"BTC", "ETH"}:
                raise ValueError(f"{frequency}: crypto assets must be exactly BTC and ETH")
            if set(text_period["crypto_asset"]) != {"BTC", "ETH"}:
                raise ValueError(f"{frequency}: text assets must be exactly BTC and ETH")
            for source_name, frame, asset_column in (
                ("crypto", crypto_period, "asset"),
                ("text", text_period, "crypto_asset"),
            ):
                counts = frame[asset_column].value_counts().to_dict()
                if counts != {
                    "BTC": expected["per_asset"],
                    "ETH": expected["per_asset"],
                }:
                    raise ValueError(
                        f"{frequency}: unexpected {source_name} asset counts: {counts}"
                    )
            if not {"BTC", "ETH"}.issubset(asset_map):
                raise ValueError(f"{frequency}: BTC and ETH are missing from assets")

            validate_numeric_columns(
                crypto_period,
                (
                    "n_candles",
                    "reference_price",
                    "past_return",
                    "realized_volatility",
                    "volume_quote",
                    "future_price",
                    "target",
                ),
                f"{frequency} crypto",
                integer_columns=("n_candles",),
            )
            equity_numeric_columns = [
                f"{ticker}_{suffix}"
                for ticker in ("aapl", "msft", "nvda", "spy")
                for suffix in ("return", "volatility", "n_sessions")
            ]
            validate_numeric_columns(
                equity_period,
                equity_numeric_columns,
                f"{frequency} equity",
                integer_columns=(
                    "aapl_n_sessions",
                    "msft_n_sessions",
                    "nvda_n_sessions",
                    "spy_n_sessions",
                ),
            )
            text_integer_columns = {
                column for column in TEXT_PERIOD_NUMERIC_COLUMNS
                if "_n_" in column
            }
            validate_numeric_columns(
                text_period,
                TEXT_PERIOD_NUMERIC_COLUMNS,
                f"{frequency} text",
                nullable_columns=TEXT_PERIOD_NUMERIC_COLUMNS,
                integer_columns=text_integer_columns,
            )

            holdout_start = pd.Timestamp("2025-01-01", tz="UTC")
            expected_period_counts = expected["period_counts"]
            for row in crypto_period.itertuples(index=False):
                prediction_time = row.prediction_time_utc.to_pydatetime()
                target_end = row.target_end_utc.to_pydatetime()
                if (
                    prediction_time.weekday() != 0
                    or prediction_time.time() != pd.Timestamp("00:00:00").time()
                ):
                    raise ValueError(
                        f"{frequency}: prediction boundary is not Monday 00:00 UTC"
                    )
                if (
                    target_end - prediction_time
                ).total_seconds() != expected["days"] * 86400:
                    raise ValueError(f"{frequency}: invalid crypto target horizon")
                if target_end <= holdout_start:
                    expected_period = "development"
                elif prediction_time < holdout_start:
                    expected_period = "crosses_into_2025"
                else:
                    expected_period = "holdout_2025"
                if row.period != expected_period:
                    raise ValueError(
                        f"{frequency}: incorrect crypto period for "
                        f"{row.asset} at {prediction_time}"
                    )

            for asset in ("BTC", "ETH"):
                asset_rows = crypto_period[crypto_period["asset"] == asset]
                actual_period_counts = (
                    asset_rows["period"].value_counts().to_dict()
                )
                if actual_period_counts != expected_period_counts:
                    raise ValueError(
                        f"{frequency}: unexpected {asset} period counts: "
                        f"{actual_period_counts}"
                    )

            for source_name, frame in (
                ("equity", equity_period),
                ("text", text_period),
            ):
                for row in frame.itertuples(index=False):
                    prediction_time = row.prediction_time_utc
                    expected_period = (
                        "development"
                        if prediction_time < holdout_start
                        else "holdout_2025"
                    )
                    if row.period != expected_period:
                        raise ValueError(
                            f"{frequency}: {source_name} period does not match "
                            f"prediction boundary {prediction_time}"
                        )
            for _, row in equity_period.iterrows():
                prediction_date = row["prediction_time_utc"].date()
                for ticker in ("aapl", "msft", "nvda", "spy"):
                    if row[f"{ticker}_session_date"] >= prediction_date:
                        raise ValueError(
                            f"{frequency}: {ticker.upper()} session is not before "
                            "its prediction boundary"
                        )

            crypto_keys = set(zip(
                crypto_period["asset"],
                crypto_period["prediction_time_utc"],
            ))
            equity_keys = set(equity_period["prediction_time_utc"])
            text_keys = set(zip(
                text_period["crypto_asset"],
                text_period["prediction_time_utc"],
            ))

            if crypto_period.duplicated(["asset", "prediction_time_utc"]).any():
                raise ValueError(f"{frequency}: duplicate crypto source keys")
            if equity_period["prediction_time_utc"].duplicated().any():
                raise ValueError(f"{frequency}: duplicate equity source keys")
            if text_period.duplicated(
                ["crypto_asset", "prediction_time_utc"]
            ).any():
                raise ValueError(f"{frequency}: duplicate text source keys")

            expected_equity_keys = {
                prediction_time for _, prediction_time in crypto_keys
            }
            if equity_keys != expected_equity_keys:
                raise ValueError(
                    f"{frequency}: unmatched equity source timestamps; "
                    f"missing={len(expected_equity_keys - equity_keys)}, "
                    f"extra={len(equity_keys - expected_equity_keys)}"
                )
            if text_keys != crypto_keys:
                raise ValueError(
                    f"{frequency}: unmatched crypto/text source keys; "
                    f"missing={len(crypto_keys - text_keys)}, "
                    f"extra={len(text_keys - crypto_keys)}"
                )
            period_source_keys[frequency] = {
                "crypto": crypto_keys,
                "equity": equity_keys,
                "text": text_keys,
            }

            existing_key_queries = {
                "crypto": (
                    """
                    SELECT a.symbol, p.prediction_time_utc
                    FROM crypto_period_targets p
                    JOIN assets a ON a.asset_id = p.asset_id
                    WHERE p.frequency = %s
                    """,
                    crypto_keys,
                    "crypto_period_targets",
                ),
                "equity": (
                    """
                    SELECT p.prediction_time_utc
                    FROM equity_period_features p
                    WHERE p.frequency = %s
                    """,
                    equity_keys,
                    "equity_period_features",
                ),
                "text": (
                    """
                    SELECT a.symbol, p.prediction_time_utc
                    FROM text_period_features p
                    JOIN assets a ON a.asset_id = p.asset_id
                    WHERE p.frequency = %s
                    """,
                    text_keys,
                    "text_period_features",
                ),
            }
            stale_records = {}
            for source_name, (query, source_keys, table_name) in (
                existing_key_queries.items()
            ):
                cur.execute(query, (frequency,))
                fetched_keys = cur.fetchall()
                if source_name == "equity":
                    existing_keys = {
                        (pd.Timestamp(row[0]),) for row in fetched_keys
                    }
                    normalized_source_keys = {
                        (pd.Timestamp(key),) for key in source_keys
                    }
                else:
                    existing_keys = {
                        (row[0], pd.Timestamp(row[1])) for row in fetched_keys
                    }
                    normalized_source_keys = set(source_keys)
                stale_records[source_name] = (
                    existing_keys - normalized_source_keys
                )
                if source_name == "equity":
                    for (prediction_time,) in stale_records[source_name]:
                        cur.execute(
                            """
                            DELETE FROM equity_period_features
                            WHERE frequency = %s AND prediction_time_utc = %s
                            """,
                            (frequency, prediction_time.to_pydatetime()),
                        )
                elif source_name == "crypto":
                    for symbol, prediction_time in stale_records[source_name]:
                        cur.execute(
                            """
                            DELETE FROM crypto_period_targets
                            WHERE frequency = %s
                              AND asset_id = %s
                              AND prediction_time_utc = %s
                            """,
                            (
                                frequency,
                                asset_map[symbol],
                                prediction_time.to_pydatetime(),
                            ),
                        )
                else:
                    for symbol, prediction_time in stale_records[source_name]:
                        cur.execute(
                            """
                            DELETE FROM text_period_features
                            WHERE frequency = %s
                              AND asset_id = %s
                              AND prediction_time_utc = %s
                            """,
                            (
                                frequency,
                                asset_map[symbol],
                                prediction_time.to_pydatetime(),
                            ),
                        )
                if stale_records[source_name]:
                    print(
                        f"Removed {len(stale_records[source_name])} stale "
                        f"{frequency} {table_name} records."
                    )

            crypto_period_rows = []
            for row in crypto_period.itertuples(index=False):
                crypto_period_rows.append(
                    (
                        frequency,
                        asset_map[row.asset],
                        row.prediction_time_utc.to_pydatetime(),
                        row.period,
                        int(row.n_candles),
                        row.reference_price,
                        row.past_return,
                        row.realized_volatility,
                        row.volume_quote,
                        row.target_end_utc.to_pydatetime(),
                        row.future_price,
                        row.target,
                    )
                )

            cur.executemany("""
                INSERT INTO crypto_period_targets (
                    frequency, asset_id, prediction_time_utc, period,
                    n_candles, reference_price, past_return,
                    realized_volatility, volume_quote, target_end_utc,
                    future_price, target
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (frequency, asset_id, prediction_time_utc)
                DO UPDATE SET
                    period = EXCLUDED.period,
                    n_candles = EXCLUDED.n_candles,
                    reference_price = EXCLUDED.reference_price,
                    past_return = EXCLUDED.past_return,
                    realized_volatility = EXCLUDED.realized_volatility,
                    volume_quote = EXCLUDED.volume_quote,
                    target_end_utc = EXCLUDED.target_end_utc,
                    future_price = EXCLUDED.future_price,
                    target = EXCLUDED.target;
            """, crypto_period_rows)

            equity_period_rows = []
            for row in equity_period.itertuples(index=False):
                equity_period_rows.append(
                    (
                        frequency,
                        row.prediction_time_utc.to_pydatetime(),
                        row.period,
                        row.aapl_session_date,
                        row.aapl_return,
                        row.aapl_volatility,
                        int(row.aapl_n_sessions),
                        row.msft_session_date,
                        row.msft_return,
                        row.msft_volatility,
                        int(row.msft_n_sessions),
                        row.nvda_session_date,
                        row.nvda_return,
                        row.nvda_volatility,
                        int(row.nvda_n_sessions),
                        row.spy_session_date,
                        row.spy_return,
                        row.spy_volatility,
                        int(row.spy_n_sessions),
                    )
                )

            cur.executemany("""
                INSERT INTO equity_period_features (
                    frequency, prediction_time_utc, period,
                    aapl_session_date, aapl_return, aapl_volatility,
                    aapl_n_sessions, msft_session_date, msft_return,
                    msft_volatility, msft_n_sessions, nvda_session_date,
                    nvda_return, nvda_volatility, nvda_n_sessions,
                    spy_session_date, spy_return, spy_volatility,
                    spy_n_sessions
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (frequency, prediction_time_utc)
                DO UPDATE SET
                    period = EXCLUDED.period,
                    aapl_session_date = EXCLUDED.aapl_session_date,
                    aapl_return = EXCLUDED.aapl_return,
                    aapl_volatility = EXCLUDED.aapl_volatility,
                    aapl_n_sessions = EXCLUDED.aapl_n_sessions,
                    msft_session_date = EXCLUDED.msft_session_date,
                    msft_return = EXCLUDED.msft_return,
                    msft_volatility = EXCLUDED.msft_volatility,
                    msft_n_sessions = EXCLUDED.msft_n_sessions,
                    nvda_session_date = EXCLUDED.nvda_session_date,
                    nvda_return = EXCLUDED.nvda_return,
                    nvda_volatility = EXCLUDED.nvda_volatility,
                    nvda_n_sessions = EXCLUDED.nvda_n_sessions,
                    spy_session_date = EXCLUDED.spy_session_date,
                    spy_return = EXCLUDED.spy_return,
                    spy_volatility = EXCLUDED.spy_volatility,
                    spy_n_sessions = EXCLUDED.spy_n_sessions;
            """, equity_period_rows)

            text_period_rows = []
            text_integer_columns = {
                column for column in TEXT_PERIOD_NUMERIC_COLUMNS
                if "_n_" in column
            }
            for row in text_period.itertuples(index=False):
                values = row._asdict()
                numeric_values = []
                for column in TEXT_PERIOD_NUMERIC_COLUMNS:
                    value = values[column]
                    if pd.isna(value):
                        numeric_values.append(None)
                    elif column in text_integer_columns:
                        numeric_values.append(int(value))
                    else:
                        numeric_values.append(float(value))
                text_period_rows.append(
                    (
                        frequency,
                        asset_map[values["crypto_asset"]],
                        values["prediction_time_utc"].to_pydatetime(),
                        values["period"],
                        values["text_coverage"],
                        *numeric_values,
                    )
                )

            text_columns = ", ".join(TEXT_PERIOD_NUMERIC_COLUMNS)
            text_placeholders = ", ".join(
                ["%s"] * (5 + len(TEXT_PERIOD_NUMERIC_COLUMNS))
            )
            text_updates = ", ".join(
                f"{column} = EXCLUDED.{column}"
                for column in [
                    "period",
                    "text_coverage",
                    *TEXT_PERIOD_NUMERIC_COLUMNS,
                ]
            )
            cur.executemany(f"""
                INSERT INTO text_period_features (
                    frequency, asset_id, prediction_time_utc, period,
                    text_coverage, {text_columns}
                )
                VALUES ({text_placeholders})
                ON CONFLICT (frequency, asset_id, prediction_time_utc)
                DO UPDATE SET {text_updates};
            """, text_period_rows)

            print(
                f"Loaded {len(crypto_period_rows)} crypto, "
                f"{len(equity_period_rows)} equity and "
                f"{len(text_period_rows)} text {frequency} rows."
            )

        # ====================================================
        # 11. VERIFY DATABASE COUNTS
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

        cur.execute("""
            SELECT frequency, COUNT(*)
            FROM crypto_period_targets
            GROUP BY frequency
            ORDER BY frequency;
        """)
        period_crypto_counts = cur.fetchall()

        cur.execute("""
            SELECT frequency, COUNT(*)
            FROM equity_period_features
            GROUP BY frequency
            ORDER BY frequency;
        """)
        period_equity_counts = cur.fetchall()

        cur.execute("""
            SELECT frequency, COUNT(*)
            FROM text_period_features
            GROUP BY frequency
            ORDER BY frequency;
        """)
        period_text_counts = cur.fetchall()

        expected_crypto_counts = {
            frequency: values["crypto"]
            for frequency, values in PERIOD_EXPECTATIONS.items()
        }
        expected_equity_counts = {
            frequency: values["equity"]
            for frequency, values in PERIOD_EXPECTATIONS.items()
        }
        expected_text_counts = {
            frequency: values["text"]
            for frequency, values in PERIOD_EXPECTATIONS.items()
        }
        for table_name, actual_rows, expected_counts in (
            ("crypto_period_targets", period_crypto_counts, expected_crypto_counts),
            ("equity_period_features", period_equity_counts, expected_equity_counts),
            ("text_period_features", period_text_counts, expected_text_counts),
        ):
            if dict(actual_rows) != expected_counts:
                raise ValueError(
                    f"Unexpected {table_name} database counts: "
                    f"{dict(actual_rows)}; expected {expected_counts}"
                )

        for frequency, source_keys in period_source_keys.items():
            cur.execute(
                """
                SELECT a.symbol, p.prediction_time_utc
                FROM crypto_period_targets p
                JOIN assets a ON a.asset_id = p.asset_id
                WHERE p.frequency = %s
                """,
                (frequency,),
            )
            database_crypto_keys = {
                (symbol, pd.Timestamp(prediction_time))
                for symbol, prediction_time in cur.fetchall()
            }
            cur.execute(
                """
                SELECT prediction_time_utc
                FROM equity_period_features
                WHERE frequency = %s
                """,
                (frequency,),
            )
            database_equity_keys = {
                pd.Timestamp(row[0]) for row in cur.fetchall()
            }
            cur.execute(
                """
                SELECT a.symbol, p.prediction_time_utc
                FROM text_period_features p
                JOIN assets a ON a.asset_id = p.asset_id
                WHERE p.frequency = %s
                """,
                (frequency,),
            )
            database_text_keys = {
                (symbol, pd.Timestamp(prediction_time))
                for symbol, prediction_time in cur.fetchall()
            }
            if database_crypto_keys != source_keys["crypto"]:
                raise ValueError(
                    f"{frequency}: crypto database keys differ from source keys"
                )
            if database_equity_keys != source_keys["equity"]:
                raise ValueError(
                    f"{frequency}: equity database keys differ from source keys"
                )
            if database_text_keys != source_keys["text"]:
                raise ValueError(
                    f"{frequency}: text database keys differ from source keys"
                )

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
        print("crypto_period_targets:", period_crypto_counts)
        print("equity_period_features:", period_equity_counts)
        print("text_period_features:", period_text_counts)


print("\nPostgreSQL data load complete.")