"""
    python src/final_evaluation.py

Out-of-sample evaluation of the final datasets (src/build_final_datasets.py) at daily,
weekly and bi-weekly frequency, for BTC and ETH separately.

Targets
- log_rv_future:   log realised volatility over the next period (regression);
- tail_move:       1 if the next move is larger than two expected moves (classification);
- return_target:   the next period's return (regression);
- return_target_7d (daily data only): the overlapping 7-day return, where purging matters most.

Feature sets (each adds to the one before, so the gain of each block is visible)
- baseline:  the target's own history (past volatility, or past return for returns);
- equity:    + AAPL, MSFT, NVDA and SPY returns and volatility (RQ1);
- text:      + sentiment v2 tone and text volume per channel (RQ2, RQ3);
- market:    + Fear & Greed, Whale Alert, Wikipedia page views, futures funding rate,
               open interest and long/short ratios.
The equity + text comparison answers RQ4 (does text add to equity features?).

Validation
- Development (2023-24): purged walk-forward cross-validation (src/purged_cv.py), five
  test blocks after the first 40% of the sample, an embargo of one horizon. Training rows
  whose target window reaches into a test block are dropped.
- Holdout (2025): one fit on all development rows, one prediction for 2025. Rows whose
  target crosses into 2025 are in neither sample.

Models are deliberately simple and regularised (standardised ridge regression with the
penalty chosen on the training rows only, and L2 logistic regression), since there are only 51 to 731 development rows per coin.
Scores: R² out of sample against the training mean (regression), ROC AUC and the Brier
skill score against the training base rate (classification), and a Diebold-Mariano test
of each feature set against the baseline (squared or Brier loss; targets do not overlap
except return_target_7d, which uses Newey-West lags of 6 days).

Outputs: data/processed/evaluation/final/{cv_results,holdout_results}.csv and
charts/skill_by_frequency.png.
"""
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import LogisticRegression, RidgeCV
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
from purged_cv import check_no_leak, purged_walk_forward  # noqa: E402

DATA = REPO_ROOT / "data" / "integrated"
OUT = REPO_ROOT / "data" / "processed" / "evaluation" / "final"
FREQS = {"daily": 1, "weekly": 7, "biweekly": 14}
TICKERS = ["aapl", "msft", "nvda", "spy"]
CHANNELS = ["all", "news", "telegram", "reddit", "general"]
N_SPLITS = 5
warnings.filterwarnings("ignore", category=RuntimeWarning)


def prepare(freq):
    d = pd.read_csv(DATA / f"final_{freq}_dataset.csv")
    for c in ["prediction_time_utc", "target_end_utc", "return_target_end_utc"]:
        d[c] = pd.to_datetime(d[c], utc=True)
    d = d.sort_values(["asset", "prediction_time_utc"])
    if "past_return" not in d:
        d["past_return"] = d.groupby("asset").reference_price.pct_change()
    d["log_rv_past"] = np.log(d.rv_past)
    d["log_sigma_ref"] = np.log(d.sigma_ref)
    d["abs_past_return"] = d.past_return.abs()
    for ch in CHANNELS:
        n = d[f"text_{ch}_n"]
        d[f"text_{ch}_log_n"] = np.log1p(n)
        d[f"text_{ch}_tone"] = d[f"text_{ch}_mean_score"].fillna(0.0)
    d["text_musk_trump_any"] = (d.text_musk_trump_n > 0).astype(int)
    d["log_whale_alerts"] = np.log1p(d.whale_n_alerts)
    d["log_whale_stablecoin_alerts"] = np.log1p(d.whale_stablecoin_n_alerts)
    d["log_wikipedia_views"] = np.log(d.wikipedia_page_views.where(d.wikipedia_page_views > 0))
    d["return_target_7d_end"] = d.prediction_time_utc + pd.Timedelta(days=7)
    # Levels such as page views, text volume, Fear & Greed and funding drift over 2023-25, so
    # a model fitted on one year extrapolates in the next. They enter as the deviation from
    # their own trailing mean over the previous ~90 days (past rows only, no look-ahead).
    window = {"daily": 90, "weekly": 13, "biweekly": 7}[freq]
    levels = [*[f"text_{ch}_log_n" for ch in CHANNELS], "fear_greed_last", "log_whale_alerts",
              "log_whale_stablecoin_alerts", "log_wikipedia_views",
              *[c for c in d.columns if c.startswith("futures_") and c not in
                ("futures_open_interest_usd", "futures_open_interest_change")]]
    for c in levels:
        past = d.groupby("asset")[c].transform(lambda x: x.shift(1).rolling(window, min_periods=window // 2).mean())
        d[c] = d[c] - past
    return d


def feature_sets(d, target):
    if target.startswith("return"):
        base = ["past_return"]
    else:
        base = ["log_rv_past", "log_sigma_ref", "abs_past_return"]
    equity = [f"{tk}_{x}" for tk in TICKERS for x in ("return", "volatility")]
    text = [f"text_{ch}_{x}" for ch in CHANNELS for x in ("tone", "log_n")] + ["text_musk_trump_any"]
    market = ["fear_greed_last", "log_whale_alerts", "log_whale_stablecoin_alerts", "log_wikipedia_views",
              *[c for c in d.columns if c.startswith("futures_") and c != "futures_open_interest_usd"]]
    return {"baseline": base, "equity": base + equity, "text": base + equity + text,
            "text_only": base + text, "market": base + equity + text + market}


def model(kind):
    if kind == "classification":
        return make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=2000))
    return make_pipeline(StandardScaler(), RidgeCV(alphas=np.logspace(-2, 4, 25)))


def fit_predict(kind, X_tr, y_tr, X_te):
    med = X_tr.median()
    X_tr, X_te = X_tr.fillna(med), X_te.fillna(med)
    if kind == "classification" and y_tr.nunique() < 2:
        return np.full(len(X_te), y_tr.mean())
    m = model(kind).fit(X_tr, y_tr)
    return m.predict_proba(X_te)[:, 1] if kind == "classification" else m.predict(X_te)


def losses(kind, y, pred):
    return (y - pred) ** 2  # squared error, or the Brier score for probabilities


def dm_test(loss_a, loss_b, lags=0):
    """Diebold-Mariano: is the mean loss of a lower than of b? Returns (t, one-sided p)."""
    diff = np.asarray(loss_a) - np.asarray(loss_b)
    n = len(diff)
    if n < 5 or np.allclose(diff, 0):
        return np.nan, np.nan
    u = diff - diff.mean()
    var = u @ u / n
    for k in range(1, lags + 1):
        var += 2 * (1 - k / (lags + 1)) * (u[k:] @ u[:-k]) / n
    t = diff.mean() / np.sqrt(var / n)
    return t, stats.norm.cdf(t)


def scores(kind, y, pred, ref):
    out = dict(n=len(y))
    if kind == "classification":
        out["auc"] = roc_auc_score(y, pred) if y.nunique() == 2 else np.nan
        out["brier_skill"] = 1 - np.mean((y - pred) ** 2) / np.mean((y - ref) ** 2)
        out["base_rate"] = float(y.mean())
    else:
        out["r2_oos"] = 1 - np.sum((y - pred) ** 2) / np.sum((y - ref) ** 2)
        out["hit_rate"] = float((np.sign(pred - np.median(ref)) == np.sign(y - np.median(ref))).mean())
    return out


TARGETS = {"log_rv_future": ("regression", "target_end_utc", "period"),
           "tail_move": ("classification", "target_end_utc", "period"),
           "return_target": ("regression", "return_target_end_utc", "period"),
           "return_target_7d": ("regression", "return_target_7d_end", "period_7d")}


def evaluate(freq, d):
    cv_rows, ho_rows = [], []
    days = FREQS[freq]
    for target, (kind, end_col, period_col) in TARGETS.items():
        if target not in d or period_col not in d:
            continue
        lags = 6 if target == "return_target_7d" else 0
        for asset, g in d.groupby("asset"):
            dev = g[g[period_col] == "development"].reset_index(drop=True)
            hold = g[g[period_col] == "holdout_2025"].reset_index(drop=True)
            sets = feature_sets(g, target)
            splits = list(purged_walk_forward(dev.prediction_time_utc, dev[end_col], n_splits=N_SPLITS,
                                              embargo=pd.Timedelta(days=days)))
            assert all(check_no_leak(dev.prediction_time_utc, dev[end_col], tr, te) for tr, te in splits)
            oos = {name: [] for name in sets}
            y_oos, ref_oos = [], []
            for tr, te in splits:
                y_tr, y_te = dev[target].iloc[tr], dev[target].iloc[te]
                y_oos.append(y_te.values)
                ref_oos.append(np.full(len(te), y_tr.mean()))
                for name, cols in sets.items():
                    oos[name].append(fit_predict(kind, dev[cols].iloc[tr], y_tr, dev[cols].iloc[te]))
            y_all, ref_all = pd.Series(np.concatenate(y_oos)), np.concatenate(ref_oos)
            base_cv = np.concatenate(oos["baseline"])
            for name, cols in sets.items():
                pred = np.concatenate(oos[name])
                t, p = dm_test(losses(kind, y_all, pred), losses(kind, y_all, base_cv), lags)
                cv_rows.append(dict(freq=freq, asset=asset, target=target, feature_set=name,
                                    n_features=len(cols), n_train_last=len(splits[-1][0]),
                                    **scores(kind, y_all, pred, ref_all), dm_t_vs_baseline=t,
                                    dm_p_vs_baseline=p))
            if len(hold) == 0:
                continue
            ref_h = np.full(len(hold), dev[target].mean())
            base_h = fit_predict(kind, dev[sets["baseline"]], dev[target], hold[sets["baseline"]])
            for name, cols in sets.items():
                pred = fit_predict(kind, dev[cols], dev[target], hold[cols])
                t, p = dm_test(losses(kind, hold[target], pred), losses(kind, hold[target], base_h), lags)
                ho_rows.append(dict(freq=freq, asset=asset, target=target, feature_set=name,
                                    n_train=len(dev), **scores(kind, hold[target], pred, ref_h),
                                    dm_t_vs_baseline=t, dm_p_vs_baseline=p))
    return cv_rows, ho_rows


def chart(cv):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    show = cv[cv.target.isin(["log_rv_future", "tail_move", "return_target"])]
    metric = {"log_rv_future": "r2_oos", "tail_move": "auc", "return_target": "r2_oos"}
    names = ["baseline", "equity", "text", "market"]
    colors = {"baseline": "#8a8a8a", "equity": "#2a78d6", "text": "#eb6834", "market": "#1baf7a"}
    fig, axes = plt.subplots(1, 3, figsize=(13, 4), constrained_layout=True)
    for ax, (target, m) in zip(axes, metric.items()):
        sub = show[show.target == target]
        x = np.arange(len(FREQS) * 2)
        labels = [f"{f}\n{a}" for f in FREQS for a in ("BTC", "ETH")]
        for i, name in enumerate(names):
            vals = [sub[(sub.freq == f) & (sub.asset == a) & (sub.feature_set == name)][m].mean()
                    for f in FREQS for a in ("BTC", "ETH")]
            ax.bar(x + (i - 1.5) * 0.2, vals, 0.2, label=name, color=colors[name])
        ax.axhline(0.5 if m == "auc" else 0, color="black", lw=0.8)
        ax.set_xticks(x, labels, fontsize=8)
        ax.set_title({"log_rv_future": "Volatility: R² out of sample", "tail_move": "Tail move: ROC AUC",
                      "return_target": "Return: R² out of sample"}[target], fontsize=10)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].legend(frameon=False, fontsize=8)
    fig.suptitle("Purged walk-forward cross-validation, 2023-24 (each set adds to the one before)", fontsize=11)
    (OUT / "charts").mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / "charts" / "skill_by_frequency.png", dpi=200)
    fig.savefig(OUT / "charts" / "skill_by_frequency.svg")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cv_rows, ho_rows = [], []
    for freq in FREQS:
        c, h = evaluate(freq, prepare(freq))
        cv_rows += c
        ho_rows += h
    cv = pd.DataFrame(cv_rows).round(4)
    ho = pd.DataFrame(ho_rows).round(4)
    cv.to_csv(OUT / "cv_results.csv", index=False)
    ho.to_csv(OUT / "holdout_results.csv", index=False)
    chart(cv)
    pd.set_option("display.width", 200)
    for target, m in [("log_rv_future", "r2_oos"), ("tail_move", "auc"), ("return_target", "r2_oos")]:
        print(f"\n{target} ({m}), purged walk-forward 2023-24 | 2025 holdout")
        a = cv[cv.target == target].pivot_table(index=["freq", "asset"], columns="feature_set", values=m)
        b = ho[ho.target == target].pivot_table(index=["freq", "asset"], columns="feature_set", values=m)
        print(a.join(b, rsuffix="_2025").round(3).to_string())
    print(f"\nTables and chart in {OUT.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
