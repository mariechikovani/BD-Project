# Sentiment pilot (company headlines)

This is my first sentiment model. It labels news headlines about Apple,
Microsoft and NVIDIA as positive, negative, neutral or unclear, using TF-IDF
and logistic regression. The text pipeline now only uses it for company news;
crypto sentiment comes from the local model (see `docs/text/README.md`).

## Labels

1. Each of us labelled a sample of the headlines by hand. Our labels agreed.
2. An AI model then labelled all 177 headline–company pairs, and I approved
   them on 2026-10-15.

The labels are in `data/approved_labels.csv`. Our hand labels from step 1 are
not in the repo.

## Run

Use the `bd-sentiment` environment (see `docs/text/README.md`).

```bash
# train and cross-validate (writes to a new folder, so the saved model is kept)
python sentiment_pilot/train.py --output sentiment_pilot/artifacts/new_run
python sentiment_pilot/train_masked.py --output sentiment_pilot/artifacts_masked/new_run

# label one headline with the saved model (from the team drive)
python sentiment_pilot/predict.py --target AAPL --preprocessing original \
  --headline "Apple beats earnings expectations"
```

`--target` is `AAPL`, `MSFT` or `NVDA`. The masked version hides company names,
to check the model is not just learning them.

## Results

| Model | Accuracy | Macro-F1 |
| --- | ---: | ---: |
| TF-IDF + logistic regression | 0.469 | 0.392 |
| Same, company names masked | 0.475 | 0.372 |
| Always guess the most common label | 0.418 | 0.147 |

Five-fold cross-validation, grouped by story. These scores show agreement with
the approved labels, not accuracy against an independent test set.

## Files

| File | What it is |
| --- | --- |
| `data/approved_labels.csv` | The 177 labels |
| `train.py`, `train_masked.py` | Training and cross-validation |
| `predict.py` | Label a new headline |
| `baseline_results/`, `masked_results/` | Saved scores and predictions |
| `artifacts/sentiment_baseline.joblib` | Saved model (team drive, not in Git) |
