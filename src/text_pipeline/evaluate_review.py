"""Evaluate returned human ratings (run only after raters return workbooks).

  python src/run_text_pipeline.py evaluate agreement    # human agreement, both splits
  python src/run_text_pipeline.py evaluate methods      # methods vs adjudicated labels

Inputs:
  data/review/review_batch_v1/returned/review_R*.xlsx  (raters' files, unchanged)
  data/review/review_batch_v1/adjudication.csv         (item_id, question, final_label,
                                                        adjudicators, note) - optional
Original ratings are never edited; adjudicated labels live in their own file.
Method comparison uses ONLY the 'evaluation' split and is meant to be run once.
"""
import csv
import json
from collections import Counter, defaultdict

from . import config

BASE = config.ROOT / "data/review/review_batch_v1"
QUESTIONS = {"Q1_crypto_related": "relevance", "Q2_target": "target",
             "Q3_sentiment_toward_target": "sentiment"}
SENT_LABELS = ["positive", "negative", "neutral", "unclear"]


def load_ratings():
    from openpyxl import load_workbook
    key = {r["item_id"]: r for r in csv.DictReader((BASE / "private/item_key.csv").open(encoding="utf-8"))}
    ratings = defaultdict(dict)
    for f in sorted((BASE / "returned").glob("review_R*.xlsx")):
        rater = f.stem.split("_")[1]
        ws = load_workbook(f, read_only=True).active
        rows = list(ws.iter_rows(values_only=True))
        head = list(rows[0])
        for r in rows[1:]:
            rec = dict(zip(head, r))
            ratings[rec["item_id"]][rater] = {q: (rec.get(q) or None) for q in QUESTIONS}
    missing = [(i, r) for i, k in key.items() for r in (k["rater_a"], k["rater_b"])
               if not ratings.get(i, {}).get(r) or not ratings[i][r]["Q3_sentiment_toward_target"]]
    return key, ratings, missing


def cohen_kappa(a, b):
    from sklearn.metrics import cohen_kappa_score
    return float(cohen_kappa_score(a, b)) if len(set(a) | set(b)) > 1 else None


def agreement(key, ratings):
    out = {}
    for split in ("development", "evaluation", "all"):
        for q in QUESTIONS:
            pa, pb = [], []
            for i, k in key.items():
                if split != "all" and k["split"] != split:
                    continue
                ra, rb = ratings.get(i, {}).get(k["rater_a"]), ratings.get(i, {}).get(k["rater_b"])
                if ra and rb and ra[q] and rb[q]:
                    pa.append(ra[q]); pb.append(rb[q])
            if pa:
                out[f"{split}|{q}"] = dict(n=len(pa), percent_agreement=round(sum(x == y for x, y in zip(pa, pb)) / len(pa), 3),
                                           cohen_kappa=cohen_kappa(pa, pb))
    return out


def method_report(y_true, y_pred, labels=SENT_LABELS):
    from sklearn.metrics import classification_report, confusion_matrix
    rep = classification_report(y_true, y_pred, labels=labels, output_dict=True, zero_division=0)
    return dict(n=len(y_true), per_class={l: rep[l] for l in labels},
                macro_f1=rep["macro avg"]["f1-score"], accuracy=sum(a == b for a, b in zip(y_true, y_pred)) / len(y_true),
                confusion_matrix=dict(labels=labels, rows_true_cols_pred=confusion_matrix(y_true, y_pred, labels=labels).tolist()))


def main(argv=None):
    argv = argv or []
    key, ratings, missing = load_ratings()
    if missing:
        raise SystemExit(f"{len(missing)} ratings missing; evaluation not run (e.g. {missing[:5]}).")
    if not argv or argv[0] == "agreement":
        res = agreement(key, ratings)
        (BASE / "agreement_report.json").write_text(json.dumps(res, indent=2) + "\n")
        print(json.dumps(res, indent=2))
    elif argv[0] == "methods":
        adj_path = BASE / "adjudication.csv"
        if not adj_path.exists():
            raise SystemExit("adjudication.csv missing: adjudicate disagreements first.")
        final = defaultdict(dict)
        for r in csv.DictReader(adj_path.open(encoding="utf-8")):
            final[r["item_id"]][r["question"]] = r["final_label"]
        for i, k in key.items():   # agreed items need no adjudication
            ra, rb = ratings[i][k["rater_a"]], ratings[i][k["rater_b"]]
            for q in QUESTIONS:
                if ra[q] == rb[q] and q not in final[i]:
                    final[i][q] = ra[q]
        print(json.dumps(dict(items_with_final_sentiment=sum("Q3_sentiment_toward_target" in v for v in final.values()),
                              note="Join method annotations by document_id and target, evaluation split only, once."),
                         indent=2))
