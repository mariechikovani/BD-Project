"""
    python src/evaluate_periods.py
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.multitest import multipletests

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = DATA / "processed" / "evaluation"
TICKERS = ["aapl", "msft", "nvda", "spy"]
FREQS = ["daily", "weekly", "biweekly"]
HOLDOUT_START = pd.Timestamp("2025-01-01", tz="UTC")
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3de"
COLORS = {"daily": "#2a78d6", "weekly": "#eb6834", "biweekly": "#1baf7a"}


def load_daily():
    d = pd.read_csv(DATA / "integrated" / "integrated_daily_dataset.csv")
    d["t"] = pd.to_datetime(d["prediction_time_utc"], utc=True)
    d = d.sort_values(["crypto_asset", "t"])
    d["past_return"] = d.groupby("crypto_asset")["crypto_reference_price"].pct_change()
    out = pd.DataFrame({
        "freq": "daily", "asset": d["crypto_asset"], "t": d["t"], "target": d["target_1d"],
        "past_return": d["past_return"], "tone": d["target_text_net_tone"],
        "general_tone": d["general_text_net_tone"],
        "musk_posts": d["musk_n_explicit_crypto_posts"], "trump_posts": d["trump_n_explicit_crypto_posts"]})
    for tk in TICKERS:
        out[f"{tk}_return"] = d[f"{tk}_daily_return"].values
        out[f"{tk}_volatility"] = d[f"{tk}_volatility_20d"].values
    end = out["t"] + pd.Timedelta(days=1)
    out["period"] = np.where(end <= HOLDOUT_START, "development",
                             np.where(out["t"] >= HOLDOUT_START, "holdout_2025", "crosses_into_2025"))
    return out


def load_period(freq):
    c = pd.read_csv(DATA / "processed" / "crypto" / f"crypto_{freq}_targets.csv")
    e = pd.read_csv(DATA / "processed" / "financial" / f"equity_{freq}_features.csv")
    x = pd.read_csv(DATA / "processed" / "text" / "text-expansion-1.0" / "exports" / f"{freq}_text_features.csv")
    for df in (c, e, x):
        df["t"] = pd.to_datetime(df["prediction_time_utc"], utc=True)
    m = c.merge(e.drop(columns=["prediction_time_utc", "period"]), on="t", how="left")
    m = m.merge(x.rename(columns={"crypto_asset": "asset"}).drop(columns=["prediction_time_utc", "period"]),
                on=["asset", "t"], how="left")
    out = pd.DataFrame({
        "freq": freq, "asset": m["asset"], "t": m["t"], "period": m["period"], "target": m["target"],
        "past_return": m["past_return"], "tone": m["target_text_net_tone"],
        "general_tone": m["general_text_net_tone"],
        "musk_posts": m["musk_n_explicit_crypto_posts"], "trump_posts": m["trump_n_explicit_crypto_posts"]})
    for tk in TICKERS:
        out[f"{tk}_return"] = m[f"{tk}_return"]
        out[f"{tk}_volatility"] = m[f"{tk}_volatility"]
    return out


def spearman(x, y):
    ok = x.notna() & y.notna()
    n = int(ok.sum())
    if n < 10 or x[ok].nunique() < 2:
        return dict(n=n, rho=np.nan, p=np.nan, ci_low=np.nan, ci_high=np.nan)
    rho, p = stats.spearmanr(x[ok], y[ok])
    z, se = np.arctanh(rho), 1.06 / np.sqrt(n - 3)
    return dict(n=n, rho=rho, p=p, ci_low=np.tanh(z - 1.96 * se), ci_high=np.tanh(z + 1.96 * se))


def crypto_summary(all_rows):
    rows = []
    for (freq, period), g in all_rows.groupby(["freq", "period"]):
        wide = g.pivot_table(index="t", columns="asset", values="target")
        btc_eth = spearman(wide["BTC"], wide["ETH"])["rho"]
        for asset, a in g.groupby("asset"):
            persistence = spearman(a["past_return"], a["target"])
            rows.append(dict(freq=freq, period=period, asset=asset, n=len(a), mean_return=a["target"].mean(),
                             sd_return=a["target"].std(), share_up=(a["target"] > 0).mean(),
                             persistence_rho=persistence["rho"], persistence_p=persistence["p"],
                             btc_eth_rho=btc_eth))
    return pd.DataFrame(rows)


def effects(all_rows, features, periods):
    rows = []
    for (freq, period, asset), g in all_rows[all_rows["period"].isin(periods)].groupby(["freq", "period", "asset"]):
        for f in features:
            rows.append(dict(freq=freq, period=period, asset=asset, feature=f, **spearman(g[f], g["target"])))
    out = pd.DataFrame(rows)
    out["q_bh"] = np.nan
    for _, idx in out.groupby(["freq", "period"]).groups.items():
        ok = out.loc[idx, "p"].notna()
        if ok.any():
            out.loc[ok[ok].index, "q_bh"] = multipletests(out.loc[ok[ok].index, "p"], method="fdr_bh")[1]
    out["min_detectable_rho"] = 1.96 / np.sqrt(out["n"] - 1)
    return out


def social(all_rows):
    rows = []
    for freq, g in all_rows[all_rows["period"] == "development"].groupby("freq"):
        for asset, a in g.groupby("asset"):
            posts = (a["musk_posts"].fillna(0) + a["trump_posts"].fillna(0)) > 0
            with_posts, without = a.loc[posts, "target"], a.loc[~posts, "target"]
            p = stats.mannwhitneyu(with_posts, without).pvalue if len(with_posts) >= 3 else np.nan
            rows.append(dict(freq=freq, asset=asset, n_periods=len(a), n_with_crypto_posts=int(posts.sum()),
                             mean_return_with_posts=with_posts.mean(), mean_return_without=without.mean(), p=p))
    return pd.DataFrame(rows)


def equity_comovement():
    daily = pd.read_csv(DATA / "processed" / "financial" / "equity_features.csv")
    daily["t"] = pd.to_datetime(daily["available_at_utc"], utc=True)
    frames = {"daily": daily.pivot_table(index="t", columns="ticker", values="daily_return")}
    for freq in ("weekly", "biweekly"):
        e = pd.read_csv(DATA / "processed" / "financial" / f"equity_{freq}_features.csv")
        e["t"] = pd.to_datetime(e["prediction_time_utc"], utc=True)
        frames[freq] = e.set_index("t")[[f"{tk}_return" for tk in TICKERS]].rename(columns=lambda c: c[:-7].upper())
    rows = []
    for freq, w in frames.items():
        w = w[(w.index >= "2023-01-01") & (w.index < HOLDOUT_START)]
        for i, a in enumerate(sorted(w.columns)):
            for b in sorted(w.columns)[i + 1:]:
                rows.append(dict(freq=freq, pair=f"{a}-{b}", **spearman(w[a], w[b])))
    return pd.DataFrame(rows)


def style(ax):
    ax.set_facecolor(SURFACE)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=9, length=0)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.axvline(0, color=INK2, linewidth=1)


def dot_chart(table, row_labels, title, subtitle, path):
    assets = ["BTC", "ETH"]
    fig, axes = plt.subplots(1, 2, figsize=(10, 2.4 + 0.55 * len(row_labels)), sharey=True, facecolor=SURFACE)
    base = list(range(len(row_labels)))[::-1]
    for ax, asset in zip(axes, assets):
        style(ax)
        for k, freq in enumerate(FREQS):
            sub = table[(table["asset"] == asset) & (table["freq"] == freq)].set_index("feature").reindex(
                [r[0] for r in row_labels])
            y = [b + 0.22 - 0.22 * k for b in base]
            ax.hlines(y, sub["ci_low"], sub["ci_high"], color=COLORS[freq], linewidth=2)
            ax.plot(sub["rho"], y, "o", color=COLORS[freq], markersize=6.5, markeredgecolor=SURFACE,
                    markeredgewidth=2, label=freq.replace("biweekly", "bi-weekly"))
        ax.set_xlim(-0.6, 0.6)
        ax.set_title(asset, color=INK, fontsize=11, loc="left")
        ax.set_xlabel("Spearman correlation with the next period's return", color=INK2, fontsize=9)
    axes[0].set_yticks(base, [r[1] for r in row_labels], color=INK, fontsize=10)
    handles, names = axes[0].get_legend_handles_labels()
    fig.legend(handles, names, loc="upper right", bbox_to_anchor=(0.98, 0.97), frameon=False, ncol=3,
               fontsize=9.5, labelcolor=INK)
    fig.suptitle(title, x=0.02, ha="left", color=INK, fontsize=14, fontweight="bold")
    fig.text(0.02, 1 - 0.55 / (2.4 + 0.55 * len(row_labels)), subtitle, color=INK2, fontsize=9.5)
    fig.text(0.02, 0.02, "2023–24 development period, 95% intervals. Source: project data.", color=INK2, fontsize=8)
    fig.subplots_adjust(left=0.16, right=0.98, top=1 - 1.0 / (2.4 + 0.55 * len(row_labels)), bottom=0.75 / (2.4 + 0.55 * len(row_labels)), wspace=0.08)
    fig.savefig(path, dpi=200, facecolor=SURFACE)
    plt.close(fig)


def main():
    (OUT / "charts").mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.family"] = "Helvetica"
    all_rows = pd.concat([load_daily()] + [load_period(f) for f in ("weekly", "biweekly")], ignore_index=True)
    all_rows = all_rows[all_rows["period"] != "crosses_into_2025"]

    summary = crypto_summary(all_rows)
    equity = effects(all_rows, [f"{tk}_{v}" for tk in TICKERS for v in ("return", "volatility")],
                     ["development", "holdout_2025"])
    text = effects(all_rows, ["tone", "general_tone"], ["development"])
    posts = social(all_rows)
    comovement = equity_comovement()

    for name, df in {"crypto_summary": summary, "equity_effects": equity, "tone_effects": text,
                     "musk_trump_effects": posts, "equity_comovement": comovement}.items():
        df.round(4).to_csv(OUT / f"{name}.csv", index=False)

    dev = equity[equity["period"] == "development"]
    dot_chart(dev[dev["feature"].str.endswith("_return")],
              [(f"{tk}_return", tk.upper()) for tk in TICKERS],
              "Stock returns and the next crypto return",
              "Correlation between each stock's return over a period and BTC or ETH's return over the next period.",
              OUT / "charts" / "equity_return_effects.png")
    dot_chart(text, [("tone", "Coin news tone"), ("general_tone", "General crypto tone")],
              "News tone and the next crypto return",
              "Correlation between the net tone of the period's news and BTC or ETH's return over the next period.",
              OUT / "charts" / "tone_effects.png")

    print(summary.round(4).to_string(index=False))
    print(text.round(3).to_string(index=False))
    print(equity[equity["q_bh"] < 0.1].round(3).to_string(index=False))
    print(posts.round(4).to_string(index=False))
    print(comovement.round(3).sort_values(["freq", "rho"]).to_string(index=False))


if __name__ == "__main__":
    main()
