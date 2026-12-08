import os
import tempfile
from pathlib import Path

import pandas as pd
import psycopg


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
        "Refusing to export from a Part 2 database; use the isolated midterm database"
    )

OUTPUT_DIR = PROJECT_ROOT / "data" / "integrated"
OUTPUTS = {
    "daily": (
        "integrated_daily_dataset",
        OUTPUT_DIR / "integrated_daily_dataset.csv",
        2192,
        1096,
        70,
    ),
    "weekly": (
        "integrated_weekly_dataset",
        OUTPUT_DIR / "integrated_weekly_dataset.csv",
        312,
        156,
        55,
    ),
    "biweekly": (
        "integrated_biweekly_dataset",
        OUTPUT_DIR / "integrated_biweekly_dataset.csv",
        156,
        78,
        55,
    ),
}
PERIOD_COUNTS = {
    "weekly": {
        "development": 103,
        "crosses_into_2025": 1,
        "holdout_2025": 52,
    },
    "biweekly": {
        "development": 51,
        "crosses_into_2025": 1,
        "holdout_2025": 26,
    },
}
DAILY_OUTCOMES = (
    "target_end_1d_utc",
    "target_end_7d_utc",
    "target_end_30d_utc",
    "future_price_1d",
    "future_price_7d",
    "future_price_30d",
    "target_1d",
    "target_7d",
    "target_30d",
)
PERIOD_OUTCOMES = ("target_end_utc", "future_price", "target")
PERIOD_TEXT_COLUMNS = (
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


def validate_dataset(name, frame):
    view_name, _, expected_rows, expected_asset_rows, expected_columns = OUTPUTS[name]
    if frame.shape != (expected_rows, expected_columns):
        raise ValueError(
            f"{view_name} has dimensions {frame.shape}; expected "
            f"{expected_rows} x {expected_columns}"
        )

    required = {
        "crypto_asset",
        "prediction_time_utc",
        *(DAILY_OUTCOMES if name == "daily" else PERIOD_OUTCOMES),
    }
    if name != "daily":
        required.update(
            {
                "crypto_asset_id",
                "period",
                "text_coverage",
                *PERIOD_TEXT_COLUMNS,
            }
        )
    if not required.issubset(frame.columns):
        raise ValueError(
            f"{view_name} is missing required columns: "
            f"{sorted(required - set(frame.columns))}"
        )
    if frame[["crypto_asset", "prediction_time_utc"]].isna().any().any():
        raise ValueError(f"{view_name} contains a missing prediction key")
    if frame.duplicated(["crypto_asset", "prediction_time_utc"]).any():
        raise ValueError(f"{view_name} contains duplicate prediction keys")

    asset_counts = frame["crypto_asset"].value_counts().to_dict()
    if asset_counts != {"BTC": expected_asset_rows, "ETH": expected_asset_rows}:
        raise ValueError(
            f"{view_name} has unexpected per-asset counts: {asset_counts}"
        )

    outcomes = DAILY_OUTCOMES if name == "daily" else PERIOD_OUTCOMES
    if frame[list(outcomes)].isna().any().any():
        raise ValueError(f"{view_name} contains missing crypto outcomes")

    prediction_times = pd.to_datetime(
        frame["prediction_time_utc"], utc=True, errors="raise"
    )
    if prediction_times.isna().any():
        raise ValueError(f"{view_name} contains invalid prediction timestamps")

    if name == "daily":
        horizons = (1, 7, 30)
        for days in horizons:
            target_times = pd.to_datetime(
                frame[f"target_end_{days}d_utc"], utc=True, errors="raise"
            )
            if not (target_times - prediction_times).eq(
                pd.Timedelta(days=days)
            ).all():
                raise ValueError(
                    f"{view_name} contains an invalid {days}-day target horizon"
                )
        return

    expected_period = PERIOD_COUNTS[name]
    target_times = pd.to_datetime(
        frame["target_end_utc"], utc=True, errors="raise"
    )
    days = 7 if name == "weekly" else 14
    if not (target_times - prediction_times).eq(pd.Timedelta(days=days)).all():
        raise ValueError(f"{view_name} contains an invalid target horizon")
    if (
        prediction_times.dt.weekday.ne(0).any()
        or prediction_times.dt.hour.ne(0).any()
        or prediction_times.dt.minute.ne(0).any()
        or prediction_times.dt.second.ne(0).any()
        or prediction_times.dt.microsecond.ne(0).any()
        or prediction_times.dt.nanosecond.ne(0).any()
    ):
        raise ValueError(f"{view_name} contains a non-Monday 00:00 UTC boundary")

    holdout_start = pd.Timestamp("2025-01-01", tz="UTC")
    classifications = []
    for prediction_time, target_time in zip(prediction_times, target_times):
        if target_time <= holdout_start:
            classifications.append("development")
        elif prediction_time < holdout_start:
            classifications.append("crosses_into_2025")
        else:
            classifications.append("holdout_2025")
    if not frame["period"].eq(classifications).all():
        raise ValueError(f"{view_name} contains an invalid crypto period class")
    for asset in ("BTC", "ETH"):
        counts = (
            frame.loc[frame["crypto_asset"] == asset, "period"]
            .value_counts()
            .to_dict()
        )
        if counts != expected_period:
            raise ValueError(
                f"{view_name} has unexpected {asset} period counts: {counts}"
            )

    if "text_coverage" not in frame.columns:
        raise ValueError(f"{view_name} is missing text coverage metadata")
    unlabelled = frame["text_coverage"].eq("not_labelled_in_midterm")
    if frame.loc[unlabelled, list(PERIOD_TEXT_COLUMNS)].notna().any().any():
        raise ValueError(
            f"{view_name} replaces missing sentiment values for unlabelled rows"
        )


def main():
    print(f"Connecting to PostgreSQL database {DATABASE_NAME}...")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    datasets = {}
    with psycopg.connect(dbname=DATABASE_NAME) as conn:
        for name, (view_name, _, _, _, _) in OUTPUTS.items():
            datasets[name] = pd.read_sql_query(
                f"""
                    SELECT *
                    FROM {view_name}
                    ORDER BY crypto_asset, prediction_time_utc;
                """,
                conn,
            )

    for name, frame in datasets.items():
        validate_dataset(name, frame)

    temporary_files = {}
    try:
        for name, frame in datasets.items():
            _, output_file, _, _, _ = OUTPUTS[name]
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                suffix=".tmp",
                dir=OUTPUT_DIR,
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
            temporary_files[name] = temporary_path
            frame.to_csv(temporary_path, index=False)

        for name, temporary_path in temporary_files.items():
            output_file = OUTPUTS[name][1]
            os.replace(temporary_path, output_file)
    finally:
        for temporary_path in temporary_files.values():
            temporary_path.unlink(missing_ok=True)

    for name, frame in datasets.items():
        _, output_file, _, _, _ = OUTPUTS[name]
        print(
            f"{name.capitalize()} export: {len(frame)} rows, "
            f"{len(frame.columns)} columns -> {output_file}"
        )
        print(frame["crypto_asset"].value_counts().sort_index())


if __name__ == "__main__":
    main()
