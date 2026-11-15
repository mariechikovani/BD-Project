"""P4: freeze the method, then run the single 2025 holdout test.

Step 1 (Monday 16, after the team agrees the method):
    python -m pat.p4_holdout freeze
  Writes results/pat/frozen_method.json: every setting in config.py, the pre-registered
  primary tests, and a SHA-256 of every script. Commit this file before step 2.

Step 2 (once):
    python -m pat.p4_holdout run
  Refuses to run if the method is not frozen, if any script changed since the freeze, or if
  holdout results already exist. Then, on 2025 only:
    a) Re-estimates the pre-registered primary tests (HAC SEs), Holm-adjusted for the number
       of primary tests, and checks the sign matches 2023-2024.
    b) Out-of-sample forecast: the model fitted on 2023-2024 predicts 2025. Compared with the
       do-nothing forecast (zero return) and with the controls-only model, using
       Diebold-Mariano tests (HAC, lag = horizon).
    c) All secondary (non-primary) 2025 estimates are written too but labelled exploratory.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C

FREEZE = C.RESULTS / "frozen_method.json"
DONE = C.RESULTS / "p4_holdout_primary.csv"
CODE = sorted(Path(__file__).parent.glob("*.py"))


def code_hashes() -> dict:
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in CODE}


def settings() -> dict:
    return {k: (v if isinstance(v, (int, float, str, list, dict)) else str(v))
            for k, v in vars(C).items() if k.isupper()}


def freeze():
    if FREEZE.exists():
        sys.exit(f"{FREEZE} already exists. Delete it only if the 2025 test has NOT been run.")
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        commit = "unknown"
    C.RESULTS.mkdir(parents=True, exist_ok=True)
    FREEZE.write_text(json.dumps({"frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                                  "git_commit": commit, "code_sha256": code_hashes(),
                                  "settings": settings()}, indent=2, default=str))
    print(f"Method frozen -> {FREEZE}. Commit it, then run: python -m pat.p4_holdout run")


def assert_frozen():
    if not FREEZE.exists():
        raise PermissionError("2025 is locked: freeze the method first (python -m pat.p4_holdout freeze)")
    changed = [k for k, v in json.loads(FREEZE.read_text())["code_sha256"].items()
               if code_hashes().get(k) != v]
    if changed:
        raise PermissionError(f"scripts changed since the freeze: {changed}. The holdout must use the frozen method.")


def holm(p: np.ndarray) -> np.ndarray:
    order = np.argsort(p)
    m = len(p)
    adj = np.empty(m)
    run = 0.0
    for r, i in enumerate(order):
        run = max(run, (m - r) * p[i])
        adj[i] = min(1.0, run)
    return adj


def diebold_mariano(e1, e2, h):
    """H0: equal squared-error loss. Negative stat = model 1 better. HAC variance, lag h-1."""
    d = e1 ** 2 - e2 ** 2
    n = len(d)
    dc = d - d.mean()
    var = dc @ dc / n
    for k in range(1, max(h, 1)):
        var += 2 * (1 - k / h) * (dc[k:] @ dc[:-k]) / n
    stat = d.mean() / np.sqrt(var / n)
    from scipy import stats
    return stat, 2 * stats.norm.sf(abs(stat))


def run(force_reason: str | None):
    assert_frozen()
    if DONE.exists() and not force_reason:
        sys.exit("The 2025 holdout has already been run. Rerunning is not allowed "
                 "(use --force 'reason' only to fix a crash; the reason is logged).")
    import statsmodels.api as sm
    from .panel import build_panel, design
    from .p2_event_study import news_terms, fit

    test = build_panel("holdout")
    train = build_panel("train")
    train_reg = pd.read_csv(C.RESULTS / "p2_regressions.csv").set_index(
        ["asset", "outcome", "horizon", "spec", "term"])

    # a) re-estimate on 2025
    rows = []
    for asset, pa in test.groupby("asset"):
        for outcome in C.OUTCOMES:
            for h in C.HORIZONS:
                for spec in ["all", "by_source"]:
                    full, base, wald, terms, y, d = fit(pa, outcome, h, news_terms(pa, spec))
                    for t in terms:
                        key = (asset, outcome, h, spec, t)
                        tr = train_reg.loc[key, "coef"] if key in train_reg.index else np.nan
                        primary = any(
                            q["asset"] == asset and q["outcome"] == outcome and q["horizon"] == h
                            and spec == ("all" if q["source"] == "all" else "by_source")
                            and t == q.get("term", ("sent_" if outcome == "ret" else "a_") + q["source"])
                            for q in C.PRIMARY_TESTS)
                        rows.append({"asset": asset, "outcome": outcome, "horizon": h, "spec": spec,
                                     "term": t, "primary": primary, "coef_2025": full.params[t],
                                     "se_2025": full.bse[t], "p_2025": full.pvalues[t],
                                     "coef_2023_24": tr, "same_sign": np.sign(tr) == np.sign(full.params[t]),
                                     "n_obs": int(full.nobs)})
    est = pd.DataFrame(rows)
    prim = est[est.primary].copy()
    prim["p_holm"] = holm(prim["p_2025"].to_numpy())
    prim["confirmed"] = (prim["p_holm"] < C.ALPHA) & prim["same_sign"]

    # b) out-of-sample forecasts for returns: fit on 2023-24, predict 2025
    both = pd.concat([train.assign(_set="train"), test.assign(_set="test")], ignore_index=True)
    oos = []
    for asset, pa in both.groupby("asset"):
        for h in C.HORIZONS:
            terms = news_terms(pa, "all")
            y, X, d = design(pa, "ret", h, terms)
            tr = pa.loc[d.index, "_set"].eq("train").to_numpy().copy()
            # drop the last h train rows so no training target overlaps 2025
            cut = np.flatnonzero(tr)[-h:] if h > 1 else []
            tr[cut] = False
            te = (pa.loc[d.index, "_set"] == "test").to_numpy()
            Xn = X.to_numpy(float)
            Xb = X.drop(columns=terms).to_numpy(float)
            bf = np.linalg.lstsq(Xn[tr], y[tr], rcond=None)[0]
            bb = np.linalg.lstsq(Xb[tr], y[tr], rcond=None)[0]
            e_full = y[te] - Xn[te] @ bf
            e_base = y[te] - Xb[te] @ bb
            e_zero = y[te]
            dm1 = diebold_mariano(e_full, e_zero, h)
            dm2 = diebold_mariano(e_full, e_base, h)
            oos.append({"asset": asset, "horizon": h, "n_2025": int(te.sum()),
                        "rmse_model": np.sqrt(np.mean(e_full ** 2)),
                        "rmse_controls_only": np.sqrt(np.mean(e_base ** 2)),
                        "rmse_do_nothing": np.sqrt(np.mean(e_zero ** 2)),
                        "dm_vs_do_nothing": dm1[0], "p_vs_do_nothing": dm1[1],
                        "dm_vs_controls_only": dm2[0], "p_vs_controls_only": dm2[1]})
    oos = pd.DataFrame(oos)

    prim.to_csv(DONE, index=False)
    est.to_csv(C.RESULTS / "p4_holdout_all_exploratory.csv", index=False)
    oos.to_csv(C.RESULTS / "p4_holdout_forecast.csv", index=False)
    with open(C.RESULTS / "p4_holdout_log.txt", "a") as f:
        f.write(f"{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} holdout run"
                f"{' FORCED: ' + force_reason if force_reason else ''}\n")
    print("PRIMARY (pre-registered) 2025 tests:\n", prim.round(4).to_string(index=False))
    print("\nOut-of-sample 2025 forecasts:\n", oos.round(4).to_string(index=False))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["freeze", "run"])
    ap.add_argument("--force", metavar="REASON")
    a = ap.parse_args(argv)
    freeze() if a.step == "freeze" else run(a.force)


if __name__ == "__main__":
    main()
