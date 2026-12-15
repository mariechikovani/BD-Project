"""
    python src/build_final_datasets.py

Builds the final daily, weekly and bi-weekly modelling datasets in one step, without
passing CSV ZIP handovers between databases or stacking SQL views:

    data/integrated/final_daily_dataset.csv     (and .parquet)
    data/integrated/final_weekly_dataset.csv    (and .parquet)
    data/integrated/final_biweekly_dataset.csv  (and .parquet)

One row per coin (BTC, ETH) and prediction boundary t (00:00 UTC; Mondays for the weekly
and bi-weekly data). Point-in-time joins use DuckDB's ASOF JOIN, so each row takes the
latest value that was already available at t:

- crypto targets: forward returns (Section 4.2) and the volatility / tail-move targets
  (src/create_volatility_targets.py), with rv_past and sigma_ref as inputs;
- equity: AAPL, MSFT, NVDA and SPY. Daily: the latest session with available_at_utc <= t
  (ASOF JOIN), plus its age in days. Weekly / bi-weekly: the period features from
  src/weekly_financial_features.py;
- text: sentiment v2 only. Every channel (news, official, Musk/Trump, Telegram, Reddit,
  general crypto) is scored by the same method, the average of FinBERT and Twitter-RoBERTa,
  so all tone columns are on one calibrated scale. The midterm labels (Phi-3.5-mini, the
  TF-IDF pilot classifier and VADER) are not used here;
- market context: Fear & Greed, Whale Alert transfers, Wikipedia page views and Binance
  perpetual futures (funding rate, open interest, long/short and taker ratios).

The period column comes from the targets: development (target ends by 1 January 2025),
crosses_into_2025 (excluded from both samples) or holdout_2025.
"""
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from text_pipeline import sentiment_v2_periods as sv2  # noqa: E402

DATA = REPO_ROOT / "data"
OUT = DATA / "integrated"
FREQS = {"daily": 1, "weekly": 7, "biweekly": 14}
TICKERS = ["aapl", "msft", "nvda", "spy"]
HOLDOUT_START = pd.Timestamp("2025-01-01", tz="UTC")


def to_utc(s):
    return pd.to_datetime(s, utc=True, format="ISO8601")


def return_targets(freq):
    if freq == "daily":
        d = pd.read_csv(DATA / "processed/crypto/crypto_targets.csv")
        d["prediction_time_utc"] = to_utc(d.prediction_time_utc)
        keep = ["asset", "prediction_time_utc", "reference_price",
                *[f"target_end_{h}d_utc" for h in (1, 7, 30)], *[f"target_{h}d" for h in (1, 7, 30)]]
        d = d[keep].rename(columns={"target_1d": "return_target", "target_end_1d_utc": "return_target_end_utc"})
        d = d.rename(columns={"target_7d": "return_target_7d", "target_30d": "return_target_30d"})
        for h in (7, 30):
            end = to_utc(d[f"target_end_{h}d_utc"])
            d[f"period_{h}d"] = np.where(end <= HOLDOUT_START, "development",
                                         np.where(d.prediction_time_utc >= HOLDOUT_START, "holdout_2025",
                                                  "crosses_into_2025"))
            d = d.drop(columns=f"target_end_{h}d_utc")
        return d
    d = pd.read_csv(DATA / f"processed/crypto/crypto_{freq}_targets.csv")
    d["prediction_time_utc"] = to_utc(d.prediction_time_utc)
    return d[["asset", "prediction_time_utc", "reference_price", "past_return", "target_end_utc", "target"]].rename(
        columns={"target": "return_target", "target_end_utc": "return_target_end_utc"})


def volatility_targets(freq):
    v = pd.read_csv(DATA / f"processed/crypto/crypto_{freq}_volatility_targets.csv")
    v["prediction_time_utc"] = to_utc(v.prediction_time_utc)
    return v.drop(columns=["horizon_days", "n_hours_past", "n_hours_future"])


def daily_equity(con, base):
    """ASOF JOIN: the latest equity session available at or before each boundary."""
    e = pd.read_csv(DATA / "processed/financial/equity_features.csv",
                    usecols=["ticker", "session_date", "adj_close", "daily_return", "volatility_20d",
                             "available_at_utc"])
    e["available_at_utc"] = to_utc(e.available_at_utc)
    times = pd.DataFrame({"prediction_time_utc": base.prediction_time_utc.drop_duplicates().sort_values()})
    con.register("times", times)
    out = times.set_index("prediction_time_utc")
    for tk in TICKERS:
        con.register("eq", e[e.ticker == tk.upper()].sort_values("available_at_utc"))
        j = con.execute("""
            SELECT t.prediction_time_utc, eq.session_date, eq.daily_return, eq.volatility_20d,
                   date_diff('day', CAST(eq.session_date AS DATE), CAST(t.prediction_time_utc AS DATE))
                       AS session_age_days
            FROM times t ASOF LEFT JOIN eq ON eq.available_at_utc <= t.prediction_time_utc
        """).df()
        j["prediction_time_utc"] = to_utc(j.prediction_time_utc)
        j = j.set_index("prediction_time_utc").rename(columns={
            "session_date": f"{tk}_session_date", "daily_return": f"{tk}_return",
            "volatility_20d": f"{tk}_volatility", "session_age_days": f"{tk}_session_age_days"})
        out = out.join(j)
    return out.reset_index()


def period_equity(freq):
    e = pd.read_csv(DATA / f"processed/financial/equity_{freq}_features.csv").drop(columns=["period"])
    e["prediction_time_utc"] = to_utc(e.prediction_time_utc)
    return e


def wikipedia(con, base, days):
    w = pd.read_csv(DATA / "processed/wikipedia/pageviews_daily.csv",
                    usecols=["crypto_asset", "page_views", "available_at_utc"])
    w["available_at_utc"] = to_utc(w.available_at_utc)
    con.register("wiki", w)
    con.register("b", base[["asset", "prediction_time_utc"]])
    j = con.execute(f"""
        SELECT b.asset, b.prediction_time_utc,
               SUM(w.page_views) AS wikipedia_page_views,
               COUNT(w.page_views) AS wikipedia_days
        FROM b LEFT JOIN wiki w
          ON w.crypto_asset = b.asset
         AND w.available_at_utc <= b.prediction_time_utc
         AND w.available_at_utc > b.prediction_time_utc - INTERVAL {days} DAY
        GROUP BY ALL
    """).df()
    j["prediction_time_utc"] = to_utc(j.prediction_time_utc)
    return j


def sentiment(freq, inputs):
    s = sv2.build(freq, *inputs).drop(columns=["period", "window_days"])
    s["prediction_time_utc"] = to_utc(s.prediction_time_utc)
    if freq == "daily":  # a one-day window holds a single Fear & Greed value
        s = s.drop(columns=["fear_greed_mean", "fear_greed_change"])
    return s.rename(columns={"crypto_asset": "asset"}).rename(
        columns=lambda c: c if c in ("asset", "prediction_time_utc") or c.startswith(("whale", "fear_greed"))
        else f"text_{c}")


def derivatives(freq):
    path = DATA / f"processed/derivatives/derivatives_{freq}_features.csv"
    if not path.exists():
        print(f"  note: {path.relative_to(REPO_ROOT)} not found, futures columns left out "
              "(run src/collect_derivatives_data.py and src/derivatives_features.py)")
        return None
    d = pd.read_csv(path).drop(columns=["window_days"]).rename(columns={"crypto_asset": "asset"})
    d["prediction_time_utc"] = to_utc(d.prediction_time_utc)
    return d.rename(columns=lambda c: c if c in ("asset", "prediction_time_utc") else f"futures_{c}")


def build(freq, inputs):
    days = FREQS[freq]
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    base = return_targets(freq).merge(volatility_targets(freq), on=["asset", "prediction_time_utc"], how="inner",
                                      validate="one_to_one")
    equity = daily_equity(con, base) if freq == "daily" else period_equity(freq)
    df = base.merge(equity, on="prediction_time_utc", how="left", validate="many_to_one")
    df = df.merge(sentiment(freq, inputs), on=["asset", "prediction_time_utc"], how="left", validate="one_to_one")
    df = df.merge(wikipedia(con, base, days), on=["asset", "prediction_time_utc"], how="left", validate="one_to_one")
    fut = derivatives(freq)
    if fut is not None:
        df = df.merge(fut, on=["asset", "prediction_time_utc"], how="left", validate="one_to_one")
    con.close()
    first = ["asset", "prediction_time_utc", "period"]
    df = df[first + [c for c in df.columns if c not in first]]
    return df.sort_values(["asset", "prediction_time_utc"]).reset_index(drop=True)


def check(df, freq, expected_rows):
    assert len(df) == expected_rows, f"{freq}: {len(df)} rows, expected {expected_rows}"
    assert not df[["asset", "prediction_time_utc"]].duplicated().any(), f"{freq}: duplicate keys"
    assert df[["return_target", "log_rv_future", "tail_move"]].notna().all().all(), f"{freq}: missing targets"
    if freq == "daily":
        for tk in TICKERS:
            avail = to_utc(df[f"{tk}_session_date"]) + pd.Timedelta(days=1)
            assert (avail <= df.prediction_time_utc).all(), f"{freq}: {tk} session after the boundary"
    tone = [c for c in df.columns if c.endswith("_mean_score")]
    assert df[tone].stack().between(-1, 1).all(), f"{freq}: tone outside [-1, 1]"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    inputs = sv2.load_inputs()
    expected = {"daily": 2192, "weekly": 312, "biweekly": 156}
    for freq in FREQS:
        df = build(freq, inputs)
        check(df, freq, expected[freq])
        csv_path = OUT / f"final_{freq}_dataset.csv"
        out = df.copy()
        for c in out.columns:
            if isinstance(out[c].dtype, pd.DatetimeTZDtype):
                out[c] = out[c].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        out.to_csv(csv_path, index=False)
        df.to_parquet(OUT / f"final_{freq}_dataset.parquet", index=False)
        counts = df.period.value_counts().to_dict()
        print(f"{freq}: {len(df):,} rows x {df.shape[1]} columns -> {csv_path.relative_to(REPO_ROOT)} {counts}")


if __name__ == "__main__":
    main()
