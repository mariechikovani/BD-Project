# Integration and PostgreSQL Architecture

## Overview

This part of the project combines the processed cryptocurrency and financial datasets into a structured PostgreSQL database and creates the daily dataset used for modelling.

The integration currently connects:

- BTC and ETH cryptocurrency data
- AAPL, MSFT and NVDA equity data
- SPY as a market benchmark

The sentiment component will be added once the final reviewed text dataset is available.

The main objective is to make sure that all datasets are connected using a consistent prediction boundary, while preventing future information from entering the predictor data.

## PostgreSQL Structure

PostgreSQL is used to store the structured financial and cryptocurrency data because the datasets have clear relationships and require reliable joins, constraints and duplicate prevention.

The main tables are:

- `assets`
- `equity_observations`
- `equity_features`
- `crypto_observations`
- `crypto_targets`
- `text_event_references`

The `assets` table provides a common identifier for all assets used in the project.

Equity observations and features are stored separately so that the original market observations remain distinct from calculated features such as daily return, volatility and availability time.

Crypto observations are also separated from future target values. This helps keep information available at prediction time separate from future outcomes.

## Daily Prediction Boundary

The integration uses a daily prediction boundary of:

`00:00 UTC`

Crypto is used as the base of the integration because it trades continuously and has a completed daily observation available at each prediction boundary.

A crypto candle can only be used when:

`period_end_utc <= prediction_time_utc`

For equities, the latest observation is selected only when:

`available_at_utc <= prediction_time_utc`

This prevents equity information from being used before it would actually have been available.

## Equity Market Closures

Equity markets do not trade every day, while crypto trades continuously.

For weekends and market holidays, the most recent available equity observation is carried forward instead of creating a new return for a day when the market was closed.

The age of the carried-forward observation is stored using:

- `aapl_session_age_days`
- `msft_session_age_days`
- `nvda_session_age_days`
- `spy_session_age_days`

This makes the market closure treatment explicit in the final dataset.

## Integration Views

Three PostgreSQL views are used in the integration process.

### `crypto_prediction_base`

Creates the base prediction rows using completed BTC and ETH observations.

Each row represents one crypto asset at one daily prediction boundary.

### `integrated_daily_predictors`

Adds the latest available AAPL, MSFT, NVDA and SPY information to each crypto prediction row.

Only information available at or before the prediction boundary is included.

The view contains 2192 rows:

- 1096 BTC rows
- 1096 ETH rows

### `integrated_daily_dataset`

Adds the future crypto outcome variables required for modelling and evaluation.

These include:

- `future_price_1d`
- `future_price_7d`
- `future_price_30d`
- `target_1d`
- `target_7d`
- `target_30d`

The outcome variables are attached only after the predictor dataset has been constructed.

## Target Leakage Prevention

Predictor construction and target information are intentionally separated.

The predictor view only contains information that was available by the corresponding prediction boundary.

Future cryptocurrency prices and target returns remain in `crypto_targets` during predictor construction and are added only to the final modelling dataset.

This prevents future information from influencing the predictor variables.

## Final Integrated Dataset

The final dataset is exported to:

`data/integrated/integrated_daily_dataset.csv`

It contains:

- 2192 rows
- 39 columns
- 1096 BTC observations
- 1096 ETH observations

The first part of the dataset contains crypto and financial predictor variables.

The final columns contain future timestamps, future prices and target returns used as modelling outcomes.

## Sentiment and MongoDB

The sentiment pipeline is designed separately because text data is better suited to MongoDB.

Full reviewed text documents will remain in MongoDB.

PostgreSQL contains the `text_event_references` table, which is designed to store structured references to those documents using stable `mongo_document_id` values.

Once the final sentiment dataset is available, eligible text records will be linked to the daily prediction dataset.

For a text record to be used, its publication time must precede the prediction boundary.

Text records will also be aggregated before being joined to the daily dataset so that multiple documents do not multiply the number of prediction rows.

Missing sentiment data will remain distinguishable from neutral sentiment.

## Validation

The integration was checked for:

- correct source row counts
- correct table relationships
- UTC timestamp alignment
- duplicate prediction rows
- missing equity context
- weekend and holiday handling
- separation of predictors and future outcomes
- final dataset completeness
- PostgreSQL backup and restoration

The detailed results are available in:

`docs/integration/validation_summary.md`

## Reproducibility

The database can be recreated using the SQL and Python files stored in the repository.

Main files:

- `database/schema.sql`
- `database/integration.sql`
- `database/validation.sql`
- `src/load_postgres.py`
- `src/export_integrated_dataset.py`

A tested PostgreSQL backup is also available at:

`database/bd_project.dump`

Setup, loading and restoration instructions are documented in:

`database/README.md`