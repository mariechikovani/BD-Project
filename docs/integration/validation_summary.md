# Database and Integration Validation Summary

## Environment and Isolation

The final midterm build uses PostgreSQL 16.15 in
`bd_project_midterm_resubmission_final`. The custom-format dump was restored
into the separate `bd_project_midterm_restore_final_verified_2` database and
validated there. The pre-existing `bd_project`, old midterm databases and prior
restore databases were not overwritten, dropped or rebuilt.

The restored schema has 13 base tables and 11 views. It contains no Part 2
`_v2` tables or views. The four period views are
`integrated_weekly_predictors`, `integrated_weekly_dataset`,
`integrated_biweekly_predictors` and `integrated_biweekly_dataset`.

## Prediction Timing and Key Validation

- Daily predictions use UTC midnight boundaries; daily text keeps its
  `[t - 1 day, t)` convention.
- Weekly prediction boundaries are Mondays at 00:00 UTC, every 7 days, from
  2023-01-09 through 2025-12-29.
- Bi-weekly prediction boundaries are Mondays at 00:00 UTC, every 14 days,
  from 2023-01-16 through 2025-12-29.
- Period joins include `frequency`. Crypto/text match on asset and exact
  `prediction_time_utc`; equity matches on exact `prediction_time_utc`. No
  as-of join is used.
- Prediction timestamps are constrained to the 2023–2025 study period. Future
  endpoints in January 2026 are permitted.
- Crypto target horizons are checked as exactly 604,800 or 1,209,600 elapsed
  seconds. Every equity session date precedes its prediction boundary.
- Crypto period classification is authoritative. Equity and text labels agree
  with their prediction boundary.

Automated validation reports zero duplicate keys, zero unmatched source keys,
zero missing crypto outcomes, and no missing daily equity context. Weekly and
bi-weekly source and integrated counts are checked per frequency and asset.

## Dataset Dimensions and Classifications

| Dataset | Rows | BTC | ETH | Columns | Duplicate keys | Missing outcomes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Daily | 2,192 | 1,096 | 1,096 | 70 | 0 | 0 |
| Weekly | 312 | 156 | 156 | 55 | 0 | 0 |
| Bi-weekly | 156 | 78 | 78 | 55 | 0 | 0 |

| Frequency | Asset | Development | Crosses into 2025 | Holdout 2025 |
| --- | --- | ---: | ---: | ---: |
| Weekly | BTC | 103 | 1 | 52 |
| Weekly | ETH | 103 | 1 | 52 |
| Bi-weekly | BTC | 51 | 1 | 26 |
| Bi-weekly | ETH | 51 | 1 | 26 |

The two predictor views each have 52 columns; the corresponding final dataset
views each have 55. Outcome fields `target_end_utc`, `future_price` and
`target` are absent from predictor views and appended only to final views.
`period`, `text_coverage`, asset identifiers and prediction timestamps are
metadata, not automatically selected model features. Crossover rows remain a
separate class because their target horizons cross into holdout; they are not
used for development modelling.

Missing/unlabelled sentiment values remain NULL and retain the coverage flag;
they are not converted to zero or neutral. These checks validate structural
integration, not sentiment accuracy or upstream feature correctness.

## Independent Export Checks

The period integration tests independently verify each crypto classification
from its prediction and target-end timestamps, exact schedules, target horizons,
expected output headers and asset-ID mapping. They recompute target returns
from `future_price / reference_price - 1` and compare every exported field
against an independent join of the original source CSVs.

The daily CSV is checked against its pre-change SHA-256:

`1062fbf08146ebbc62493c31212972308f8171ae345467a22d6aa2c2166f0048`

The exported daily CSV has the same SHA-256, so it remains byte-identical.
Both period exports matched an independent field-by-field source join.
`pytest -q` completed with **57 passed, 2 skipped**. The loader's stale-key
reconciliation was also exercised by inserting one out-of-source key into each
period table in the isolated build database; the next load reported and
removed all three stale rows and restored expected counts.

The two skips were expected environment conditions: the MongoDB test requires
`pymongo`, which is not installed in the selected test environment, and the
sentiment-pilot test requires a saved baseline that is Git-ignored and absent.

## Dump and Restore

The candidate dump is generated only after source-database SQL checks, export
validation and the full pytest suite pass. It is restored into the fresh
isolated test database, then `database/validation.sql` is run against the
restored copy:

```bash
pg_dump -Fc -d bd_project_midterm_resubmission_final \
  -f /tmp/bd_project_midterm_resubmission_candidate_final2.dump
createdb bd_project_midterm_restore_final_verified_2
pg_restore --exit-on-error -d bd_project_midterm_restore_final_verified_2 \
  /tmp/bd_project_midterm_resubmission_candidate_final2.dump
psql -d bd_project_midterm_restore_final_verified_2 -v ON_ERROR_STOP=1 \
  -f database/validation.sql
```

The restore database must be verified unused before `createdb`; never drop or
overwrite an existing database. The repository dump is replaced only after the
restore passes schema, constraint, view, count and Part 2 isolation checks.

Verified `database/bd_project.dump`:

- Size: **5,631,068 bytes**
- SHA-256: `bfe25c723ea15ac6d857e4411b917280ac1deb815a8e5d141f54a73fd558a254`
- Restored validation: **passed** with 13 base tables, 11 views, 2,192 daily
  rows, 312 weekly rows, 156 bi-weekly rows, revised volatility/horizon
  constraints, and no Part 2 `_v2` objects.

## Deliverable Inventory and Reproducibility

The six period source CSVs are:

- `data/processed/crypto/crypto_weekly_targets.csv`
- `data/processed/crypto/crypto_biweekly_targets.csv`
- `data/processed/financial/equity_weekly_features.csv`
- `data/processed/financial/equity_biweekly_features.csv`
- `data/processed/text/text-expansion-1.0/exports/weekly_text_features.csv`
- `data/processed/text/text-expansion-1.0/exports/biweekly_text_features.csv`

The integrated CSVs are `data/integrated/integrated_daily_dataset.csv`,
`data/integrated/integrated_weekly_dataset.csv` and
`data/integrated/integrated_biweekly_dataset.csv`. The daily CSV and six
period sources are tracked; period outputs are generated by the exporter. The
tracked JSON summaries relevant to the integration are
`data/output/handover/counts.json` and
`data/processed/text/text-expansion-1.0/exports/export_summary.json`. The
sentiment handover archive is `data/output/handover/sentiment_handover.zip`.
The SQL deliverables are `database/schema.sql`,
`database/integration.sql` and `database/validation.sql`.

Reproducible setup and source paths are documented in
`database/README.md`. The root `requirements.txt` remains unchanged;
database-specific dependencies are in `database/requirements.txt`.
`docs/integration/architecture_diagram.png` and
`docs/integration/er_diagram.png` need report updates but were intentionally
not regenerated or modified.
