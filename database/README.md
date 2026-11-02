# PostgreSQL Database

This folder contains the PostgreSQL schema, integration logic, validation queries and database backup for the project.

## Database Structure

Database name:

`bd_project`

The main structured tables are:

- `assets`
- `equity_observations`
- `equity_features`
- `crypto_observations`
- `crypto_targets`
- `text_event_references`
- `text_event_targets`
- `text_sentiment_annotations`
- `text_daily_features`
- `text_daily_social`

The integration views are:

- `crypto_prediction_base`
- `integrated_daily_predictors`
- `text_daily_target_aggregated`
- `text_daily_general_aggregated`
- `text_daily_social_aggregated`
- `integrated_daily_predictors_with_text`
- `integrated_daily_dataset`

## 1. Create the Database

```bash
createdb bd_project
```

## 2. Create the Schema

Run:

```bash
psql bd_project -f database/schema.sql
```

This creates the relational tables, keys, constraints and initial asset records.

## 3. Load the Data

Run:

```bash
python src/load_postgres.py
```

The loader imports the processed equity, cryptocurrency and text/sentiment data into PostgreSQL.

Expected row counts:

| Table | Rows |
| --- | ---: |
| assets | 6 |
| equity_observations | 3200 |
| equity_features | 3200 |
| crypto_observations | 2376 |
| crypto_targets | 2192 |
| text_event_references | 130197 |
| text_event_targets | 62522 |
| text_sentiment_annotations | 17109 |
| text_daily_features | 9503 |
| text_daily_social | 1462 |

The text data is loaded from the sentiment handover produced by the text pipeline.

## 4. Create the Integration Views

Run:

```bash
psql bd_project -f database/integration.sql
```

The integration uses a daily prediction boundary of:

`00:00 UTC`

The main timing rules are:

- Crypto candles are used only once the candle has completed.
- Equity observations are used only when `available_at_utc <= prediction_time_utc`.
- On weekends and market holidays, the latest available equity observation is carried forward.
- The age of the carried-forward equity observation is recorded.
- Text features are aligned using `boundary_utc`.
- Text for boundary `t` represents content published in `[t - 1 day, t)`.
- Text features are aggregated before joining so that they do not create duplicate prediction rows.
- Missing text is not interpreted as neutral sentiment.
- Future cryptocurrency prices and target returns are attached only after the predictor dataset has been created.

The final dataset contains:

- 2192 rows
- 1096 BTC rows
- 1096 ETH rows

## 5. Run Validation Queries

Validation queries are stored in:

`database/validation.sql`

Run:

```bash
psql bd_project -f database/validation.sql
```

The validation checks include:

- source-table row counts
- equity feature relationships
- crypto observation and target relationships
- UTC timing
- text and sentiment row counts
- development and holdout text coverage
- duplicate daily text keys
- duplicate social keys
- prediction-row duplication
- missing equity context
- final target completeness

The final integration produced:

- 2192 integrated rows
- 1096 BTC rows
- 1096 ETH rows
- 0 duplicate prediction keys
- 0 missing equity-context rows
- 0 missing target rows
- 1460 development rows with text features
- 2 rows at the available 2025 holdout boundary
- 730 rows without daily text features

## 6. Export the Integrated Dataset

Run:

```bash
python src/export_integrated_dataset.py
```

Output:

`data/integrated/integrated_daily_dataset.csv`

The final exported dataset contains:

- 2192 rows
- 70 columns

The dataset includes cryptocurrency, financial, sentiment and social features.

Future timestamps, future prices and target returns are kept at the end of the dataset as modelling outcomes.

## 7. PostgreSQL Backup

Create the final PostgreSQL backup with:

```bash
pg_dump -Fc bd_project -f database/bd_project.dump
```

The repository contains the latest backup at:

`database/bd_project.dump`

## 8. Restore the Database

Create a separate database:

```bash
createdb bd_project_restore_test
```

Restore the backup:

```bash
pg_restore -d bd_project_restore_test database/bd_project.dump
```

The final backup was tested by restoring it into a separate PostgreSQL database.

The restored database reproduced:

- all 10 tables
- all 7 integration views
- all expected source row counts
- 2192 final integrated rows
- 1460 development rows with text features
- 2 rows at the available 2025 holdout boundary
- 730 rows without daily text features

After the restore test, the temporary database can be removed with:

```bash
dropdb bd_project_restore_test
```

## 9. MongoDB Connection

The original document-level text data is stored through the text pipeline in MongoDB.

PostgreSQL keeps the structured information required for integration and uses stable `document_id` values to link back to the corresponding text records.

This keeps the document-oriented text storage separate from the relational analytical dataset while still allowing the two systems to be connected.