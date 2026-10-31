"""Train a reproducible baseline on approved, AI-assisted sentiment labels."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import Pipeline

ROOT = Path(__file__).resolve().parent
LABELS = ['positive', 'negative', 'neutral', 'unclear']
TARGETS = {'AAPL': 'Apple', 'MSFT': 'Microsoft', 'NVDA': 'Nvidia'}
EXPERIMENT = 'company_names_masked'
PREPROCESSING = 'masked'
TEXT_FORMAT = 'Target company: TARGET_COMPANY. Headline: {headline with company name/ticker replaced by TARGET_COMPANY}'
DEFAULT_OUTPUT = 'artifacts_masked'
SEED = 42


def text_input(headline: str, ticker: str) -> str:
    """Include the named target without giving the classifier any label metadata."""
    import re
    pattern = r"\b(?:" + re.escape(TARGETS[ticker]) + "|" + re.escape(ticker) + r")\b"
    masked = re.sub(pattern, "TARGET_COMPANY", headline, flags=re.IGNORECASE)
    return f'Target company: TARGET_COMPANY. Headline: {masked}'


def make_pipeline() -> Pipeline:
    # A fresh vectorizer is fitted inside each training fold to avoid leakage.
    return Pipeline([
        ('tfidf', TfidfVectorizer(ngram_range=(1, 2), min_df=1,
                                max_features=10000, sublinear_tf=True)),
        ('classifier', LogisticRegression(class_weight='balanced', max_iter=2000,
                                           random_state=SEED)),
    ])


def scores(y_true, y_pred) -> dict:
    return {
        'accuracy': float(accuracy_score(y_true, y_pred)),
        'macro_f1': float(f1_score(y_true, y_pred, labels=LABELS,
                                  average='macro', zero_division=0)),
        'classification_report': classification_report(
            y_true, y_pred, labels=LABELS, output_dict=True, zero_division=0),
        'confusion_matrix': confusion_matrix(y_true, y_pred, labels=LABELS).tolist(),
        'confusion_matrix_order': LABELS,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=ROOT / 'data' / 'approved_labels.csv')
    parser.add_argument('--output', type=Path, default=ROOT / DEFAULT_OUTPUT)
    args = parser.parse_args()
    df = pd.read_csv(args.data, keep_default_na=False)
    needed = ['item_id', 'article_id', 'story_group_id', 'ticker', 'headline', 'accepted_label']
    if not set(needed).issubset(df.columns):
        raise ValueError(f'Missing required columns: {set(needed) - set(df.columns)}')
    if df[needed].eq('').any().any() or df['item_id'].duplicated().any():
        raise ValueError('Required values must be populated and Item IDs must be unique.')
    if not set(df['accepted_label']).issubset(LABELS):
        raise ValueError('Unexpected accepted label.')
    if not set(df['ticker']).issubset(TARGETS):
        raise ValueError('Unexpected company ticker.')
    if (df.groupby('article_id')['story_group_id'].nunique() > 1).any():
        raise ValueError('The same article must not belong to different story groups.')
    df = df.sort_values('item_id').reset_index(drop=True)
    x = np.array([text_input(r.headline, r.ticker) for r in df.itertuples()])
    y = df['accepted_label'].to_numpy()
    groups = df['story_group_id'].to_numpy()
    if min(df.groupby('accepted_label')['story_group_id'].nunique()) < 5:
        raise ValueError('Each class needs at least five story groups for this fixed design.')
    cv = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED)
    predictions = np.empty(len(df), dtype=object)
    dummy_predictions = np.empty(len(df), dtype=object)
    folds = np.zeros(len(df), dtype=int)
    fold_records = []
    for fold, (train, valid) in enumerate(cv.split(x, y, groups), start=1):
        train_groups, valid_groups = set(groups[train]), set(groups[valid])
        assert train_groups.isdisjoint(valid_groups), 'Story leakage detected'
        assert set(df.iloc[train].article_id).isdisjoint(df.iloc[valid].article_id)
        assert set(y[train]) == set(LABELS), 'A class is absent from a training fold'
        model = make_pipeline()
        model.fit(x[train].tolist(), y[train])
        predictions[valid] = model.predict(x[valid].tolist())
        dummy = DummyClassifier(strategy='most_frequent')
        dummy.fit(np.zeros((len(train), 1)), y[train])
        dummy_predictions[valid] = dummy.predict(np.zeros((len(valid), 1)))
        folds[valid] = fold
        record = {
            'fold': fold, 'train_rows': len(train), 'validation_rows': len(valid),
            'train_story_groups': len(train_groups), 'validation_story_groups': len(valid_groups),
            'overlapping_story_groups': 0,
            'validation_label_counts': df.iloc[valid].accepted_label.value_counts().to_dict(),
            'macro_f1': float(f1_score(y[valid], predictions[valid], labels=LABELS,
                                     average='macro', zero_division=0)),
        }
        fold_records.append(record)
        print(f'Fold {fold}: {len(train)} train / {len(valid)} validation; '
              f'macro-F1 {record["macro_f1"]:.3f}')
    assert (folds > 0).all(), 'Every observation needs one held-out prediction'
    metrics = {
        'meaning': 'Exploratory agreement with AI-generated labels accepted by Jade; '
                   'not independent human sentiment accuracy or financial prediction accuracy.',
        'design': 'Fixed baseline, five-fold stratified group cross-validation, no tuning.',
        'experiment': EXPERIMENT,
        'preprocessing': PREPROCESSING,
        'sample': {'observations': len(df), 'articles': int(df.article_id.nunique()),
                   'story_groups': int(df.story_group_id.nunique()),
                   'label_counts': df.accepted_label.value_counts().to_dict()},
        'random_seed': SEED,
        'input_sha256': hashlib.sha256(args.data.read_bytes()).hexdigest(),
        'versions': {'python': platform.python_version(), 'scikit_learn': sklearn.__version__,
                     'pandas': pd.__version__, 'numpy': np.__version__, 'joblib': joblib.__version__},
        'baseline': scores(y, predictions),
        'most_frequent_dummy': scores(y, dummy_predictions),
        'folds': fold_records,
        'limitations': [
            'Labels are AI-generated and bulk-approved, not blind independent human annotations.',
            '177 observations give uncertain estimates, especially for the unclear class.',
            'Related-story grouping may miss semantic links.',
            'This is grouped cross-validation across 2023–2024, not a chronological test.',
            'TF-IDF does not reliably understand sarcasm, negation or which company an event favours.',
            'Unweighted results describe the selected pilot, not all news or investor sentiment.',
            'Publication-time headline wording is unverified; no financial forecasting claim is made.',
            'Any later tuning using these scores requires a separate untouched final test.',
        ],
    }
    args.output.mkdir(parents=True, exist_ok=True)
    oof = df[['item_id', 'article_id', 'story_group_id', 'ticker', 'headline', 'accepted_label']].copy()
    oof['validation_fold'] = folds
    oof['model_prediction'] = predictions
    oof['dummy_prediction'] = dummy_predictions
    oof['agrees_with_approved_label'] = y == predictions
    oof.to_csv(args.output / 'cross_validation_predictions.csv', index=False)
    (args.output / 'metrics.json').write_text(json.dumps(metrics, indent=2), encoding='utf-8')
    final_model = make_pipeline()
    final_model.fit(x.tolist(), y)
    joblib.dump({'pipeline': final_model, 'target_names': TARGETS, 'labels': LABELS,
                 'training_rows': len(df), 'input_sha256': metrics['input_sha256'],
                 'label_origin': 'AI-generated; accepted in bulk by Jade',
                 'text_format': TEXT_FORMAT, 'preprocessing': PREPROCESSING, 'experiment': EXPERIMENT,
                 'versions': metrics['versions']}, args.output / 'sentiment_baseline.joblib')
    a, b = metrics['baseline'], metrics['most_frequent_dummy']
    report = f'''# Sentiment baseline: first run

These scores measure agreement with AI-generated labels accepted by Jade. They are not independent human accuracy estimates.

| Method | Accuracy | Macro-F1 |
| --- | ---: | ---: |
| TF-IDF + logistic regression | {a['accuracy']:.3f} | {a['macro_f1']:.3f} |
| Most-frequent-class baseline | {b['accuracy']:.3f} | {b['macro_f1']:.3f} |

Every row was predicted once by a model trained without its story group. The vectorizer was also fitted only on that fold's training rows. Five folds, seed 42, no tuning. Shared articles stayed together.

The saved model was subsequently refitted on all {len(df)} rows. Do not evaluate that fitted model on these same training rows and call it test accuracy.

Review `cross_validation_predictions.csv` to understand mistakes. Any decisions informed by those mistakes make this a development dataset. Collect a separate blind human-labelled test set before claiming general performance.

Unclear remains its own class. Confidence thresholds, model choice and how to handle ambiguity have not been tuned. All scores are unweighted pilot-sample metrics.
'''
    (args.output / 'results.md').write_text(report, encoding='utf-8')
    print(f'\nBaseline: macro-F1 {a["macro_f1"]:.3f}, accuracy {a["accuracy"]:.3f}')
    print(f'Dummy:    macro-F1 {b["macro_f1"]:.3f}, accuracy {b["accuracy"]:.3f}')
    print(f'Final model fitted on {len(df)} rows. Outputs: {args.output.resolve()}')


if __name__ == '__main__':
    main()
