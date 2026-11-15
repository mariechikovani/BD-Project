"""
    python src/run_text_pipeline.py sentiment-v2-effects development
    python src/run_text_pipeline.py sentiment-v2-effects holdout
"""
import json

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from statsmodels.stats.multitest import multipletests

from . import config

DIR = config.ROOT / "data/processed/text/sentiment-v2"
OUT = DIR / "effects"
ASSETS = ["BTC", "ETH"]
HORIZONS = [1, 4, 24]
SOURCES = {"reddit": ["reddit"], "telegram": ["telegram"], "news": ["news_official", "official"]}
HOLDOUT_START = pd.Timestamp("2025-01-01", tz="UTC")
LAST_HOUR = pd.Timestamp("2025-12-31 23:00", tz="UTC")
GRANGER_LAGS = 6
EVENT_Z, EVENT_MIN_N, EVENT_WINDOW = 2.0, 3, (-12, 24)
PLACEBO_RUNS, SEED = 1000, 42
CONTROLS = ["log_n", "r0", "r1", "r2", "r3", "past24"]


def prices(asset):
    p = pd.read_csv(DIR / "hourly_prices.csv.gz")
    p = p[p.asset == asset]
    p.index = pd.to_datetime(p.hour_open_utc, utc=True)
    hours = pd.date_range(p.index.min(), LAST_HOUR, freq="h")
    d = pd.DataFrame(index=hours)
    d["logc"] = np.log(p.close.reindex(hours))
    d["r0"] = d.logc.diff() * 1e4
    for k in (1, 2, 3):
        d[f"r{k}"] = d.r0.shift(k)
    d["past24"] = (d.logc - d.logc.shift(24)) * 1e4
    d["past24_before"] = d.past24.shift(1)
    for h in HORIZONS:
        d[f"fut{h}"] = (d.logc.shift(-h) - d.logc) * 1e4
    d["hour"] = d.index.hour
    d["weekday"] = d.index.weekday
    return d


def sentiment(asset, groups):
    s = pd.read_csv(DIR / "sentiment_hourly.csv.gz")
    s = s[(s.asset == asset) & s.source_group.isin(groups) & ~s.price_commentary]
    s["w"] = s.mean_score * s.n_items
    g = s.groupby("hour_utc")[["w", "n_items"]].sum()
    g.index = pd.to_datetime(g.index, utc=True)
    return pd.DataFrame({"score": g.w / g.n_items, "n": g.n_items})


def whale(asset):
    w = pd.read_csv(DIR / "whale_hourly.csv.gz")
    w = w[w.asset == asset]
    w.index = pd.to_datetime(w.hour_utc, utc=True)
    return pd.DataFrame({"flow": w.net_to_exchange_usd / 1e6, "n": w.n_alerts})


def in_period(index, h, period):
    if period == "development":
        return (index < HOLDOUT_START) & (index + pd.Timedelta(hours=h) < HOLDOUT_START)
    return (index >= HOLDOUT_START) & (index + pd.Timedelta(hours=h) <= LAST_HOUR)


def design(d, x_cols):
    X = pd.concat([d[x_cols + CONTROLS],
                   pd.get_dummies(d.hour, prefix="h", drop_first=True, dtype=float),
                   pd.get_dummies(d.weekday, prefix="wd", drop_first=True, dtype=float)], axis=1)
    return sm.add_constant(X, has_constant="add")


def panel(asset, groups, period, scale):
    d = prices(asset).join(sentiment(asset, groups))
    key = (asset, tuple(groups))
    dev = d[d.index < HOLDOUT_START]
    if key not in scale:
        scale[key] = (dev.score.mean(), dev.score.std())
    mu, sd = scale[key]
    d["x"] = (d.score - mu) / sd
    d["log_n"] = np.log1p(d.n)
    return d


def regress(d, h, period, x="x"):
    rows = d[in_period(d.index, h, period)].dropna(subset=[x, f"fut{h}"] + CONTROLS)
    X = design(rows, [x])
    fit = sm.OLS(rows[f"fut{h}"], X).fit(cov_type="HAC", cov_kwds={"maxlags": max(24, h)})
    return rows, X, fit


def effect_tests(period, scale):
    out = []
    for asset in ASSETS:
        for name, groups in SOURCES.items():
            d = panel(asset, groups, period, scale)
            for h in HORIZONS:
                rows, _, fit = regress(d, h, period)
                out.append(dict(test="sentiment", source=name, asset=asset, horizon_h=h, n_hours=len(rows),
                                effect_bp_per_sd=fit.params.x, se_bp=fit.bse.x, t=fit.tvalues.x, p=fit.pvalues.x,
                                min_detectable_bp=2.8 * fit.bse.x))
        d = prices(asset)
        w = whale(asset).reindex(d.index).fillna(0.0)
        flow = w.flow
        dev = flow[flow.index < HOLDOUT_START]
        key = (asset, "whale")
        if key not in scale:
            scale[key] = (dev.mean(), dev.std())
        d["x"] = (flow - scale[key][0]) / scale[key][1]
        d["log_n"] = np.log1p(w.n)
        for h in HORIZONS:
            rows, _, fit = regress(d, h, period)
            out.append(dict(test="whale_net_to_exchange", source="whale_alert", asset=asset, horizon_h=h,
                            n_hours=len(rows), effect_bp_per_sd=fit.params.x, se_bp=fit.bse.x, t=fit.tvalues.x,
                            p=fit.pvalues.x, min_detectable_bp=2.8 * fit.bse.x))
    t = pd.DataFrame(out)
    main = t.test == "sentiment"
    t.loc[main, "q_bh"] = multipletests(t.loc[main, "p"], method="fdr_bh")[1]
    return t.round(4)


def reverse_tests(period, scale):
    out = []
    for asset in ASSETS:
        for name, groups in SOURCES.items():
            d = panel(asset, groups, period, scale)
            rows = d[in_period(d.index, 0, period)].dropna(subset=["x", "past24_before", "r0", "log_n"])
            X = sm.add_constant(rows[["past24_before", "r0", "log_n"]])
            fit = sm.OLS(rows.x, X).fit(cov_type="HAC", cov_kwds={"maxlags": 24})
            out.append(dict(source=name, asset=asset, n_hours=len(rows),
                            sd_per_1pct_past24=fit.params.past24_before * 100, t=fit.tvalues.past24_before,
                            p=fit.pvalues.past24_before,
                            sd_per_1pct_same_hour=fit.params.r0 * 100, t_same_hour=fit.tvalues.r0,
                            p_same_hour=fit.pvalues.r0))
    return pd.DataFrame(out).round(4)


def granger(period, scale):
    out = []
    for asset in ASSETS:
        for name, groups in SOURCES.items():
            d = panel(asset, groups, period, scale)
            lags = pd.DataFrame(index=d.index)
            for k in range(1, GRANGER_LAGS + 1):
                lags[f"rl{k}"] = d.r0.shift(k)
                lags[f"xl{k}"] = d.x.shift(k)
            for target, own, other in (("returns", "rl", "xl"), ("sentiment", "xl", "rl")):
                y = d.r0 if target == "returns" else d.x
                data = lags.assign(y=y)[in_period(d.index, 0, period)].dropna()
                own_cols = [f"{own}{k}" for k in range(1, GRANGER_LAGS + 1)]
                all_cols = own_cols + [f"{other}{k}" for k in range(1, GRANGER_LAGS + 1)]
                if len(data) < 1000:
                    f, p = np.nan, np.nan
                else:
                    full = sm.OLS(data.y, sm.add_constant(data[all_cols])).fit()
                    base = sm.OLS(data.y, sm.add_constant(data[own_cols])).fit()
                    f, p, _ = full.compare_f_test(base)
                out.append(dict(source=name, asset=asset, direction=f"{'sentiment' if target == 'returns' else 'returns'} -> {target}",
                                lags_h=GRANGER_LAGS, n_hours=len(data), F=f, p=p))
    return pd.DataFrame(out).round(4)


def event_study(period, scale):
    curves, counts = [], []
    ks = range(EVENT_WINDOW[0], EVENT_WINDOW[1] + 1)
    for asset in ASSETS:
        for name, groups in SOURCES.items():
            d = panel(asset, groups, period, scale)
            mu = d.logc.diff()[in_period(d.index, 0, period)].mean()
            logc = d.logc
            sel = in_period(d.index, EVENT_WINDOW[1], period) & (d.n >= EVENT_MIN_N)
            for sign, mask in (("positive", d.x >= EVENT_Z), ("negative", d.x <= -EVENT_Z)):
                events = d.index[sel & mask]
                counts.append(dict(source=name, asset=asset, event=sign, n_events=len(events)))
                for k in ks:
                    car = (logc.shift(-k) - logc - k * mu).reindex(events).dropna() * 1e4
                    curves.append(dict(source=name, asset=asset, event=sign, hour=k, n=len(car),
                                       car_bp=car.mean(), se_bp=car.std() / np.sqrt(len(car)) if len(car) > 1 else np.nan))
    return pd.DataFrame(curves).round(3), pd.DataFrame(counts)


def placebo(scale):
    rng = np.random.default_rng(SEED)
    out = []
    for asset in ASSETS:
        for name, groups in SOURCES.items():
            d = panel(asset, groups, "development", scale)
            for h in HORIZONS:
                rows, X, fit = regress(d, h, "development")
                y = rows[f"fut{h}"].to_numpy()
                Xv = X.to_numpy(dtype=float)
                xi, ni = X.columns.get_loc("x"), X.columns.get_loc("log_n")
                day = rows.index.normalize()
                days = day.unique()
                lookup = pd.DataFrame({"x": rows.x, "log_n": rows.log_n, "day": day, "hour": rows.index.hour})
                table = lookup.set_index(["day", "hour"])
                pos = pd.MultiIndex.from_arrays([day, rows.index.hour])
                real = fit.params.x
                draws = []
                for _ in range(PLACEBO_RUNS):
                    mapping = dict(zip(days, rng.permutation(days)))
                    src = pd.MultiIndex.from_arrays([day.map(mapping), rows.index.hour])
                    vals = table.reindex(src)
                    ok = vals.x.notna().to_numpy()
                    Xs = Xv[ok].copy()
                    Xs[:, xi] = vals.x.to_numpy()[ok]
                    Xs[:, ni] = vals.log_n.to_numpy()[ok]
                    draws.append(np.linalg.lstsq(Xs, y[ok], rcond=None)[0][xi])
                draws = np.array(draws)
                out.append(dict(source=name, asset=asset, horizon_h=h, real_bp_per_sd=real,
                                placebo_mean=draws.mean(), placebo_sd=draws.std(),
                                placebo_p=(np.sum(np.abs(draws) >= abs(real)) + 1) / (PLACEBO_RUNS + 1)))
    return pd.DataFrame(out).round(4)


def run(period):
    OUT.mkdir(parents=True, exist_ok=True)
    scale = {}
    tag = "dev" if period == "development" else "holdout2025"
    effects = effect_tests(period, scale)
    effects.to_csv(OUT / f"effects_{tag}.csv", index=False)
    reverse_tests(period, scale).to_csv(OUT / f"reverse_{tag}.csv", index=False)
    granger(period, scale).to_csv(OUT / f"granger_{tag}.csv", index=False)
    curves, counts = event_study(period, scale)
    curves.to_csv(OUT / f"event_study_{tag}.csv", index=False)
    counts.to_csv(OUT / f"event_counts_{tag}.csv", index=False)
    if period == "development":
        placebo(scale).to_csv(OUT / "placebo_dev.csv", index=False)
    (OUT / f"settings_{tag}.json").write_text(json.dumps(dict(
        period=period, assets=ASSETS, horizons_h=HORIZONS, sources=SOURCES, controls=CONTROLS + ["hour", "weekday"],
        hac_maxlags="max(24, horizon)", granger_lags=GRANGER_LAGS, event_z=EVENT_Z, event_min_n=EVENT_MIN_N,
        event_window_h=EVENT_WINDOW, placebo_runs=PLACEBO_RUNS, seed=SEED,
        standardised_with="2023-24 mean and sd"), indent=2) + "\n")
    print(effects.to_string(index=False))


def main(argv=None):
    argv = argv or []
    if not argv or argv[0] not in ("development", "holdout"):
        print(__doc__)
        return
    run("development" if argv[0] == "development" else "holdout_2025")
