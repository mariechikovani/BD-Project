"""
    python src/create_crypto_period_targets.py
"""
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
CLEAN_PATH = REPO_ROOT / "data" / "processed" / "crypto" / "crypto_daily_clean.csv"
OUT_DIR = REPO_ROOT / "data" / "processed" / "crypto"
PERIODS = {"weekly": (7, "2023-01-09"), "biweekly": (14, "2023-01-16")}
LAST_BOUNDARY = pd.Timestamp("2025-12-31", tz="UTC")
HOLDOUT_START = pd.Timestamp("2025-01-01", tz="UTC")


def boundaries(days, first):
    return pd.date_range(pd.Timestamp(first, tz="UTC"), LAST_BOUNDARY, freq=f"{days}D")


def period_label(t, end):
    if end <= HOLDOUT_START:
        return "development"
    if t >= HOLDOUT_START:
        return "holdout_2025"
    return "crosses_into_2025"


def build(candles, days, first):
    rows = []
    for asset, c in candles.groupby("asset"):
        close = c.set_index("period_end_utc")["close"]
        log_ret = np.log(close).diff()
        volume = c.set_index("period_end_utc")["volume_quote"]
        for t in boundaries(days, first):
            start, end = t - pd.Timedelta(days=days), t + pd.Timedelta(days=days)
            window = (close.index > start) & (close.index <= t)
            rows.append(dict(
                asset=asset,
                prediction_time_utc=t,
                period=period_label(t, end),
                n_candles=int(window.sum()),
                reference_price=close.get(t),
                past_return=close.get(t) / close.get(start) - 1 if start in close.index and t in close.index else np.nan,
                realized_volatility=log_ret[window].std(),
                volume_quote=volume[window].sum(),
                target_end_utc=end,
                future_price=close.get(end),
                target=close.get(end) / close.get(t) - 1 if end in close.index and t in close.index else np.nan,
            ))
    return pd.DataFrame(rows)


def check(df, days, name):
    keys = df[["asset", "prediction_time_utc"]]
    assert not keys.duplicated().any(), f"{name}: duplicate keys"
    assert (df.n_candles == days).all(), f"{name}: incomplete windows"
    assert df[["reference_price", "past_return", "target"]].notna().all().all(), f"{name}: missing values"
    assert (df.target_end_utc > df.prediction_time_utc).all(), f"{name}: target not in the future"


def main():
    candles = pd.read_csv(CLEAN_PATH)
    candles["period_end_utc"] = pd.to_datetime(candles["period_end_utc"], utc=True)
    candles = candles.sort_values(["asset", "period_end_utc"])
    for name, (days, first) in PERIODS.items():
        df = build(candles, days, first)
        check(df, days, name)
        path = OUT_DIR / f"crypto_{name}_targets.csv"
        df.to_csv(path, index=False, date_format="%Y-%m-%dT%H:%M:%SZ")
        counts = df.groupby(["asset", "period"]).size().unstack(fill_value=0)
        print(f"{path.relative_to(REPO_ROOT)}: {len(df)} rows")
        print(counts.to_string())


if __name__ == "__main__":
    main()
