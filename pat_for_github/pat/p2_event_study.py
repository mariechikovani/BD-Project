"""P2: event study and Granger tests on the 2023-2024 development sample.

1. Regressions, per asset x outcome x horizon (1, 4, 24 h):
       outcome_{e..e+h} = a + b*news_dummy + c*sentiment + controls + hour/day dummies + error
   with Newey-West (HAC) standard errors, lag = horizon (forward windows overlap).
   Run once with all sources pooled ("all") and once with each source type's own
   dummy and sentiment in the same regression ("by source").
   Do-nothing baseline: the same model without any news terms. We report the extra R^2 and
   a HAC Wald test of all news terms = 0. For returns we also compare against a zero forecast.
2. Event-time figure: average abnormal return / volume / volatility from -24h to +24h around
   positive and negative news hours.
3. Granger tests in both directions (net sentiment <-> returns, news count <-> volatility),
   lag length chosen by AIC up to 24h, per asset and per source type.

Run:  python -m pat.p2_event_study
"""
from __future__ import annotations

import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.tsa.api import VAR
from statsmodels.tsa.stattools import adfuller

from . import config as C
from .panel import build_panel, design, source_types

warnings.filterwarnings("ignore", category=FutureWarning)


# ---------------------------------------------------------------- regressions
def news_terms(p, source: str) -> list[str]:
    if source == "all":
        return ["a_all", "sent_all"]
    if source == "by_source":
        return [f"{k}_{s}" for s in source_types(p) for k in ("a", "sent")]
    return [f"a_{source}", f"sent_{source}"]


def fit(p, outcome, h, terms):
    y, X, d = design(p, outcome, h, terms)
    keep = [c for c in X.columns if c == "const" or X[c].std() > 0]   # drop constant columns
    X = X[keep]
    terms = [t for t in terms if t in keep]
    full = sm.OLS(y, X).fit(cov_type="HAC", cov_kwds={"maxlags": max(h, 1)})
    base = sm.OLS(y, X.drop(columns=terms)).fit()
    wald = full.wald_test(np.eye(len(X.columns))[[X.columns.get_loc(t) for t in terms]], scalar=True)
    return full, base, wald, terms, y, d


def regression_table(p) -> pd.DataFrame:
    rows = []
    for asset, pa in p.groupby("asset"):
        for outcome in C.OUTCOMES:
            for h in C.HORIZONS:
                for source in ["all", "by_source"]:
                    full, base, wald, terms, y, d = fit(pa, outcome, h, news_terms(pa, source))
                    extra = {"n_obs": int(full.nobs), "r2_full": full.rsquared, "r2_baseline": base.rsquared,
                             "extra_r2": full.rsquared - base.rsquared,
                             "wald_news_p": float(wald.pvalue)}
                    if outcome == "ret":    # do-nothing = predict 0 return
                        extra["mse_zero"] = float(np.mean(y ** 2))
                        extra["mse_model"] = float(np.mean(full.resid ** 2))
                    for t in terms:
                        rows.append({"asset": asset, "outcome": outcome, "horizon": h, "spec": source,
                                     "term": t, "source": t.split("_", 1)[1],
                                     "kind": "news activity" if t.startswith("a_") else "sentiment",
                                     "coef": full.params[t], "se": full.bse[t], "t": full.tvalues[t],
                                     "p": full.pvalues[t],
                                     "n_news_hours": int((d[f"a_{t.split('_', 1)[1]}"] > 0).sum())} | extra)
    out = pd.DataFrame(rows)
    out["sig_5pct"] = out["p"] < C.ALPHA
    return out


def hit_rate_table(p) -> pd.DataFrame:
    """Direction check against a do-nothing rule: does sign(sentiment) predict sign(return)
    better than always guessing the more common direction?"""
    rows = []
    for asset, pa in p.groupby("asset"):
        for h in C.HORIZONS:
            d = pa[(pa.n_all > 0) & (pa.sent_all != 0) & pa[f"ret_{h}"].notna()]
            up = (d[f"ret_{h}"] > 0)
            hit = (np.sign(d.sent_all) == np.sign(d[f"ret_{h}"])).mean()
            rows.append({"asset": asset, "horizon": h, "n": len(d), "hit_rate_sentiment": hit,
                         "hit_rate_always_majority": max(up.mean(), 1 - up.mean())})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- event-time figure
def event_paths(p, source="all", W=C.EVENT_WINDOW) -> pd.DataFrame:
    """Average market path around the most positive and most negative news hours.
    News arrives almost every hour, so "events" are the top / bottom 10% of hours by mean
    sentiment of this source (among hours with at least one item), per asset."""
    rows = []
    for asset, pa in p.groupby("asset"):
        pa = pa.sort_values("timestamp").reset_index(drop=True)
        ar = pa["ret_1h_bar"] - pa["ret_1h_bar"].mean()           # do-nothing: average hour
        av = pa["logvol_1"] - pa.groupby("hour")["logvol_1"].transform("mean")
        arv = pa["logrv_1"] - pa.groupby("hour")["logrv_1"].transform("mean")
        has = pa[f"n_{source}"] > 0
        lo, hi = pa.loc[has, f"sent_{source}"].quantile([0.1, 0.9])
        groups = [("most positive 10%", has & (pa[f"sent_{source}"] >= hi)),
                  ("most negative 10%", has & (pa[f"sent_{source}"] <= lo))]
        for grp, mask in groups:
            ev = np.flatnonzero(mask.to_numpy())
            ev = ev[(ev >= W) & (ev < len(pa) - W)]
            for k in range(-W, W + 1):
                for name, ser in [("ret", ar), ("logvol", av), ("logrv", arv)]:
                    v = ser.to_numpy()[ev + k]
                    v = v[~np.isnan(v)]
                    rows.append({"asset": asset, "source": source, "group": grp, "k": k, "series": name,
                                 "n": len(v), "mean": v.mean() if len(v) else np.nan,
                                 "se": v.std(ddof=1) / np.sqrt(len(v)) if len(v) > 1 else np.nan})
    df = pd.DataFrame(rows)
    r = df.series == "ret"
    df.loc[r, "cum"] = df[r].groupby(["asset", "group"])["mean"].cumsum()
    return df


def plot_event_paths(ep: pd.DataFrame):
    C.FIG_DIR.mkdir(parents=True, exist_ok=True)
    colors = {"most positive 10%": "#2a9d8f", "most negative 10%": "#e76f51"}
    titles = {"ret": "Cumulative abnormal return (%)", "logvol": "Abnormal log volume",
              "logrv": "Abnormal log realised volatility"}
    for (asset, source), ea in ep.groupby(["asset", "source"]):
        fig, axes = plt.subplots(1, 3, figsize=(15, 4))
        for ax, series in zip(axes, ["ret", "logvol", "logrv"]):
            for g, eg in ea[ea.series == series].groupby("group"):
                y = eg["cum"] if series == "ret" else eg["mean"]
                ax.plot(eg.k, y, color=colors[g], label=f"{g} of hours (n={int(eg.n.max())})")
                if series != "ret":
                    ax.fill_between(eg.k, y - 1.96 * eg.se, y + 1.96 * eg.se, color=colors[g], alpha=0.15)
            ax.axvline(0, color="k", lw=0.8, ls="--")
            ax.axhline(0, color="k", lw=0.5)
            ax.set_title(titles[series])
            ax.set_xlabel("hours relative to first full hour after the news")
        axes[0].legend(frameon=False, fontsize=8)
        fig.suptitle(f"{asset}, {source.replace('_', ' ')} sentiment: market around the most positive and "
                     f"most negative hours, 2023-2024 (relates to, not causes)")
        fig.tight_layout()
        fig.savefig(C.FIG_DIR / f"event_paths_{asset}_{source}.png", dpi=160)
        plt.close(fig)


# ---------------------------------------------------------------- Granger
def granger_pair(df, x, y, maxlag=C.GRANGER_MAX_LAG):
    d = df[[x, y]].dropna()
    d = d.loc[:, d.std() > 0]
    if d.shape[1] < 2 or len(d) < 10 * maxlag:
        return None
    model = VAR(d)
    lag = max(1, model.select_order(maxlag).aic)
    res = model.fit(lag)
    out = []
    for cause, effect in [(x, y), (y, x)]:
        t = res.test_causality(effect, [cause], kind="f")
        out.append({"cause": cause, "effect": effect, "lag_aic": lag, "F": t.test_statistic,
                    "p": t.pvalue, "n": int(res.nobs)})
    return out


def granger_table(p) -> pd.DataFrame:
    rows = []
    for asset, pa in p.groupby("asset"):
        pa = pa.sort_values("timestamp").set_index("timestamp")
        # re-index news to the hour it was PUBLISHED (event hour - 1) so lag 1 = news in the previous hour
        pub = pd.DataFrame(index=pa.index)
        pub["ret"] = pa["ret_1h_bar"]
        pub["logrv"] = pa["logrv_1"]
        for s in ["all"] + source_types(pa):
            pub[f"net_sent_{s}"] = (pa[f"n_{s}"] * pa[f"sent_{s}"]).shift(-1)
            pub[f"news_count_{s}"] = pa[f"n_{s}"].shift(-1)
        for s in ["all"] + source_types(pa):
            for x, y in [(f"net_sent_{s}", "ret"), (f"news_count_{s}", "logrv")]:
                r = granger_pair(pub, x, y)
                for row in r or []:
                    rows.append({"asset": asset, "source": s} | row)
        for c in ["ret", "logrv", "net_sent_all", "news_count_all"]:
            s = pub[c].dropna()
            if s.std() > 0:
                rows.append({"asset": asset, "source": "ADF", "cause": c, "effect": "unit root?",
                             "p": adfuller(s, maxlag=24, autolag=None)[1]})
    out = pd.DataFrame(rows)
    out["sig_5pct"] = out["p"] < C.ALPHA
    return out


# ---------------------------------------------------------------- main
def main():
    C.RESULTS.mkdir(parents=True, exist_ok=True)
    p = build_panel("train")
    print(f"panel: {len(p):,} asset-hours, {int((p.n_all > 0).sum()):,} hours with news, "
          f"sources = {source_types(p)}")
    reg = regression_table(p)
    reg.to_csv(C.RESULTS / "p2_regressions.csv", index=False)
    hits = hit_rate_table(p)
    hits.to_csv(C.RESULTS / "p2_hit_rates.csv", index=False)
    ep = pd.concat([event_paths(p, s) for s in ["all"] + source_types(p)])
    ep.to_csv(C.RESULTS / "p2_event_paths.csv", index=False)
    plot_event_paths(ep)
    gr = granger_table(p)
    gr.to_csv(C.RESULTS / "p2_granger.csv", index=False)

    show = reg[(reg.spec == "all")][["asset", "outcome", "horizon", "kind", "coef", "se", "p",
                                     "extra_r2", "wald_news_p"]]
    print("\nPooled news effects (HAC):\n", show.round(4).to_string(index=False))
    print("\nDirection vs do-nothing:\n", hits.round(3).to_string(index=False))
    print("\nGranger:\n", gr[gr.source != "ADF"].round(4).to_string(index=False))
    print(f"\nWritten to {C.RESULTS}")


if __name__ == "__main__":
    main()
