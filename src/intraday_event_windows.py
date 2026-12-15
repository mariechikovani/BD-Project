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

Placebo: every event is moved to the same time of day on a random day at least 3 days
away (500 draws), giving the distribution of each statistic when nothing happened.
Two-sided p-values compare the actual mean with that distribution.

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
    return d[(d.event_time >= "2023-01-01") & (d.event_time < "2026-01-01")].reset_index(drop=True)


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


def stats_for(candles, times):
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
    return pd.DataFrame(out)


def placebo(candles, ev, rng):
    draws = []
    days = rng.choice(np.r_[-60:-2, 3:61], size=(N_PLACEBO, len(ev)))
    for k in range(N_PLACEBO):
        shifted = ev.event_time + pd.to_timedelta(days[k], unit="D")
        s = stats_for(candles, shifted)
        draws.append(s.mean())
    return pd.DataFrame(draws)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    ev = events()
    rows, summary = [], []
    for asset in SYMBOLS:
        candles = load_candles(asset)
        relevant = ev[ev.asset.isin([asset, "crypto_general"]) | ev.source.isin(["SEC", "Trump", "Musk"])]
        relevant = relevant.drop_duplicates("doc_id").reset_index(drop=True)
        s = pd.concat([relevant, stats_for(candles, relevant.event_time)], axis=1)
        s["crypto_asset"] = asset
        rows.append(s)
        for source, g in s.groupby("source"):
            p = placebo(candles, g, rng)
            for name in WINDOWS:
                for stat in ("car", "abs_ratio"):
                    col = f"{stat}_{name}"
                    actual = g[col].mean()
                    null = p[col].dropna()
                    centre = null.mean()
                    pval = (np.abs(null - centre) >= abs(actual - centre)).mean() if len(null) else np.nan
                    summary.append(dict(crypto_asset=asset, source=source, window=name, statistic=stat,
                                        n_events=int(g[col].notna().sum()),
                                        n_second_precision=int(g.second_precision.sum()),
                                        mean=actual, placebo_mean=centre,
                                        placebo_p05=null.quantile(0.05), placebo_p95=null.quantile(0.95),
                                        p_value=pval))
    ev_out = pd.concat(rows, ignore_index=True)
    sm = pd.DataFrame(summary)
    num = sm.select_dtypes("number").columns
    sm[num] = sm[num].round(6)
    ev_out.to_csv(OUT / "event_windows_events.csv", index=False)
    sm.to_csv(OUT / "event_windows_summary.csv", index=False)
    chart(ev_out)
    show = sm[sm.window.isin(["5m", "1h", "24h"])].pivot_table(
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
        sub = ev_out[ev_out.crypto_asset == asset]
        for source, g in sub.groupby("source"):
            ax.plot(order, [g[f"abs_ratio_{w}"].median() for w in order], marker="o", label=f"{source} (n={len(g)})",
                    color=colors.get(source))
        ax.axhline(1, color="black", lw=0.8)
        ax.set_title(f"{asset}: median move vs usual for that time of day", fontsize=10)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("|return| / typical |return|")
    axes[0].legend(frameon=False, fontsize=8)
    (OUT / "charts").mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / "charts" / "event_paths.png", dpi=200)
    fig.savefig(OUT / "charts" / "event_paths.svg")


if __name__ == "__main__":
    main()
