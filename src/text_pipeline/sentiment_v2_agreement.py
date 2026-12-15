"""Human validation of sentiment v2: agreement between raters and with the model.

    python src/run_text_pipeline.py sentiment-v2-agreement [--prepare R1 R2 R3 R4]

Steps
1. --prepare R1 R2 ... copies the blank workbook data/review/sentiment_v2_check/
   sentiment_check_batch1.xlsx to labels/<rater>.xlsx, one per rater. Each rater fills
   'Your label' (positive, neutral or negative) without seeing the model's label or
   anyone else's file.
2. Without arguments, the step reads every filled workbook in labels/ and reports:
   - Cohen's kappa for every pair of raters, and Fleiss' kappa across all raters;
   - the majority label per item (ties are left out);
   - Cohen's kappa and accuracy of the model against the majority label, for the
     combined score and for FinBERT and Twitter-RoBERTa on their own (same ±0.2 cut);
   - the confusion matrix of the model against the majority;
   - checks reported only (nothing is retuned on these items): Spearman rank correlation
     of each continuous score with the majority (-1, 0, +1), since the effect tests use
     the continuous score; kappa against the majority for other label cuts; and
     accuracy by source (NewsBTC or official sources).

The model labels are read from batch1_key_DO_NOT_OPEN.csv, which raters should not open.
Outputs in data/review/sentiment_v2_check/: agreement_summary.json, agreement_pairs.csv,
agreement_items.csv, agreement_cuts.csv.
"""
import json
import shutil
import sys
from itertools import combinations

import numpy as np
import pandas as pd

from . import config

DIR = config.ROOT / "data/review/sentiment_v2_check"
BLANK = DIR / "sentiment_check_batch1.xlsx"
KEY = DIR / "batch1_key_DO_NOT_OPEN.csv"
LABELS = ["negative", "neutral", "positive"]
CUT = 0.2


def cohen_kappa(a, b, labels=LABELS):
    a, b = pd.Series(a).reset_index(drop=True), pd.Series(b).reset_index(drop=True)
    ok = a.isin(labels) & b.isin(labels)
    a, b = a[ok], b[ok]
    n = len(a)
    if n == 0:
        return np.nan
    po = (a == b).mean()
    pe = sum((a == k).mean() * (b == k).mean() for k in labels)
    return float((po - pe) / (1 - pe)) if pe < 1 else 1.0


def fleiss_kappa(table):
    """table: items x categories counts, every item rated by the same number of raters."""
    table = np.asarray(table, dtype=float)
    n = table.sum(axis=1)
    if len(table) == 0 or not np.all(n == n[0]) or n[0] < 2:
        return np.nan
    n = n[0]
    p_j = table.sum(axis=0) / table.sum()
    p_i = ((table ** 2).sum(axis=1) - n) / (n * (n - 1))
    pe = (p_j ** 2).sum()
    return float((p_i.mean() - pe) / (1 - pe)) if pe < 1 else 1.0


def to_label(score, cut=CUT):
    return np.where(score > cut, "positive", np.where(score < -cut, "negative", "neutral"))


def clean(x):
    x = str(x).strip().lower()
    return {"pos": "positive", "neg": "negative", "neu": "neutral", "+": "positive", "-": "negative",
            "0": "neutral"}.get(x, x)


def read_raters():
    raters = {}
    for path in sorted((DIR / "labels").glob("*.xlsx")):
        sheet = pd.read_excel(path, sheet_name="Label")
        lab = sheet.set_index("Item")["Your label"].map(clean)
        lab = lab.where(lab.isin(LABELS))
        if lab.notna().any():
            raters[path.stem] = lab
    return pd.DataFrame(raters)


def majority(row):
    counts = row.dropna().value_counts()
    if counts.empty or (len(counts) > 1 and counts.iloc[0] == counts.iloc[1]):
        return np.nan
    return counts.index[0]


def agreement(raters, key):
    out = {"n_raters": raters.shape[1], "n_items_labelled": int(raters.notna().any(axis=1).sum())}
    pairs = []
    for a, b in combinations(raters.columns, 2):
        both = raters[[a, b]].dropna()
        pairs.append(dict(rater_a=a, rater_b=b, n=len(both), agreement=(both[a] == both[b]).mean(),
                          cohen_kappa=cohen_kappa(both[a], both[b])))
    pairs = pd.DataFrame(pairs, columns=["rater_a", "rater_b", "n", "agreement", "cohen_kappa"])
    out["mean_pairwise_cohen_kappa"] = float(pairs.cohen_kappa.mean()) if len(pairs) else None
    complete = raters.dropna()
    table = np.stack([(complete == k).sum(axis=1) for k in LABELS], axis=1) if len(complete) else []
    out["fleiss_kappa"] = fleiss_kappa(table) if raters.shape[1] > 1 else None
    out["n_items_all_raters"] = len(complete)
    items = key.set_index("item")[["sub_source", "finbert_score", "twitter_score", "score", "model_label"]].join(raters)
    items["majority"] = raters.apply(majority, axis=1)
    items["finbert_label"] = to_label(items.finbert_score)
    items["twitter_label"] = to_label(items.twitter_score)
    scored = items.dropna(subset=["majority"])
    out["n_items_with_majority"] = len(scored)
    for name in ["model_label", "finbert_label", "twitter_label"]:
        out[f"{name}_vs_majority"] = dict(
            accuracy=float((scored[name] == scored.majority).mean()) if len(scored) else None,
            cohen_kappa=cohen_kappa(scored[name], scored.majority) if len(scored) else None)
    # rows: majority label, columns: model label
    out["confusion_model_vs_majority"] = (pd.crosstab(scored.majority, scored.model_label)
                                          .reindex(index=LABELS, columns=LABELS, fill_value=0)
                                          .to_dict(orient="index") if len(scored) else {})
    if len(scored) > 2:
        ordinal = scored.majority.map({"negative": -1, "neutral": 0, "positive": 1})
        out["spearman_vs_majority"] = {c: float(scored[c].corr(ordinal, method="spearman"))
                                       for c in ["score", "finbert_score", "twitter_score"]}
        group = np.where(scored.sub_source == "newsbtc", "newsbtc", "official")
        out["model_label_by_source"] = {
            g: dict(n=int((group == g).sum()),
                    accuracy=float((scored.model_label[group == g] == scored.majority[group == g]).mean()))
            for g in sorted(set(group))}
    return out, pairs, items


def cut_sensitivity(items, cuts=(0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4)):
    """Kappa of each score against the majority for several label cuts (reported, not tuned)."""
    scored = items.dropna(subset=["majority"])
    rows = []
    for cut in cuts:
        for c in ["score", "finbert_score", "twitter_score"]:
            lab = to_label(scored[c], cut)
            rows.append(dict(cut=cut, score=c, accuracy=float((lab == scored.majority).mean()),
                             cohen_kappa=cohen_kappa(lab, scored.majority)))
    return pd.DataFrame(rows)


def prepare(names):
    (DIR / "labels").mkdir(exist_ok=True)
    for n in names:
        dest = DIR / "labels" / f"{n}.xlsx"
        if dest.exists():
            print(f"kept {dest.relative_to(config.ROOT)} (already exists)")
            continue
        shutil.copy(BLANK, dest)
        print(f"created {dest.relative_to(config.ROOT)}")


def main(argv=None):
    argv = sys.argv[2:] if argv is None else argv
    if argv and argv[0] == "--prepare":
        prepare(argv[1:] or ["R1", "R2", "R3", "R4"])
        return
    raters = read_raters()
    if raters.empty:
        print(f"No filled workbooks in {(DIR / 'labels').relative_to(config.ROOT)}. Run with --prepare R1 R2 ... "
              "and have each rater fill 'Your label'.")
        return
    out, pairs, items = agreement(raters, pd.read_csv(KEY))
    (DIR / "agreement_summary.json").write_text(json.dumps(out, indent=2, default=float))
    pairs.round(4).to_csv(DIR / "agreement_pairs.csv", index=False)
    items.to_csv(DIR / "agreement_items.csv")
    cut_sensitivity(items).round(4).to_csv(DIR / "agreement_cuts.csv", index=False)
    print(json.dumps(out, indent=2, default=float))
