# Company-headline sentiment pilot

A small labelled set of company news headlines (Apple, Microsoft, NVIDIA) used to
train the first sentiment classifier: TF-IDF features with logistic regression.
The text pipeline still uses this classifier for company news only. Crypto
sentiment comes from the local language model (see `docs/text/README.md`).

## How the labels were made

1. **Team hand-labelling.** Each team member labelled a sample of the pilot
   headlines by hand as positive, negative, neutral or unclear, and the team
   compared the results. The team's labels agreed, so the team decided that
   AI-drafted labels could be used for the full pilot.
2. **AI drafts, approved by Jade.** An AI model then drafted a label, a
   confidence and a short reason for all 177 article–company pairs. Jade
   reviewed and approved them in bulk on 2026-10-15; no draft was changed.

`data/approved_labels.csv` records step 2 for every row: `ai_label`,
`ai_confidence`, `ai_reason`, `accepted_label`, `approval_method` ("AI-generated;
accepted in bulk by user in chat; not independent annotation"), `approved_by`
and `approval_date`. The team's hand labels from step 1 are not stored in this
repository.

## What the scores mean

| Run | Accuracy | Macro-F1 |
| --- | ---: | ---: |
| TF-IDF + logistic regression (`baseline_results/`) | 0.469 | 0.392 |
| Same, company names masked (`masked_results/`) | 0.475 | 0.372 |
| Always predict the most common label | 0.418 | 0.147 |

Five-fold cross-validation, grouped by story so that shared articles stay
together. The scores measure agreement with the approved AI labels. The
hand-labelling in step 1 checked that those labels were reasonable, but it is
not a separate test set, so these are not independent accuracy estimates. A
blind human-labelled test set is still needed before claiming general
performance.

## Files

| File | What it is |
| --- | --- |
| `data/approved_labels.csv` | 177 approved labels with the AI draft, reason and approval record |
| `train.py`, `train_masked.py` | Train and cross-validate the classifier (masked = company names hidden) |
| `predict.py` | Label new headlines with the saved model |
| `baseline_results/`, `masked_results/` | Saved scores and per-row cross-validation predictions |
| `artifacts/sentiment_baseline.joblib` | Saved model (not in Git; on the team drive) |
