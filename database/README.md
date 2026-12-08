# PostgreSQL Database

This directory contains the midterm-only PostgreSQL schema, integration views,
validation checks and custom-format backup. Do not overwrite or drop any
existing database. `bd_project` contains separate Part 2 work; build only into
a newly checked isolated midterm database.

The verified build for this resubmission is `bd_project_midterm_resubmission_final`.
The isolated restore verification used
`bd_project_midterm_restore_final_verified_2`.
Before creating either name, confirm it is absent. If it already exists, choose
another unused midterm-specific name; never drop or reuse it.

## Database Inventory

The midterm schema has 13 base tables:

- `assets`
- `equity_observations`
- `equity_features`
- `crypto_observations`
- `crypto_targets`
- `crypto_period_targets`
- `equity_period_features`
- `text_period_features`
- `text_event_references`
- `text_event_targets`
- `text_sentiment_annotations`
- `text_daily_features`
- `text_daily_social`

It has 11 views: `crypto_prediction_base`, `integrated_daily_predictors`,
`text_daily_target_aggregated`, `text_daily_general_aggregated`,
`text_daily_social_aggregated`, `integrated_daily_predictors_with_text`,
`integrated_daily_dataset`, `integrated_weekly_predictors`,
`integrated_weekly_dataset`, `integrated_biweekly_predictors` and
`integrated_biweekly_dataset`. The period predictor views omit future outcomes;
the final views append them.

## Source Files

The loader uses these daily source files:

- `data/processed/financial/equity_daily_clean.csv`
- `data/processed/financial/equity_features.csv`
- `data/processed/crypto/crypto_daily_clean.csv`
- `data/processed/crypto/crypto_targets.csv`
- `data/output/handover/sentiment_handover.zip`, containing
  `text_documents.csv`, `text_document_targets.csv`,
  `text_sentiment_annotations.csv`, `text_daily_features.csv` and
  `text_daily_social.csv`

The weekly and bi-weekly sources are:

- `data/processed/crypto/crypto_weekly_targets.csv`
- `data/processed/crypto/crypto_biweekly_targets.csv`
- `data/processed/financial/equity_weekly_features.csv`
- `data/processed/financial/equity_biweekly_features.csv`
- `data/processed/text/text-expansion-1.0/exports/weekly_text_features.csv`
- `data/processed/text/text-expansion-1.0/exports/biweekly_text_features.csv`

The six period CSVs, daily sources, handover ZIP and its `counts.json` summary
are tracked in Git. If any tracked input is unavailable in a clone, retrieve it
from the midterm branch rather than regenerating or editing teammate outputs.

## Dependencies and Runtime

The loader and exporter dependencies are pinned in
`database/requirements.txt` (`pandas==2.2.3` and `psycopg[binary]==3.3.6`);
`pytest==8.3.4` is used by the integration tests. PostgreSQL 16.15 was used for
the verified build and restore; Python 3.13.5 ran the loader and tests. The
shared root `requirements.txt` remains unchanged in accordance with the
repository's workstream-level dependency convention.

Install the database workstream dependencies with:

```bash
python -m pip install -r database/requirements.txt
```

## Create and Load an Isolated Database

Check that the proposed build database is unused:

```bash
psql -d postgres -v ON_ERROR_STOP=1 -Atc \
  "SELECT datname FROM pg_database WHERE datname = 'bd_project_midterm_resubmission_final';"
```

Proceed only if the query returns no rows. Then create the database and build
the schema from this branch:

```bash
createdb bd_project_midterm_resubmission_final
psql -d bd_project_midterm_resubmission_final -v ON_ERROR_STOP=1 \
  -f database/schema.sql
```

`schema.sql` is transactional and stops on errors. Use a fresh database when
applying schema changes: `CREATE TABLE IF NOT EXISTS` does not retrofit
constraints onto existing tables.

Load the tracked daily and period sources:

```bash
BD_PROJECT_DATABASE=bd_project_midterm_resubmission_final \
  python src/load_postgres.py
```

The loader validates source dimensions, BTC/ETH membership, period
classifications, finite numeric values, integer counts and exact key coverage.
It reconciles stale period keys and checks database counts and keys before the
loading transaction commits. Missing sentiment remains SQL `NULL`.

Create the integration views and run all automated SQL checks:

```bash
psql -d bd_project_midterm_resubmission_final -v ON_ERROR_STOP=1 \
  -f database/integration.sql
psql -d bd_project_midterm_resubmission_final -v ON_ERROR_STOP=1 \
  -f database/validation.sql
pytest -q
```

`integration.sql` rebuilds views in one transaction. If a statement fails,
`ON_ERROR_STOP` ends the psql script and the transaction rolls back.

## Boundary and Feature Semantics

- Daily predictions use each UTC midnight boundary. Equity context is the latest
  observation available by that boundary; text uses its existing daily
  `[t - 1 day, t)` window.
- Weekly predictions are Monday 00:00 UTC boundaries, every 7 days, starting
  2023-01-09.
- Bi-weekly predictions are Monday 00:00 UTC boundaries, every 14 days, starting
  2023-01-16.
- Period joins are exact. `frequency` is part of every period-table join key;
  crypto and text additionally join on asset and `prediction_time_utc`, while
  equity joins on `frequency` and `prediction_time_utc`. No as-of join is used.
- Crypto's `period` classification is authoritative. A row whose future target
  crosses into 2025 is marked `crosses_into_2025`, not development, and is
  excluded from development modelling to prevent the target window from
  crossing the holdout boundary.
- `period`, `text_coverage`, asset identifiers and prediction timestamps are
  metadata, not automatically selected model features. Select predictor
  columns explicitly. Target endpoints, future prices and returns are outcomes
  and appear only in the final dataset views.
- Missing, unlabelled or uncovered sentiment remains missing; it is not
  interpreted as neutral and is not filled with zero. Coverage indicators are
  retained.
- Integration checks establish joins, boundaries, null preservation and
  outcome separation. They do not independently establish sentiment accuracy
  or correctness of upstream source/feature engineering.

## Validation and Exports

Expected integrated datasets:

| Dataset | Rows | BTC | ETH | Columns |
| --- | ---: | ---: | ---: | ---: |
| Daily | 2,192 | 1,096 | 1,096 | 70 |
| Weekly | 312 | 156 | 156 | 55 |
| Bi-weekly | 156 | 78 | 78 | 55 |

Per-asset period classifications:

| Frequency | Asset | Development | Crosses into 2025 | Holdout 2025 |
| --- | --- | ---: | ---: | ---: |
| Weekly | BTC and ETH | 103 each | 1 each | 52 each |
| Bi-weekly | BTC and ETH | 51 each | 1 each | 26 each |

After SQL validation succeeds, export all three datasets:

```bash
BD_PROJECT_DATABASE=bd_project_midterm_resubmission_final \
  python src/export_integrated_dataset.py
```

The exporter validates all three views before writing any CSV and uses
temporary files before replacing the output files. The daily output keeps its
existing CSV formatting.

Delivered CSV outputs:

- `data/integrated/integrated_daily_dataset.csv`
- `data/integrated/integrated_weekly_dataset.csv`
- `data/integrated/integrated_biweekly_dataset.csv`

The daily CSV is already tracked. The two period CSVs are generated by the
exporter from PostgreSQL; they are deliverables to track with the midterm
resubmission. The relevant tracked JSON files are
`data/output/handover/counts.json` and
`data/processed/text/text-expansion-1.0/exports/export_summary.json`. No
integration JSON output is generated. The relevant SQL deliverables are
`database/schema.sql`, `database/integration.sql` and `database/validation.sql`.

## Dump and Restore Verification

Only generate a candidate dump after the build database passes the full SQL,
pytest and CSV/source comparison checks. Restore to a second, verified unused
database name; do not overwrite or drop an existing database.

```bash
pg_dump -Fc -d bd_project_midterm_resubmission_final \
  -f /tmp/bd_project_midterm_resubmission_candidate.dump
psql -d postgres -v ON_ERROR_STOP=1 -Atc \
  "SELECT datname FROM pg_database WHERE datname = 'bd_project_midterm_restore_final_verified_2';"
```

Proceed only if the restore database query returns no rows:

```bash
createdb bd_project_midterm_restore_final_verified_2
pg_restore --exit-on-error -d bd_project_midterm_restore_final_verified_2 \
  /tmp/bd_project_midterm_resubmission_candidate.dump
psql -d bd_project_midterm_restore_final_verified_2 -v ON_ERROR_STOP=1 \
  -f database/validation.sql
```

Replace `database/bd_project.dump` with the candidate only after restoration,
schema/constraint inspection and all validation checks succeed. The verified
dump size and SHA-256 are recorded in
`docs/integration/validation_summary.md`.

Never point build, load, export, dump or restore commands at `bd_project`, the
Part 2 database, or an existing restore-test database.
