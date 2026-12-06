"""
    python src/weekly_financial_features.py
"""
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
INPUT_PATH = PROJECT_ROOT / "data" / "processed" / "financial" / "equity_features.csv"
OUT_DIR = PROJECT_ROOT / "data" / "processed" / "financial"
PERIODS = {"weekly": (7, "2023-01-09"), "biweekly": (14, "2023-01-16")}
LAST_BOUNDARY = pd.Timestamp("2025-12-31", tz="UTC")
HOLDOUT_START = pd.Timestamp("2025-01-01", tz="UTC")


def boundaries(days, first):
    return pd.date_range(pd.Timestamp(first, tz="UTC"), LAST_BOUNDARY, freq=f"{days}D")


def latest_close(sessions, t):
    known = sessions[sessions["available_at_utc"] <= t]
    if known.empty:
        return np.nan, None
    last = known.iloc[-1]
    return last["adj_close"], last["session_date"]


def build(equity, days, first):
    rows = []
    for t in boundaries(days, first):
        start = t - pd.Timedelta(days=days)
        row = dict(prediction_time_utc=t, period="development" if t < HOLDOUT_START else "holdout_2025")
        for ticker, sessions in equity.groupby("ticker"):
            price_now, session_now = latest_close(sessions, t)
            price_before, _ = latest_close(sessions, start)
            window = sessions[(sessions["available_at_utc"] > start) & (sessions["available_at_utc"] <= t)]
            prefix = ticker.lower()
            row[f"{prefix}_session_date"] = session_now
            row[f"{prefix}_return"] = price_now / price_before - 1
            row[f"{prefix}_volatility"] = window["daily_return"].std() if len(window) >= 2 else np.nan
            row[f"{prefix}_n_sessions"] = len(window)
        rows.append(row)
    return pd.DataFrame(rows)


def check(df, name):
    assert not df["prediction_time_utc"].duplicated().any(), f"{name}: duplicate boundaries"
    returns = [c for c in df.columns if c.endswith("_return")]
    assert df[returns].notna().all().all(), f"{name}: missing returns"
    for c in [c for c in df.columns if c.endswith("_session_date")]:
        assert (pd.to_datetime(df[c]).dt.tz_localize("UTC") < df["prediction_time_utc"]).all(), f"{name}: look-ahead in {c}"


def main():
    equity = pd.read_csv(INPUT_PATH)
    equity["available_at_utc"] = pd.to_datetime(equity["available_at_utc"], utc=True)
    equity = equity.sort_values(["ticker", "available_at_utc"])
    for name, (days, first) in PERIODS.items():
        df = build(equity, days, first)
        check(df, name)
        path = OUT_DIR / f"equity_{name}_features.csv"
        df.to_csv(path, index=False, date_format="%Y-%m-%dT%H:%M:%SZ")
        sessions = df[[c for c in df.columns if c.endswith("_n_sessions")]]
        print(f"{path.relative_to(PROJECT_ROOT)}: {len(df)} rows, {df.shape[1]} columns")
        print(df.groupby("period").size().to_string())
        print("sessions per period (min, max):", int(sessions.min().min()), int(sessions.max().max()))


if __name__ == "__main__":
    main()
