import csv
import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
HOLDOUT_START = datetime(2025, 1, 1, tzinfo=timezone.utc)
PERIODS = {
    "weekly": {
        "days": 7,
        "start": datetime(2023, 1, 9, tzinfo=timezone.utc),
        "expected_rows": 312,
        "rows_per_asset": 156,
        "development": 103,
        "crosses_into_2025": 1,
        "holdout_2025": 52,
    },
    "biweekly": {
        "days": 14,
        "start": datetime(2023, 1, 16, tzinfo=timezone.utc),
        "expected_rows": 156,
        "rows_per_asset": 78,
        "development": 51,
        "crosses_into_2025": 1,
        "holdout_2025": 26,
    },
}
TEXT_NUMERIC_COLUMNS = (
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
EQUITY_COLUMNS = tuple(
    column
    for ticker in ("aapl", "msft", "nvda", "spy")
    for column in (
        f"{ticker}_session_date",
        f"{ticker}_return",
        f"{ticker}_volatility",
        f"{ticker}_n_sessions",
    )
)
PERIOD_FEATURE_COLUMNS = (
    "crypto_asset_id",
    "crypto_asset",
    "prediction_time_utc",
    "period",
    "n_candles",
    "crypto_reference_price",
    "past_return",
    "realized_volatility",
    "volume_quote",
    *EQUITY_COLUMNS,
    "text_coverage",
    *TEXT_NUMERIC_COLUMNS,
)
PERIOD_OUTPUT_COLUMNS = (
    *PERIOD_FEATURE_COLUMNS,
    "target_end_utc",
    "future_price",
    "target",
)
EXACT_NUMERIC_COLUMNS = {
    "crypto_reference_price",
    "future_price",
    "volume_quote",
    "n_candles",
    *(column for column in PERIOD_FEATURE_COLUMNS if "_n_" in column),
}


def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(
        timezone.utc
    )


def source_paths(frequency):
    return {
        "crypto": ROOT / "data" / "processed" / "crypto"
        / f"crypto_{frequency}_targets.csv",
        "equity": ROOT / "data" / "processed" / "financial"
        / f"equity_{frequency}_features.csv",
        "text": ROOT / "data" / "processed" / "text"
        / "text-expansion-1.0" / "exports"
        / f"{frequency}_text_features.csv",
        "integrated": ROOT / "data" / "integrated"
        / f"integrated_{frequency}_dataset.csv",
    }


def expected_columns():
    return list(PERIOD_OUTPUT_COLUMNS)


@pytest.mark.parametrize("frequency", PERIODS)
def test_period_source_keys_boundaries_and_classifications(frequency):
    expected = PERIODS[frequency]
    paths = source_paths(frequency)
    crypto = read_csv(paths["crypto"])
    equity = read_csv(paths["equity"])
    text = read_csv(paths["text"])

    crypto_keys = {
        (row["asset"], timestamp(row["prediction_time_utc"])) for row in crypto
    }
    equity_keys = {timestamp(row["prediction_time_utc"]) for row in equity}
    text_keys = {
        (row["crypto_asset"], timestamp(row["prediction_time_utc"]))
        for row in text
    }

    assert len(crypto) == expected["expected_rows"]
    assert len(crypto_keys) == len(crypto)
    assert len(equity_keys) == len(equity)
    assert len(text_keys) == len(text)
    assert equity_keys == {time for _, time in crypto_keys}
    assert text_keys == crypto_keys

    schedule = [
        expected["start"] + timedelta(days=index * expected["days"])
        for index in range(expected["rows_per_asset"])
    ]
    assert schedule[0] == expected["start"]
    assert schedule[-1] == datetime(2025, 12, 29, tzinfo=timezone.utc)
    assert all(
        later - earlier == timedelta(days=expected["days"])
        for earlier, later in zip(schedule, schedule[1:])
    )
    assert equity_keys == set(schedule)

    crypto_period_counts = {}
    for asset in ("BTC", "ETH"):
        asset_rows = [row for row in crypto if row["asset"] == asset]
        assert len(asset_rows) == expected["rows_per_asset"]
        asset_schedule = sorted(
            timestamp(row["prediction_time_utc"]) for row in asset_rows
        )
        assert asset_schedule == schedule
        counts = {
            period: sum(row["period"] == period for row in asset_rows)
            for period in (
                "development",
                "crosses_into_2025",
                "holdout_2025",
            )
        }
        assert counts == {
            "development": expected["development"],
            "crosses_into_2025": expected["crosses_into_2025"],
            "holdout_2025": expected["holdout_2025"],
        }
        crypto_period_counts[asset] = counts

    assert sum(
        sum(counts.values()) for counts in crypto_period_counts.values()
    ) == len(crypto)

    for row in crypto:
        prediction_time = timestamp(row["prediction_time_utc"])
        target_end = timestamp(row["target_end_utc"])
        assert prediction_time.weekday() == 0
        assert prediction_time.time().isoformat() == "00:00:00"
        assert target_end == prediction_time + timedelta(days=expected["days"])
        if target_end <= HOLDOUT_START:
            independently_classified = "development"
        elif prediction_time < HOLDOUT_START:
            independently_classified = "crosses_into_2025"
        else:
            independently_classified = "holdout_2025"
        assert row["period"] == independently_classified
        assert row["future_price"] != ""
        assert row["target"] != ""
        calculated_target = (
            Decimal(row["future_price"]) / Decimal(row["reference_price"])
        ) - Decimal(1)
        assert math.isclose(
            float(row["target"]),
            float(calculated_target),
            rel_tol=1e-14,
            abs_tol=1e-15,
        )

    for row in equity:
        prediction_time = timestamp(row["prediction_time_utc"])
        expected_period = (
            "development" if prediction_time < HOLDOUT_START else "holdout_2025"
        )
        assert row["period"] == expected_period
        for ticker in ("aapl", "msft", "nvda", "spy"):
            session_date = datetime.fromisoformat(
                row[f"{ticker}_session_date"]
            ).date()
            assert session_date < prediction_time.date()

    for row in text:
        prediction_time = timestamp(row["prediction_time_utc"])
        expected_period = (
            "development" if prediction_time < HOLDOUT_START else "holdout_2025"
        )
        assert row["period"] == expected_period
        if row["text_coverage"] == "not_labelled_in_midterm":
            assert all(row[column] == "" for column in TEXT_NUMERIC_COLUMNS)


def assert_export_value(source_value, exported_value, column):
    if source_value == "":
        assert exported_value == "", f"{column} should remain NULL"
        return

    if column in ("prediction_time_utc", "target_end_utc"):
        assert timestamp(exported_value) == timestamp(source_value)
        return

    try:
        expected_number = Decimal(source_value)
        exported_number = Decimal(exported_value)
    except (InvalidOperation, ValueError):
        assert exported_value == source_value, f"{column} differs"
        return

    if column in EXACT_NUMERIC_COLUMNS:
        assert exported_number == expected_number, (
            f"{column} differs: source={source_value}, export={exported_value}"
        )
    else:
        assert math.isclose(
            float(exported_number),
            float(expected_number),
            rel_tol=1e-13,
            abs_tol=1e-15,
        ), f"{column} differs: source={source_value}, export={exported_value}"


@pytest.mark.parametrize("frequency", PERIODS)
def test_postgres_export_matches_independent_source_join(frequency):
    expected = PERIODS[frequency]
    paths = source_paths(frequency)
    crypto = read_csv(paths["crypto"])
    equity = read_csv(paths["equity"])
    text = read_csv(paths["text"])
    integrated = read_csv(paths["integrated"])

    crypto_by_key = {
        (row["asset"], timestamp(row["prediction_time_utc"])): row
        for row in crypto
    }
    equity_by_time = {
        timestamp(row["prediction_time_utc"]): row for row in equity
    }
    text_by_key = {
        (row["crypto_asset"], timestamp(row["prediction_time_utc"])): row
        for row in text
    }
    integrated_by_key = {
        (row["crypto_asset"], timestamp(row["prediction_time_utc"])): row
        for row in integrated
    }

    assert len(integrated) == expected["expected_rows"]
    assert list(integrated[0]) == expected_columns()
    assert len(integrated_by_key) == len(integrated)
    assert set(integrated_by_key) == set(crypto_by_key)

    assert {
        row["crypto_asset"]: int(row["crypto_asset_id"])
        for row in integrated
    } == {"BTC": 1, "ETH": 2}

    for key, crypto_row in crypto_by_key.items():
        _, prediction_time = key
        equity_row = equity_by_time[prediction_time]
        text_row = text_by_key[key]
        output = integrated_by_key[key]

        crypto_columns = {
            "asset": "crypto_asset",
            "reference_price": "crypto_reference_price",
        }
        for source_column, source_value in crypto_row.items():
            output_column = crypto_columns.get(source_column, source_column)
            assert_export_value(source_value, output[output_column], output_column)

        for source_column, source_value in equity_row.items():
            if source_column not in ("prediction_time_utc", "period"):
                assert_export_value(
                    source_value, output[source_column], source_column
                )

        for source_column, source_value in text_row.items():
            if source_column not in (
                "crypto_asset",
                "prediction_time_utc",
                "period",
            ):
                assert_export_value(
                    source_value, output[source_column], source_column
                )
