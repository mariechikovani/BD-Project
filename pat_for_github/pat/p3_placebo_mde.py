"""P3: placebo test (1,000 timestamp shuffles) and smallest detectable effect, 2023-2024.

Placebo: whole days of news are swapped at random within 2023-2024 (each day's items move
together, at the same clock times, with their scores and source types). The regressions from P2 are re-run on each shuffled data set.
If news really relates to the market, the real coefficient should sit in the tail of the
1,000 placebo coefficients. Placebo p = (1 + #|placebo| >= |real|) / 1001.

Smallest detectable effect (80% power, 5% two-sided):
    MDE = (1.96 + 0.84) x standard error
reported twice: with the HAC standard error from P2 and with the spread of the placebo
coefficients (which needs no model assumptions). Anything smaller than the MDE could be there
and we would usually miss it - this is how to read a "no effect" result.

Run:  python -m pat.p3_placebo_mde          (needs P2 output for HAC SEs; ~2-5 min)
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd
from scipy import stats

from . import config as C
from .panel import build_panel, design, load_sentiment, news_features, source_types
from .p2_event_study import news_terms


class Partialled:
    """Holds y and controls residualised once (Frisch-Waugh-Lovell), so each shuffle only
    needs the news columns residualised: fast and identical to full OLS point estimates."""

    def __init__(self, p_asset, outcome, h, terms):
        y, X, d = design(p_asset, outcome, h, terms)
        Z = X.drop(columns=terms).to_numpy(float)
        self.Q, _ = np.linalg.qr(Z)
        self.y = y - self.Q @ (self.Q.T @ y)
        self.keys = pd.MultiIndex.from_frame(d[["timestamp"]].assign(asset=p_asset.asset.iloc[0])[["asset", "timestamp"]])
        self.terms = terms

    def coefs(self, N: np.ndarray) -> np.ndarray:
        Nr = N - self.Q @ (self.Q.T @ N)
        keep = Nr.std(axis=0) > 1e-12
        b = np.full(N.shape[1], np.nan)
        b[keep] = np.linalg.lstsq(Nr[:, keep], self.y, rcond=None)[0]
        return b


def shuffle_items(items: pd.DataFrame, rng, start, end) -> pd.DataFrame:
    """Swap whole days at random within [start, end): each day's news moves, intact and at the
    same clock times, to another day. A permutation, so no two days land on the same day; the
    hour-of-day pattern and the news's own persistence within a day are kept, only the link to
    that day's market is broken."""
    days = pd.date_range(start, end, freq="D", tz="UTC", inclusive="left")
    perm = pd.Series(days[rng.permutation(len(days))], index=days)
    eh = items["event_hour"]
    day = eh.dt.floor("D")
    return items.assign(event_hour=day.map(perm) + (eh - day))


def news_matrix(nf: pd.DataFrame, keys: pd.MultiIndex, terms: list[str]) -> np.ndarray:
    m = nf.set_index(["asset", "timestamp"]).reindex(keys)
    return m.reindex(columns=terms).fillna(0.0).to_numpy(float)


def main():
    t0 = time.time()
    p = build_panel("train")
    items = load_sentiment()
    items = items[(items.event_hour >= pd.Timestamp(C.TRAIN_START, tz="UTC")) &
                  (items.event_hour < pd.Timestamp(C.TRAIN_END, tz="UTC"))]
    srcs = source_types(p)

    models = {}
    for asset, pa in p.groupby("asset"):
        for outcome in C.OUTCOMES:
            for h in C.HORIZONS:
                for spec in ["all", "by_source"]:
                    terms = [t for t in news_terms(pa, spec) if pa[t].std() > 0]
                    models[(asset, outcome, h, spec)] = Partialled(pa, outcome, h, terms)

    def all_coefs(nf):
        nf = nf.copy()
        return {k: m.coefs(news_matrix(nf, m.keys, m.terms)) for k, m in models.items()}

    real = all_coefs(news_features(items))
    rng = np.random.default_rng(C.PLACEBO_SEED)
    null = {k: np.empty((C.N_PLACEBO, len(m.terms))) for k, m in models.items()}
    for i in range(C.N_PLACEBO):
        nf = news_features(shuffle_items(items, rng, C.TRAIN_START, C.TRAIN_END))
        for k, b in all_coefs(nf).items():
            null[k][i] = b
        if (i + 1) % 100 == 0:
            print(f"  placebo {i + 1}/{C.N_PLACEBO}  ({time.time() - t0:.0f}s)")

    zsum = stats.norm.ppf(1 - C.ALPHA / 2) + stats.norm.ppf(C.POWER)
    hac = None
    hac_path = C.RESULTS / "p2_regressions.csv"
    if hac_path.exists():
        hac = pd.read_csv(hac_path).set_index(["asset", "outcome", "horizon", "spec", "term"])
    rows = []
    for k, m in models.items():
        asset, outcome, h, spec = k
        sd_y = float(np.std(m.y))
        for j, t in enumerate(m.terms):
            nb = null[k][:, j]
            nb = nb[~np.isnan(nb)]
            b = real[k][j]
            se_hac = hac.loc[(asset, outcome, h, spec, t), "se"] if hac is not None and (asset, outcome, h, spec, t) in hac.index else np.nan
            rows.append({"asset": asset, "outcome": outcome, "horizon": h, "spec": spec, "term": t,
                         "kind": "news activity" if t.startswith("a_") else "sentiment",
                         "coef_real": b, "placebo_mean": nb.mean(), "placebo_sd": nb.std(ddof=1),
                         "placebo_p": (1 + np.sum(np.abs(nb - nb.mean()) >= abs(b - nb.mean()))) / (len(nb) + 1),
                         "placebo_q025": np.quantile(nb, 0.025), "placebo_q975": np.quantile(nb, 0.975),
                         "se_hac": se_hac, "mde_hac": zsum * se_hac, "mde_placebo": zsum * nb.std(ddof=1),
                         "resid_sd_outcome": sd_y,
                         "unit": "% return (x100 = bps)" if outcome == "ret" else "log points (x100 ~ %)"})
    out = pd.DataFrame(rows)
    out["beats_placebo_5pct"] = out["placebo_p"] < C.ALPHA
    out.to_csv(C.RESULTS / "p3_placebo_mde.csv", index=False)
    np.savez_compressed(C.RESULTS / "p3_placebo_draws.npz",
                        **{"|".join(map(str, k)): v for k, v in null.items()})
    show = out[out.spec == "all"][["asset", "outcome", "horizon", "kind", "coef_real",
                                   "placebo_p", "mde_hac", "mde_placebo"]]
    print(show.round(4).to_string(index=False))
    print(f"\nDone in {time.time() - t0:.0f}s -> {C.RESULTS / 'p3_placebo_mde.csv'}")


if __name__ == "__main__":
    main()
