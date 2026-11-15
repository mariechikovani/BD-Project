"""
    python src/run_text_pipeline.py sentiment-v2-fng
"""
import json
import urllib.request

import pandas as pd
from scipy.stats import spearmanr

from . import config

URL = "https://api.alternative.me/fng/?limit=0&format=json"
DIR = config.ROOT / "data/processed/text/sentiment-v2"


def fetch():
    req = urllib.request.Request(URL, headers={"User-Agent": "BD-Project"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read())["data"]
    d = pd.DataFrame(data)
    d["date_utc"] = pd.to_datetime(d.timestamp.astype(int), unit="s", utc=True).dt.strftime("%Y-%m-%d")
    d = d.rename(columns={"value": "fear_greed", "value_classification": "fear_greed_label"})
    d["fear_greed"] = d.fear_greed.astype(int)
    d = d[["date_utc", "fear_greed", "fear_greed_label"]].sort_values("date_utc")
    d = d[(d.date_utc >= "2023-01-01") & (d.date_utc < "2026-01-01")]
    d.to_csv(DIR / "fear_greed_daily.csv", index=False)
    return d


def corr(a, b):
    ok = a.notna() & b.notna()
    r, p = spearmanr(a[ok], b[ok])
    return dict(n=int(ok.sum()), spearman=round(float(r), 3), p=float(f"{p:.2g}"))


def main(argv=None):
    fng = fetch().set_index("date_utc")
    items = pd.read_csv(DIR / "sentiment_items.csv.gz")
    items = items[items.period == "development"].drop_duplicates("doc_id")
    items["date_utc"] = items.published_at_utc.str[:10]
    out = {}
    for name, sub in {"all_texts": items, "no_price_commentary": items[~items.price_commentary],
                      "telegram": items[items.source_group == "telegram"],
                      "news": items[items.source_group == "news_official"],
                      "reddit": items[items.source_group == "reddit"]}.items():
        daily = sub.groupby("date_utc").score.mean()
        j = fng.join(daily.rename("sentiment"), how="inner")
        out[name] = dict(level_same_day=corr(j.sentiment, j.fear_greed),
                         level_next_day=corr(j.sentiment, j.fear_greed.shift(-1)),
                         change_same_day=corr(j.sentiment.diff(), j.fear_greed.diff()),
                         change_next_day=corr(j.sentiment.diff(), j.fear_greed.diff().shift(-1)))
    (DIR / "fear_greed_validation.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))
