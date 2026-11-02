# PostgreSQL Database

This folder contains the PostgreSQL schema, integration logic, validation queries, and database backup for the project.

## Database Structure

Database name: `bd_project`

Main tables:

- `assets`
- `equity_observations`
- `equity_features`
- `crypto_observations`
- `crypto_targets`
- `text_event_references`

Integration views:

- `crypto_prediction_base`
- `integrated_daily_predictors`
- `integrated_daily_dataset`

## 1. Create the Database

```bash
createdb bd_project
```

## 2. Create the Schema

```bash
psql bd_project -f database/schema.sql
```

This creates the relational tables, keys, constraints, and initial asset records.

## 3. Load the Structured Data

Run:

```bash
python src/load_postgres.py
```

Expected row counts:

| Table | Rows |
|---|---:|
| assets | 6 |
| equity_observations | 3200 |
| equity_features | 3200 |
| crypto_observations | 2376 |
| crypto_targets | 2192 |
| text_event_references | 0 |

The `text_event_references` table is currently empty and is reserved for later MongoDB sentiment/event integration.

## 4. Create the Integration Views

Run:

```bash
psql bd_project -f database/integration.sql
```

The integration uses a daily prediction boundary of `00:00 UTC`.

Important timing rules:

- Crypto candles are usable only after the candle has completed.
- Equity observations are usable only when `available_at_utc <= prediction_time_utc`.
- During weekends and market holidays, the latest available equity observation is carried forward.
- The age of carried-forward equity observations is recorded using `*_session_age_days`.
- Future crypto prices and returns are kept separate from predictors to avoid target leakage.

The final integrated dataset contains:

- 2192 total rows
- 1096 BTC rows
- 1096 ETH rows

## 5. Validation

Validation SQL is stored in:

`database/validation.sql`

Run:

```bash
psql bd_project -f database/validation.sql
```

Validated results include:

- 2192 integrated rows
- 1096 BTC rows
- 1096 ETH rows
- 0 duplicate prediction keys
- 0 missing equity-context rows
- Maximum carried-forward equity observation age of 4 days
- 0 missing target rows

## 6. Export the Integrated Dataset

Run:

```bash
python src/export_integrated_dataset.py
```

Output:

`data/integrated/integrated_daily_dataset.csv`

The exported dataset contains:

- 2192 rows
- 39 columns

Predictor variables appear first (1-30 columns). Future target timestamps, future prices, and target returns appear at the end of the dataset as outcome variables (31-39 columns).

## 7. PostgreSQL Backup

Create the PostgreSQL backup with:

```bash
pg_dump -Fc bd_project -f database/bd_project.dump
```

## 8. Restore the Database

Create a separate database:

```bash
createdb bd_project_restore
```

Restore the backup:

```bash
pg_restore -d bd_project_restore database/bd_project.dump
```

The backup was successfully tested by restoring it into a separate PostgreSQL database.

The restored database contained:

- All 6 tables
- All 3 integration views
- 6 asset rows
- 3200 equity observation rows
- 3200 equity feature rows
- 2376 crypto observation rows
- 2192 crypto target rows

After testing, the temporary database can be removed:

```bash
dropdb bd_project_restore
```

## Sentiment / MongoDB Integration

The PostgreSQL schema contains the `text_event_references` table for linking reviewed text/event records to MongoDB using stable `mongo_document_id` values.

The final sentiment dataset is not yet available.

When it becomes available:

- Full text remains stored in MongoDB.
- PostgreSQL stores structured references and validated sentiment fields.
- Text must precede the prediction boundary to be eligible for integration.
- Text records must be aggregated before joining to the daily dataset to prevent row multiplication.
- Missing sentiment data must not automatically be interpreted as neutral sentiment.