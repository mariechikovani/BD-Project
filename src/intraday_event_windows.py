"""
    python src/intraday_event_windows.py

Intraday event study around texts with an exact publication time: SEC press releases and
speeches, Kraken blog posts, and Elon Musk and Donald Trump posts. Daily data cannot
separate the reaction to one post from the rest of the day, so this uses Binance spot
5-minute candles (data.binance.vision, verified against the published SHA-256).

For each event at time e the reaction starts at the open of the first 5-minute candle
that opens at or after e, so no price from before publication is counted as a reaction.
Windows: 5 minutes, 15 minutes, 1 hour, 4 hours and 24 hours after the event, and the
hour before it (a check for leaks or anticipation).

- abnormal_return (CAR): the window's log return minus the mean return over windows of the
  same length in the 30 days before the event (the normal drift).
- abnormal_abs_ratio: |return| divided by the median |return| over windows of the same
  length that started at the same time of day in the 30 days before. Above 1 means the
  price moved more than usual for that time of day.

- excess_abs_ratio: abs_ratio of the window minus abs_ratio of the hour before the event.
  Posts tend to appear on days that are already volatile (the pre-event hour is itself
  abnormal), so only a move larger than the one just before publication is counted as a
  reaction.
- signed_car: CAR multiplied by the post's tone (+1 positive, -1 negative; neutral posts are
  left out). Positive means the price moved in the direction of the tone; without the sign,
  positive and negative posts cancel out.

Samples: development (events in 2023-24, the main results) and holdout_2025, reported
separately and never used to choose settings. Events on 31 December 2024 are dropped
because their 24-hour window ends in 2025.

Timestamps: the 5- and 15-minute windows use only events whose timestamp has seconds.
Timestamps given only to the minute (mostly SEC items, often on :00 or :30) can be off by
several minutes, which is as long as the window itself.

Placebo: every event is moved to the same time of day on a random day at least 3 days
away (500 draws), giving the distribution of each statistic when nothing happened. Events
from the same source on the same calendar day move together by the same number of days,
so clusters of posts (many Kraken and SEC posts come within an hour of each other) stay
clusters and their overlapping windows are not counted as independent evidence.
Two-sided p-values compare the actual mean with that distribution ((k + 1) / (500 + 1), so
the smallest possible value is about 0.002); p_holm applies the
Holm correction across all development tests for each statistic.

Outputs data/processed/evaluation/final/event_windows_{events,summary}.csv and
charts/event_paths.png.
"""
import io
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
from collect_derivatives_data import fetch  # noqa: E402

import hashlib  # noqa: E402

RAW = REPO_ROOT / "data" / "raw" / "crypto_5m"
ITEMS = REPO_ROOT / "data" / "processed" / "text" / "sentiment-v2" / "sentiment_items.csv.gz"
OUT = REPO_ROOT / "data" / "processed" / "evaluation" / "final"
BASE = "https://data.binance.vision/data/spot/monthly/klines"
SYMBOLS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT"}
MONTHS = pd.period_range("2022-11", "2025-12", freq="M")
WINDOWS = {"pre_1h": -12, "5m": 1, "15m": 3, "1h": 12, "4h": 48, "24h": 288}
SOURCES = {"sec_press_releases": "SEC", "sec_speeches_statements": "SEC", "kraken_blog": "Kraken blog",
           "donald_trump": "Trump", "elon_musk": "Musk"}
N_PLACEBO = 500
LOOKBACK_DAYS = 30
SEED = 7
DEV_END = pd.Timestamp("2024-12-31", tz="UTC")       # last day dropped: 24h window ends in 2025
HOLDOUT_START = pd.Timestamp("2025-01-01", tz="UTC")
SHORT_WINDOWS = ["5m", "15m"]                        # need second-precision timestamps
POST = [w for w in WINDOWS if w != "pre_1h"]
TONE = {"positive": 1.0, "negative": -1.0, "neutral": np.nan}
STATS = ["car", "signed_car", "abs_ratio", "excess_abs_ratio"]


def download(job):
    symbol, month = job
    name = f"{symbol}-5m-{month}.zip"
    path = RAW / symbol / name
    if path.exists():
        return path
    rel = f"{symbol}/5m/{name}"
    expected = fetch(f"{BASE}/{rel}.CHECKSUM").decode().split()[0]
    data = fetch(f"{BASE}/{rel}")
    if hashlib.sha256(data).hexdigest() != expected:
        raise RuntimeError(f"checksum mismatch: {name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def load_candles(asset):
    symbol = SYMBOLS[asset]
    with ThreadPoolExecutor(8) as pool:
        paths = list(pool.map(download, [(symbol, m) for m in MONTHS]))
    frames = []
    for p in paths:
        with zipfile.ZipFile(p) as z:
            raw = z.read(z.namelist()[0])
        f = pd.read_csv(io.BytesIO(raw), header=None, usecols=[0, 1, 4])
        if not str(f.iloc[0, 0]).isdigit():
            f = f.iloc[1:]
        frames.append(f)
    c = pd.concat(frames).astype({0: "int64", 1: float, 4: float})
    unit = np.where(c[0] > 1e15, "us", "ms")  # Binance switched spot files to microseconds in 2025
    t = [pd.to_datetime(v, unit=u, utc=True) for v, u in zip(c[0], unit)]
    c = pd.DataFrame({"open_time": t, "open": c[1].values, "close": c[4].values})
    c = c.drop_duplicates("open_time").set_index("open_time").sort_index()
    full = pd.date_range(c.index[0], c.index[-1], freq="5min")
    return c.reindex(full).ffill()


def events():
    d = pd.read_csv(ITEMS, usecols=["doc_id", "asset", "sub_source", "published_at_utc", "score", "label"])
    d = d[d.sub_source.isin(SOURCES)].drop_duplicates("doc_id")
    d["event_time"] = pd.to_datetime(d.published_at_utc, utc=True, format="ISO8601")
    d["source"] = d.sub_source.map(SOURCES)
    d["second_precision"] = d.event_time.dt.second != 0
    d["tone"] = d.label.map(TONE)
    d["sample"] = np.where(d.event_time < DEV_END, "development",
                           np.where(d.event_time >= HOLDOUT_START, "holdout_2025", "dropped"))
    d = d[(d.event_time >= "2023-01-01") & (d.event_time < "2026-01-01") & (d["sample"] != "dropped")]
    return d.reset_index(drop=True)


def window_returns(log_open, log_close, start_idx, bars):
    """Log return from the open of bar start_idx over `bars` bars (negative: the bars before)."""
    n = len(log_open)
    if bars > 0:
        end = start_idx + bars - 1
        ok = end < n
        return np.where(ok, log_close[np.minimum(end, n - 1)] - log_open[start_idx], np.nan)
    begin = start_idx + bars
    ok = begin >= 0
    return np.where(ok, log_open[start_idx] - log_open[np.maximum(begin, 0)], np.nan)


def stats_for(candles, ev, times=None):
    """Window statistics for the events in ev, measured at `times` (default: their own times)."""
    times = ev.event_time if times is None else times
    idx = candles.index
    log_open, log_close = np.log(candles.open.values), np.log(candles.close.values)
    start = idx.searchsorted(pd.DatetimeIndex(times), side="left")
    start = np.minimum(start, len(idx) - 1)
    out = {}
    day = 288
    for name, bars in WINDOWS.items():
        r = window_returns(log_open, log_close, start, bars)
        hist = np.stack([window_returns(log_open, log_close, np.maximum(start - k * day, 0), bars)
                         for k in range(1, LOOKBACK_DAYS + 1)])
        out[f"ret_{name}"] = r
        out[f"car_{name}"] = r - np.nanmean(hist, axis=0)
        out[f"abs_ratio_{name}"] = np.abs(r) / np.nanmedian(np.abs(hist), axis=0)
    out = pd.DataFrame(out)
    tone = ev.tone.to_numpy()
    rough = ~ev.second_precision.to_numpy()
    for name in POST:
        out[f"signed_car_{name}"] = out[f"car_{name}"] * tone
        out[f"excess_abs_ratio_{name}"] = out[f"abs_ratio_{name}"] - out["abs_ratio_pre_1h"]
        if name in SHORT_WINDOWS:
            for stat in STATS:
                out.loc[rough, f"{stat}_{name}"] = np.nan
    return out


def placebo(candles, ev, rng):
    """Shift each same-day cluster of events by one random number of days per draw."""
    draws = []
    cluster = pd.factorize(ev.event_time.dt.floor("D"))[0]
    days = rng.choice(np.r_[-60:-2, 3:61], size=(N_PLACEBO, cluster.max() + 1))
    for k in range(N_PLACEBO):
        shifted = ev.event_time + pd.to_timedelta(days[k][cluster], unit="D")
        draws.append(stats_for(candles, ev, shifted).mean())
    return pd.DataFrame(draws)


def holm(p):
    p = np.asarray(p, float)
    ok = ~np.isnan(p)
    out = np.full_like(p, np.nan)
    q = p[ok]
    order = np.argsort(q)
    adj = np.maximum.accumulate((len(q) - np.arange(len(q))) * q[order])
    res = np.empty_like(q)
    res[order] = np.minimum(adj, 1)
    out[ok] = res
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    ev = events()
    rows, summary = [], []
    for asset in SYMBOLS:
        candles = load_candles(asset)
        relevant = ev[ev.asset.isin([asset, "crypto_general"]) | ev.source.isin(["SEC", "Trump", "Musk"])]
        relevant = relevant.drop_duplicates("doc_id").reset_index(drop=True)
        s = pd.concat([relevant, stats_for(candles, relevant)], axis=1)
        s["crypto_asset"] = asset
        rows.append(s)
        for (sample, source), g in s.groupby(["sample", "source"]):
            g = g.reset_index(drop=True)
            p = placebo(candles, g, rng)
            for name in WINDOWS:
                for stat in STATS:
                    col = f"{stat}_{name}"
                    if col not in g:
                        continue
                    actual = g[col].mean()
                    null = p[col].dropna()
                    centre = null.mean()
                    pval = (((np.abs(null - centre) >= abs(actual - centre)).sum() + 1) / (len(null) + 1)
                            if len(null) else np.nan)  # +1: a p-value is never 0 with 500 draws
                    summary.append(dict(sample=sample, crypto_asset=asset, source=source, window=name,
                                        statistic=stat, n_events=int(g[col].notna().sum()),
                                        n_clusters=int(g.event_time.dt.floor("D").nunique()),
                                        n_second_precision=int(g.second_precision.sum()),
                                        mean=actual, placebo_mean=centre,
                                        placebo_p05=null.quantile(0.05), placebo_p95=null.quantile(0.95),
                                        p_value=pval))
    ev_out = pd.concat(rows, ignore_index=True)
    sm = pd.DataFrame(summary)
    sm["p_holm"] = np.nan
    for stat, g in sm[sm["sample"] == "development"].groupby("statistic"):
        sm.loc[g.index, "p_holm"] = holm(g.p_value)
    num = sm.select_dtypes("number").columns
    sm[num] = sm[num].round(6)
    ev_out.to_csv(OUT / "event_windows_events.csv", index=False)
    sm.to_csv(OUT / "event_windows_summary.csv", index=False)
    chart(ev_out)
    show = sm[(sm["sample"] == "development") & sm.window.isin(["5m", "1h", "24h"])].pivot_table(
        index=["crypto_asset", "source", "statistic"], columns="window", values=["mean", "p_value"])
    pd.set_option("display.width", 200)
    print(show.round(4).to_string())
    print(f"\n{len(ev_out):,} event rows -> {(OUT / 'event_windows_events.csv').relative_to(REPO_ROOT)}")


def chart(ev_out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    order = ["pre_1h", "5m", "15m", "1h", "4h", "24h"]
    colors = {"SEC": "#2a78d6", "Kraken blog": "#8a8a8a", "Trump": "#eb6834", "Musk": "#1baf7a"}
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), constrained_layout=True, sharey=True)
    for ax, asset in zip(axes, SYMBOLS):
        sub = ev_out[(ev_out.crypto_asset == asset) & (ev_out["sample"] == "development")]
        for source, g in sub.groupby("source"):
            ax.plot(order, [g[f"abs_ratio_{w}"].median() for w in order], marker="o", label=f"{source} (n={len(g)})",
                    color=colors.get(source))
        ax.axhline(1, color="black", lw=0.8)
        ax.set_title(f"{asset}, 2023-24: median move vs usual for that time of day", fontsize=10)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("|return| / typical |return|")
    axes[0].legend(frameon=False, fontsize=8)
    (OUT / "charts").mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / "charts" / "event_paths.png", dpi=200)
    fig.savefig(OUT / "charts" / "event_paths.svg")


if __name__ == "__main__":
    main()
