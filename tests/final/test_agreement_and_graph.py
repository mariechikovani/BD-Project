import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import cohen_kappa_score

from pipeline_graph import TASKS, downstream, order
from text_pipeline.sentiment_v2_agreement import agreement, cohen_kappa, cut_sensitivity, fleiss_kappa, majority

ROOT = Path(__file__).resolve().parents[2]


def test_cohen_kappa_matches_sklearn():
    rng = np.random.default_rng(0)
    labels = ["negative", "neutral", "positive"]
    a = rng.choice(labels, 80)
    b = np.where(rng.random(80) < 0.7, a, rng.choice(labels, 80))
    assert np.isclose(cohen_kappa(a, b), cohen_kappa_score(a, b))


def test_fleiss_kappa_textbook_example():
    # Fleiss (1971) example as given on Wikipedia: 10 items, 14 raters, 5 categories, kappa = 0.210
    table = [[0, 0, 0, 0, 14], [0, 2, 6, 4, 2], [0, 0, 3, 5, 6], [0, 3, 9, 2, 0], [2, 2, 8, 1, 1],
             [7, 7, 0, 0, 0], [3, 2, 6, 3, 0], [2, 5, 3, 2, 2], [6, 5, 2, 1, 0], [0, 2, 2, 3, 7]]
    assert round(fleiss_kappa(table), 3) == 0.210


def test_majority_drops_ties():
    assert majority(pd.Series(["positive", "positive", "neutral"])) == "positive"
    assert pd.isna(majority(pd.Series(["positive", "neutral"])))


def test_agreement_report_on_made_up_labels():
    key = pd.DataFrame({"item": [1, 2, 3, 4], "sub_source": "x", "finbert_score": [0.9, -0.9, 0.0, 0.5],
                        "twitter_score": [0.5, -0.5, 0.1, -0.5], "score": [0.7, -0.7, 0.05, 0.0],
                        "model_label": ["positive", "negative", "neutral", "neutral"]})
    raters = pd.DataFrame({"R1": ["positive", "negative", "neutral", "positive"],
                           "R2": ["positive", "negative", "neutral", "neutral"],
                           "R3": ["positive", "negative", "positive", "neutral"]}, index=[1, 2, 3, 4])
    out, pairs, items = agreement(raters, key)
    assert out["n_items_with_majority"] == 4
    assert out["model_label_vs_majority"]["accuracy"] == 1.0
    assert len(pairs) == 3
    assert out["confusion_model_vs_majority"]["positive"]["positive"] == 1  # rows are the majority label
    assert out["spearman_vs_majority"]["score"] > 0.5
    cuts = cut_sensitivity(items)
    assert set(cuts.score) == {"score", "finbert_score", "twitter_score"}
    assert cuts.loc[(cuts.cut == 0.2) & (cuts.score == "score"), "accuracy"].item() == 1.0


def test_graph_is_ordered_and_complete():
    names = [t.name for t in order()]
    assert len(names) == len(set(names)) == len(TASKS)
    pos = {n: i for i, n in enumerate(names)}
    for t in TASKS:
        assert all(pos[n] < pos[t.name] for n in t.needs)
    assert "final_evaluation" in downstream(["sentiment_hourly"])
    for t in TASKS:
        script = t.command.split()[1]
        assert (ROOT / script).exists(), script


def test_airflow_dag_file_imports_without_airflow():
    spec = importlib.util.spec_from_file_location("dag", ROOT / "airflow/dags/bd_project_pipeline.py")
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
