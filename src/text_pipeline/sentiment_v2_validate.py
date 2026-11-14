"""
    python src/run_text_pipeline.py sentiment-v2-validate
"""
import json

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from . import config

DIR = config.ROOT / "data/processed/text/sentiment-v2"
MODELS = ["finbert", "twitter"]


def past_returns(docs, prices, hours):
    out = []
    for asset, g in docs.groupby("asset"):
        p = prices[prices.asset == asset].set_index("hour_close")["close"].sort_index()
        last_close = p.index.searchsorted(pd.DatetimeIndex(g.t), side="right") - 1
        now_time = p.index[last_close]
        now = p.values[last_close]
        then = p.reindex(now_time - pd.Timedelta(hours=hours)).values
        out.append(pd.Series(now / then - 1, index=g.index))
    return pd.concat(out).reindex(docs.index)


def evaluate(d, ret, col):
    ok = ret.notna()
    rho, pval = spearmanr(d.loc[ok, col], ret[ok])
    big = ok & (ret.abs() > 0.02) & (d[col].abs() > 0.2)
    acc = float((np.sign(d.loc[big, col]) == np.sign(ret[big])).mean()) if big.any() else None
    return dict(spearman=round(float(rho), 3), p_value=float(f"{pval:.2g}"), n=int(ok.sum()),
                sign_accuracy=round(acc, 3) if acc is not None else None, n_big_moves=int(big.sum()),
                passes=bool(rho > 0 and pval < 0.01 and acc is not None and acc > 0.60))


def main(argv=None):
    news = pd.read_csv(DIR / "news_official.csv.gz")
    prices = pd.read_csv(DIR / "hourly_prices.csv.gz", parse_dates=["hour_open_utc"])
    prices["hour_close"] = prices.hour_open_utc + pd.Timedelta(hours=1)
    d = news[(news.period == "development") & (news.content_type == "market_price_commentary")
             & news.published_at_utc.notna() & news.targets.isin(["BTC", "ETH"])].copy()
    d["asset"] = d.targets
    d["t"] = pd.to_datetime(d.published_at_utc, utc=True)
    d["ensemble_all"] = d[[f"{m}_score" for m in MODELS]].mean(axis=1)
    r24 = past_returns(d, prices, 24)
    r4 = past_returns(d, prices, 4)
    res = dict(sample=dict(headlines=len(d), by_asset=d.asset.value_counts().to_dict()), models={})
    for m in MODELS:
        res["models"][m] = dict(past_24h=evaluate(d, r24, f"{m}_score"), past_4h=evaluate(d, r4, f"{m}_score"))
    passing = [m for m in MODELS if res["models"][m]["past_24h"]["passes"]]
    res["passing_models"] = passing
    if passing:
        d["ensemble"] = d[[f"{m}_score" for m in passing]].mean(axis=1)
        res["ensemble_of_passing"] = dict(past_24h=evaluate(d, r24, "ensemble"), past_4h=evaluate(d, r4, "ensemble"))
    (DIR / "validation_results.json").write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps(res, indent=2))
