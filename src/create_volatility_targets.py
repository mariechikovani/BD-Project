"""
    python src/create_volatility_targets.py

Volatility and tail-risk targets for the daily, weekly and bi-weekly boundaries.

Return direction is close to unpredictable at every frequency (Section 5.4), so these
targets measure how much the price will move rather than which way:

- rv_future:          realised volatility over (t, t + H]: the square root of the sum of
                      squared hourly log returns (Binance spot 1h candles).
- log_rv_future:      log of rv_future (the usual modelling target, closer to normal).
- abs_return_z:       |log return over (t, t + H]| divided by the expected move,
                      sigma_ref = standard deviation of the daily log returns over the
                      90 days before t, times sqrt(H in days). Uses only data before t.
- tail_move:          1 if abs_return_z > 2 (a move larger than two expected moves).
- max_abs_hourly_return_future: the largest single-hour move in the window.

Inputs known at t are rv_past (the same measure over (t - H, t]) and sigma_ref.
H is 1 day (daily), 7 days (weekly) or 14 days (bi-weekly). Boundaries are the same as
for the return targets; rows are labelled development, crosses_into_2025 or holdout_2025
by where the target window ends.
"""
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
HOURLY = REPO_ROOT / "data" / "processed" / "text" / "sentiment-v2" / "hourly_prices.csv.gz"
CRYPTO = REPO_ROOT / "data" / "processed" / "crypto"
HOLDOUT_START = pd.Timestamp("2025-01-01", tz="UTC")
FREQS = {"daily": 1, "weekly": 7, "biweekly": 14}
SIGMA_DAYS = 90
TAIL_Z = 2.0
MAX_MISSING_HOURS = 2


def daily_grid():
    t = pd.date_range("2023-01-01", "2025-12-31", freq="D", tz="UTC")
    return pd.DataFrame([(a, x) for a in ["BTC", "ETH"] for x in t], columns=["asset", "prediction_time_utc"])


def period_grid(freq):
    g = pd.read_csv(CRYPTO / f"crypto_{freq}_targets.csv", usecols=["asset", "prediction_time_utc"])
    g["prediction_time_utc"] = pd.to_datetime(g.prediction_time_utc, utc=True)
    return g


def period_label(t, end):
    if end <= HOLDOUT_START:
        return "development"
    if t >= HOLDOUT_START:
        return "holdout_2025"
    return "crosses_into_2025"


def load_hourly():
    h = pd.read_csv(HOURLY, usecols=["asset", "hour_open_utc", "close"])
    h["hour_close_utc"] = pd.to_datetime(h.hour_open_utc, utc=True) + pd.Timedelta(hours=1)
    h = h.sort_values(["asset", "hour_close_utc"])
    h["log_ret"] = h.groupby("asset").close.transform(lambda c: np.log(c).diff())
    return h


def window_stats(r, end_times, hours):
    """Stats of hourly returns closing in (t - hours, t] for each t in end_times."""
    cum_sq = (r ** 2).cumsum()
    cum = r.cumsum()
    idx = r.index
    hi = idx.searchsorted(end_times, side="right") - 1
    lo = idx.searchsorted(end_times - pd.Timedelta(hours=hours), side="right") - 1
    valid = (hi >= 0) & (lo >= 0)
    n = np.where(valid, hi - lo, 0)
    sq = np.where(valid, cum_sq.values[np.maximum(hi, 0)] - cum_sq.values[np.maximum(lo, 0)], np.nan)
    ret = np.where(valid, cum.values[np.maximum(hi, 0)] - cum.values[np.maximum(lo, 0)], np.nan)
    rmax = np.array([r.values[l + 1:h + 1].__abs__().max() if v and h > l else np.nan
                     for l, h, v in zip(lo, hi, valid)])
    return n, np.sqrt(sq), ret, rmax


def build(freq, hourly):
    days = FREQS[freq]
    grid = daily_grid() if freq == "daily" else period_grid(freq)
    hours = 24 * days
    out = []
    for asset, g in grid.groupby("asset"):
        h = hourly[hourly.asset == asset].set_index("hour_close_utc")
        r = h.log_ret.dropna()
        t = pd.DatetimeIndex(g.prediction_time_utc)
        n_past, rv_past, _, _ = window_stats(r, t, hours)
        n_fut, rv_fut, ret_fut, rmax = window_stats(r, t + pd.Timedelta(hours=hours), hours)
        daily_close = h.close[h.index.hour == 0]
        daily_ret = np.log(daily_close).diff()
        sigma = daily_ret.rolling(f"{SIGMA_DAYS}D", closed="right").std()
        sigma_ref = sigma.reindex(t).values * np.sqrt(days)
        z = np.abs(ret_fut) / sigma_ref
        end = t + pd.Timedelta(days=days)
        out.append(pd.DataFrame(dict(
            asset=asset, prediction_time_utc=t, horizon_days=days,
            period=[period_label(a, b) for a, b in zip(t, end)],
            n_hours_past=n_past, rv_past=rv_past, sigma_ref=sigma_ref,
            target_end_utc=end, n_hours_future=n_fut, log_return_future=ret_fut,
            rv_future=rv_fut, log_rv_future=np.log(rv_fut), abs_return_z=z,
            tail_move=(z > TAIL_Z).astype(int), max_abs_hourly_return_future=rmax)))
    df = pd.concat(out, ignore_index=True)
    for c in ["prediction_time_utc", "target_end_utc"]:
        df[c] = df[c].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return df


def check(df, freq):
    hours = 24 * FREQS[freq]
    assert not df[["asset", "prediction_time_utc"]].duplicated().any(), f"{freq}: duplicate keys"
    # Binance halted spot trading for about two hours on 24 March 2023, so one hourly candle
    # is missing; the next return spans the gap, so the window is still fully covered.
    assert (df.n_hours_future >= hours - MAX_MISSING_HOURS).all(), f"{freq}: incomplete future windows"
    assert (df.n_hours_past >= hours - MAX_MISSING_HOURS).all(), f"{freq}: incomplete past windows"
    assert df[["rv_past", "rv_future", "sigma_ref", "abs_return_z"]].notna().all().all(), f"{freq}: missing values"
    assert (df.rv_future > 0).all(), f"{freq}: zero volatility"


def main():
    hourly = load_hourly()
    for freq in FREQS:
        df = build(freq, hourly)
        check(df, freq)
        path = CRYPTO / f"crypto_{freq}_volatility_targets.csv"
        df.to_csv(path, index=False)
        dev = df[df.period == "development"]
        print(f"{freq}: {len(df):,} rows -> {path.relative_to(REPO_ROOT)}; development "
              f"{len(dev) // 2} per asset, tail-move share {dev.tail_move.mean():.1%}, "
              f"mean rv_future {dev.groupby('asset').rv_future.mean().round(4).to_dict()}")


if __name__ == "__main__":
    main()
