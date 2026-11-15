"""Build the hourly analysis panel: one row per asset-hour.

Timing (no look-ahead):
  * A news item published at time t is assigned to the first full hour that starts AFTER t
    (event hour e = floor(t) + 1h). Everything known at e is "past"; everything from e on is "future".
  * Forward outcomes over h hours start at e:
        ret_h   = log close(e+h-1) - log open(e)                 (log return, in %)
        logrv_h = log sqrt(sum of squared 1-minute log returns in [e, e+h)))
        logvol_h= log(sum of base-asset volume in [e, e+h))
  * Controls (all known at e): past returns over 1/4/24h, past 24h realised vol and volume,
    hour-of-day and day-of-week dummies, latest S&P 500 ETF return (Avisa) and a US-market-open flag.

2025 is hidden unless period="holdout" is requested (see guard_period).
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from . import config as C

LABEL_MAP = {  # text labels -> +1/0/-1
   "positive": 1, "pos": 1, "bullish": 1, "1": 1, "+1": 1,
             "neutral": 0, "neu": 0, "0": 0, "none": 0,
             "negative": -1, "neg": -1, "bearish": -1, "-1": -1}


# ---------------------------------------------------------------- guards
def guard_period(period: str) -> tuple[str, str]:
    if period == "train":
        return C.TRAIN_START, C.TRAIN_END
    if period == "holdout":
        from .p4_holdout import assert_frozen
        assert_frozen()
        return C.HOLDOUT_START, C.HOLDOUT_END
    raise ValueError("period must be 'train' or 'holdout'")


def _read(path):
    for p in [path, path.with_suffix(".csv")]:
        if p.exists():
            return pd.read_parquet(p) if p.suffix == ".parquet" else pd.read_csv(p)
    raise FileNotFoundError(f"{path} (or .csv) not found")


# ---------------------------------------------------------------- sentiment
def to_score(s: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(s):
        return np.sign(s).astype(float)
    out = s.astype(str).str.strip().str.lower().map(LABEL_MAP)
    unknown = s[out.isna() & s.notna()].unique()[:5]
    if len(unknown):
        warnings.warn(f"unrecognised sentiment labels treated as missing: {unknown}")
    return out.astype(float)


def map_target(t: pd.Series) -> pd.Series:
    t = t.astype(str).str.lower()
    btc = t.str.contains("btc|bitcoin")
    eth = t.str.contains("eth")
    return np.select([btc & ~eth, eth & ~btc], ["BTC", "ETH"], "both")


def load_sentiment(score: str | None = None) -> pd.DataFrame:
    """One row per item and asset. Columns: timestamp, event_hour, asset, source_type, score
    (+ every score in SCORE_COLS as s_<name>). 2025 items are dropped unless the method is frozen."""
    raw = _read(C.SENTIMENT_FILE)
    missing = [v for v in list(C.SENT_COLS.values()) + list(C.SCORE_COLS.values()) if v not in raw]
    if missing:
        raise KeyError(f"sentiment file lacks columns {missing}; edit SENT_COLS / SCORE_COLS in config.py")
    df = pd.DataFrame({"timestamp": pd.to_datetime(raw[C.SENT_COLS["timestamp"]], utc=True, format="ISO8601")})
    pc = raw[C.SENT_COLS["price_commentary"]].astype(str).str.lower().eq("true")
    df["source_type"] = np.where(pc, "price_commentary",
                                 raw[C.SENT_COLS["source_group"]].astype(str).str.strip().str.lower())
    df["asset"] = map_target(raw[C.SENT_COLS["asset"]])
    for name, col in C.SCORE_COLS.items():
        df[f"s_{name}"] = raw[col].astype(float) if pd.api.types.is_numeric_dtype(raw[col]) else to_score(raw[col])
    df["score"] = df[f"s_{score or C.PRIMARY_SCORE}"]
    df["event_hour"] = df["timestamp"].dt.floor("h") + pd.Timedelta(hours=1)
    if not _holdout_open():
        df = df[df["event_hour"] < pd.Timestamp(C.TRAIN_END, tz="UTC")]
    # source types too small to test on their own are kept only in "all"
    dev = df[df["event_hour"] < pd.Timestamp(C.TRAIN_END, tz="UTC")]
    small = dev["source_type"].value_counts()
    small = set(small[small < C.MIN_SOURCE_ITEMS].index) | (set(df.source_type) - set(dev.source_type))
    df.loc[df.source_type.isin(small), "source_type"] = "_other"
    both = df[df.asset == "both"]
    df = pd.concat([df[df.asset != "both"], both.assign(asset="BTC"), both.assign(asset="ETH")])
    return df.reset_index(drop=True)


def _holdout_open() -> bool:
    try:
        from .p4_holdout import assert_frozen
        assert_frozen()
        return True
    except PermissionError:
        return False


def news_features(items: pd.DataFrame, score_col: str = "score") -> pd.DataFrame:
    """Aggregate items to asset x event_hour. For each source type s (and "all"):
       n_s    number of items
       a_s    news activity = log(1 + n_s)     (Reddit posts arrive almost every hour, so a
                                                yes/no news dummy would barely vary)
       sent_s mean sentiment of the items (0 when there are none)."""
    g = items.groupby(["asset", "event_hour"])
    out = pd.DataFrame({"n_all": g.size(), "sent_all": g[score_col].mean()})
    for s, sub in items[items.source_type != "_other"].groupby("source_type"):
        gs = sub.groupby(["asset", "event_hour"])
        out[f"n_{s}"] = gs.size()
        out[f"sent_{s}"] = gs[score_col].mean()
    out = out.fillna(0.0)
    for c in [c for c in out if c.startswith("n_")]:
        out["a_" + c[2:]] = np.log1p(out[c])
    return out.rename_axis(["asset", "timestamp"]).reset_index()


def source_types(panel: pd.DataFrame) -> list[str]:
    return sorted(c[2:] for c in panel if c.startswith("n_") and c != "n_all")


# ---------------------------------------------------------------- market
def load_candles(asset: str) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    h = pd.read_parquet(C.CANDLE_DIR / f"{asset}_1h.parquet")
    m_path = C.CANDLE_DIR / f"{asset}_1m.parquet"
    m = pd.read_parquet(m_path, columns=["timestamp", "close"]) if m_path.exists() else None
    return h, m


def hourly_rv(h: pd.DataFrame, m: pd.DataFrame | None) -> pd.Series:
    """Sum of squared 1-minute log returns per hour (in %^2). Falls back to the hourly
    Parkinson range estimator if 1-minute candles are absent."""
    if m is not None:
        m = m.set_index("timestamp")["close"]
        r = 100 * np.log(m).diff()
        return (r ** 2).resample("1h").sum(min_count=30)
    warnings.warn("no 1-minute candles: realised vol uses the Parkinson high-low estimator")
    hl = 100 * np.log(h["high"] / h["low"])
    return pd.Series((hl ** 2 / (4 * np.log(2))).values, index=h["timestamp"])


def market_features(asset: str) -> pd.DataFrame:
    h, m = load_candles(asset)
    idx = pd.date_range(C.TRAIN_START, C.HOLDOUT_END, freq="1h", tz="UTC", inclusive="left")
    h = h.set_index("timestamp").reindex(idx)
    rv2 = hourly_rv(h.reset_index(names="timestamp"), m).reindex(idx)
    lo, lc, vol = np.log(h["open"]), np.log(h["close"]), h["volume"]
    f = pd.DataFrame(index=idx)
    f["ret_1h_bar"] = 100 * (lc - lo)
    for k in C.HORIZONS:
        f[f"ret_{k}"] = 100 * (lc.shift(-(k - 1)) - lo)
        f[f"logrv_{k}"] = 0.5 * np.log(rv2[::-1].rolling(k, min_periods=k).sum()[::-1])
        f[f"logvol_{k}"] = np.log(vol[::-1].rolling(k, min_periods=k).sum()[::-1])
    for k in C.PAST_RET_LAGS:
        f[f"past_ret_{k}"] = 100 * (lo - lo.shift(k))
    f["past_logrv_24"] = 0.5 * np.log(rv2.shift(1).rolling(24, min_periods=20).sum())
    f["past_logvol_24"] = np.log(vol.shift(1).rolling(24, min_periods=20).sum())
    f["hour"] = f.index.hour
    f["dow"] = f.index.dayofweek
    f.replace([np.inf, -np.inf], np.nan, inplace=True)
    return f.rename_axis("timestamp").reset_index().assign(asset=asset)


def load_equity() -> pd.DataFrame | None:
    try:
        e = _read(C.EQUITY_FILE)
    except FileNotFoundError:
        warnings.warn("equity control not found: running WITHOUT the S&P 500 control")
        return None
    out = pd.DataFrame({"timestamp": pd.to_datetime(e[C.EQUITY_COLS["timestamp"]], utc=True).dt.floor("h"),
                        "spy_ret": e[C.EQUITY_COLS["ret"]].astype(float)})
    if C.EQUITY_COLS["us_open"] in e:
        out["us_open"] = e[C.EQUITY_COLS["us_open"]].astype(float)
    else:
        t = out["timestamp"].dt.tz_convert("America/New_York")
        mins = t.dt.hour * 60 + t.dt.minute
        out["us_open"] = ((t.dt.dayofweek < 5) & (mins >= 570) & (mins < 960)).astype(float)
    return out.drop_duplicates("timestamp", keep="last")


# ---------------------------------------------------------------- panel
def build_panel(period: str = "train", score_col: str = "score",
                items: pd.DataFrame | None = None) -> pd.DataFrame:
    start, end = guard_period(period)
    items = load_sentiment() if items is None else items
    mk = pd.concat([market_features(a) for a in C.SYMBOLS])
    eq = load_equity()
    if eq is not None:
        mk = mk.merge(eq, on="timestamp", how="left")
        mk[["spy_ret", "us_open"]] = mk[["spy_ret", "us_open"]].ffill().fillna(0.0)
    nf = news_features(items, score_col)
    p = mk.merge(nf, on=["asset", "timestamp"], how="left")
    news_cols = [c for c in nf if c.startswith(("n_", "a_", "sent_"))]
    p[news_cols] = p[news_cols].fillna(0.0)
    # no forward window may reach into a period we are not analysing (2023-24 must not see 2025)
    end_ts = pd.Timestamp(end, tz="UTC")
    for h in C.HORIZONS:
        late = p["timestamp"] + pd.Timedelta(hours=h) > end_ts
        p.loc[late, [f"{o}_{h}" for o in C.OUTCOMES]] = np.nan
    t = p["timestamp"]
    return p[(t >= pd.Timestamp(start, tz="UTC")) & (t < pd.Timestamp(end, tz="UTC"))].reset_index(drop=True)


def control_columns(p: pd.DataFrame, outcome: str) -> list[str]:
    cols = [f"past_ret_{k}" for k in C.PAST_RET_LAGS] + ["past_logrv_24", "past_logvol_24"]
    cols += [c for c in ["spy_ret", "us_open"] if c in p]
    return cols


def design(p: pd.DataFrame, outcome: str, h: int, news_cols: list[str]):
    """Return y, X (numpy) and column names for one regression. Hour-of-day and day-of-week
    enter as dummies. Rows with missing data are dropped."""
    y = f"{outcome}_{h}"
    ctrl = control_columns(p, outcome)
    d = p[[y] + news_cols + ctrl + ["hour", "dow", "timestamp"]].dropna()
    dums = pd.get_dummies(d["hour"].astype(int), prefix="h", drop_first=True, dtype=float)
    dums = dums.join(pd.get_dummies(d["dow"].astype(int), prefix="dow", drop_first=True, dtype=float))
    X = pd.concat([pd.Series(1.0, index=d.index, name="const"), d[news_cols + ctrl], dums], axis=1)
    return d[y].to_numpy(float), X, d
