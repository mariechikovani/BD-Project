"""
    python src/run_text_pipeline.py sentiment-v2-public
"""
import json

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score, roc_auc_score

from . import config
from .sentiment_v2 import MODELS, score

RAW = config.ROOT / "data/raw/public_validation"
OUT = config.ROOT / "data/processed/text/sentiment-v2/public_validation.json"
CUT = 0.2
PER_CLASS = 10_000


def label(s):
    return np.where(s > CUT, "positive", np.where(s < -CUT, "negative", "neutral"))


def scored(d):
    res = pd.DataFrame(score(d.text.tolist()), index=d.index)
    return d.join(res)


def three_class(d):
    out = {"n": len(d)}
    for k in [*MODELS, "average"]:
        s = d["score" if k == "average" else f"{k}_score"]
        pred = label(s)
        out[k] = dict(accuracy=round(accuracy_score(d.truth, pred), 3),
                      macro_f1=round(f1_score(d.truth, pred, average="macro"), 3))
    out["majority_class_accuracy"] = round(d.truth.value_counts(normalize=True).iloc[0], 3)
    return out


def two_class(d):
    out = {"n": len(d)}
    y = (d.truth == "positive").astype(int)
    for k in [*MODELS, "average"]:
        s = d["score" if k == "average" else f"{k}_score"]
        sure = s.abs() > CUT
        out[k] = dict(auc=round(roc_auc_score(y, s), 3),
                      sign_accuracy=round(((s[sure] > 0).astype(int) == y[sure]).mean(), 3),
                      share_not_neutral=round(sure.mean(), 3))
    return out


def main(argv=None):
    tfns = pd.read_csv(RAW / "twitter-financial-news-sentiment/sent_valid.csv")
    tfns["truth"] = tfns.label.map({0: "negative", 1: "positive", 2: "neutral"})
    st = pd.concat(pd.read_excel(RAW / "stocktwits-crypto/st-data-full.xlsx", sheet_name=None).values())
    st = st[st.label.isin([0, 2]) & st.text.notna()].drop_duplicates("text")
    st["truth"] = st.label.map({0: "negative", 2: "positive"})
    st = st.groupby("truth").sample(PER_CLASS, random_state=42).reset_index(drop=True)

    results = {"twitter_financial_news": three_class(scored(tfns)),
               "stocktwits_crypto": two_class(scored(st))}
    OUT.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))
