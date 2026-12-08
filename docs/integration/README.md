# Integration and PostgreSQL Architecture

## Scope and Data Model

This integration joins the processed cryptocurrency, equity and text sources
for daily, weekly and bi-weekly prediction rows in the midterm resubmission.
The isolated PostgreSQL schema contains 13 base tables and 11 views. It
preserves the existing daily flow and adds four period views:

- `integrated_weekly_predictors`
- `integrated_weekly_dataset`
- `integrated_biweekly_predictors`
- `integrated_biweekly_dataset`

The period source tables are `crypto_period_targets`,
`equity_period_features` and `text_period_features`. Their primary keys include
`frequency`; period joins also include frequency so that a weekly row cannot
match a bi-weekly record at the same timestamp.

## Prediction Boundaries and Joins

- **Daily:** prediction boundaries are UTC midnights. Equity context is limited
  to observations available by the boundary. Daily text retains its existing
  `[t - 1 day, t)` window.
- **Weekly:** Monday 00:00 UTC, every 7 days, beginning 2023-01-09.
- **Bi-weekly:** Monday 00:00 UTC, every 14 days, beginning 2023-01-16.

For period data, crypto and text join on `(frequency, asset,
prediction_time_utc)`; equity joins on `(frequency, prediction_time_utc)`.
These are exact timestamp matches, not as-of joins. The crypto period class is
authoritative; the equity and text period values are validated against the
boundary date. All equity session dates precede their prediction boundaries.

## Predictors, Metadata and Outcomes

The period predictor views contain 52 columns. The final dataset views append
`target_end_utc`, `future_price` and `target`, for 55 columns. The daily
predictor views similarly remain separate from future crypto outcomes.

`period`, `text_coverage`, asset identifiers and prediction timestamps are
metadata, not automatically selected model features. A modelling workflow
should explicitly select permitted predictor columns and exclude all future
outcome fields.

The `crosses_into_2025` crypto class remains separate. These rows start in
development but their target horizon enters the 2025 holdout; excluding them
from development modelling avoids target-window leakage across the split.
They remain in integrated output for explicit boundary inspection.

Unlabelled or missing sentiment remains SQL `NULL` and keeps its
`text_coverage` indicator. It is not replaced with zero or interpreted as
neutral sentiment.

Integration validation verifies row/key coverage, timestamps, classifications,
constraints, target separation and source-to-export matching. It does not
independently establish sentiment-label accuracy or the correctness of upstream
feature engineering.

## Verified Dimensions

| Dataset | Rows | BTC | ETH | Columns |
| --- | ---: | ---: | ---: | ---: |
| Daily | 2,192 | 1,096 | 1,096 | 70 |
| Weekly | 312 | 156 | 156 | 55 |
| Bi-weekly | 156 | 78 | 78 | 55 |

| Frequency | Asset | Development | Crosses into 2025 | Holdout 2025 |
| --- | --- | ---: | ---: | ---: |
| Weekly | BTC | 103 | 1 | 52 |
| Weekly | ETH | 103 | 1 | 52 |
| Bi-weekly | BTC | 51 | 1 | 26 |
| Bi-weekly | ETH | 51 | 1 | 26 |

The predictor/final period view widths are respectively 52/55 columns for each
frequency. Exact detailed validation results and dump fingerprint are in
`validation_summary.md`.

## Reproducible Inputs and Deliverables

The required period source paths are:

- `data/processed/crypto/crypto_weekly_targets.csv`
- `data/processed/crypto/crypto_biweekly_targets.csv`
- `data/processed/financial/equity_weekly_features.csv`
- `data/processed/financial/equity_biweekly_features.csv`
- `data/processed/text/text-expansion-1.0/exports/weekly_text_features.csv`
- `data/processed/text/text-expansion-1.0/exports/biweekly_text_features.csv`

Daily loader inputs are the equity files `equity_daily_clean.csv` and
`equity_features.csv` in `data/processed/financial/`, the crypto files
`crypto_daily_clean.csv` and `crypto_targets.csv` in
`data/processed/crypto/`, plus `data/output/handover/sentiment_handover.zip`.
The archive provides `text_documents.csv`, `text_document_targets.csv`,
`text_sentiment_annotations.csv`, `text_daily_features.csv` and
`text_daily_social.csv`.

The source CSVs and sentiment handover ZIP are tracked in Git. The daily
integrated CSV is tracked; weekly and bi-weekly integrated CSVs are generated
by `src/export_integrated_dataset.py` and are output deliverables. The related
tracked JSON summaries are `data/output/handover/counts.json` and
`data/processed/text/text-expansion-1.0/exports/export_summary.json`. There is
no period integration JSON output. SQL deliverables are `database/schema.sql`,
`database/integration.sql` and `database/validation.sql`; the custom-format
database dump is `database/bd_project.dump`.

Database dependencies are listed in `database/requirements.txt` and are kept
separate from the empty root requirements manifest under the existing
workstream convention. PostgreSQL 16.15 was used for the verified build.
Setup, export, backup and restoration commands are in `database/README.md`;
all documented psql setup and validation commands enable `ON_ERROR_STOP=1`.
Build and restore only into verified unused, isolated midterm databases. Never
overwrite or drop the Part 2 `bd_project` database.

## Diagrams

The existing [architecture diagram](architecture_diagram.png) and
[ER diagram](er_diagram.png) need to be updated to show the period-level
integration. They are intentionally left unchanged for Marie to update for the
report.
