# Integration and PostgreSQL Architecture

## Overview

This part of the project connects the processed cryptocurrency, financial and text datasets into one structured PostgreSQL database and produces the final daily dataset used for modelling.

The integration combines:

- BTC and ETH cryptocurrency data
- AAPL, MSFT and NVDA financial data
- SPY as a market benchmark
- BTC/ETH-specific sentiment features
- general cryptocurrency sentiment
- Musk and Trump social activity
- future cryptocurrency target variables

The main goal of the integration is to make sure that all sources follow the same daily prediction boundary and that no future information enters the predictor data.

## PostgreSQL Structure

PostgreSQL is used for the structured part of the project because the datasets have clear relationships and require reliable joins, constraints and duplicate prevention.

The main financial and crypto tables are:

- `assets`
- `equity_observations`
- `equity_features`
- `crypto_observations`
- `crypto_targets`

The text-related tables are:

- `text_event_references`
- `text_event_targets`
- `text_sentiment_annotations`
- `text_daily_features`
- `text_daily_social`

The `assets` table provides a common identifier for the financial and cryptocurrency assets used in the project.

Equity observations and features are stored separately so that the original market observations remain distinct from calculated variables such as daily returns, volatility and availability time.

Crypto observations are also kept separate from future targets. This keeps information available at prediction time separate from future outcomes.

The text tables follow a similar structure. Record-level documents, document-target relationships and sentiment annotations are stored separately, while the daily feature tables contain the aggregated signals used for modelling.

## MongoDB and Text References

The text pipeline uses MongoDB for the document-level text data.

PostgreSQL stores the structured information needed for integration and keeps the connection to the text records through stable `document_id` values.

This allows the project to keep the original document-oriented text structure in MongoDB while still using PostgreSQL for the combined analytical dataset.

## Daily Prediction Boundary

The full integration uses a daily prediction boundary of:

`00:00 UTC`

Crypto is used as the base of the daily integration because it trades continuously.

A completed crypto candle can be used once:

`period_end_utc <= prediction_time_utc`

For equities, an observation can only be used when:

`available_at_utc <= prediction_time_utc`

For the text pipeline, boundary `t` represents text published during:

`[t - 1 day, t)`

This means the text included at a prediction boundary was published before that boundary.

## Equity Market Closures

Equity markets do not trade every calendar day, while crypto trades continuously.

On weekends and market holidays, the most recent available equity observation is carried forward.

No new return is created for a day when the equity market was closed.

The age of the carried-forward observation is recorded using:

- `aapl_session_age_days`
- `msft_session_age_days`
- `nvda_session_age_days`
- `spy_session_age_days`

The maximum carried-forward age observed in the final dataset was 4 days.

## Text and Sentiment Integration

The sentiment handover was loaded into PostgreSQL from the outputs of the text pipeline.

The loaded text data contains:

- 130197 document references
- 62522 document-target relationships
- 17109 sentiment annotation rows
- 9503 daily text feature rows
- 1462 daily social feature rows

The main daily targets used in the crypto integration are:

- `BTC`
- `ETH`
- `crypto_general`

The original daily text features contain several rows for the same date and target because the data is divided by source, channel and content group.

These rows are aggregated before being joined to the crypto dataset so that the text integration does not multiply the number of prediction rows.

Three text feature groups are included in the final modelling dataset:

- BTC/ETH-specific daily sentiment
- general crypto sentiment
- Musk and Trump social activity

Missing or unprocessed text is not treated as neutral sentiment.

## Integration Views

The database uses several views to build the final analytical dataset.

### `crypto_prediction_base`

Creates the BTC and ETH prediction rows from completed crypto observations.

Each row represents one crypto asset at one daily prediction boundary.

### `integrated_daily_predictors`

Adds the latest available AAPL, MSFT, NVDA and SPY information to each crypto prediction row.

Only information available at or before the prediction boundary is included.

### `text_daily_target_aggregated`

Aggregates BTC- and ETH-specific daily text features into one row per boundary and target.

### `text_daily_general_aggregated`

Aggregates the `crypto_general` text features into one daily market-wide sentiment row.

### `text_daily_social_aggregated`

Combines the daily Musk and Trump social activity features into one row per prediction boundary.

### `integrated_daily_predictors_with_text`

Adds the aggregated sentiment and social features to the crypto and financial predictor dataset.

The row structure remains unchanged after the text join.

### `integrated_daily_dataset`

Adds the future cryptocurrency outcome variables used for modelling and evaluation.

These include:

- `future_price_1d`
- `future_price_7d`
- `future_price_30d`
- `target_1d`
- `target_7d`
- `target_30d`

The future outcome variables are attached only after the predictor dataset has already been created.

## Development and Holdout Coverage

The text pipeline marks the 2023–2024 period as:

`development`

Daily text features are available for the development period from 2 January 2023 through 31 December 2024.

The handover also contains the 1 January 2025 boundary marked as:

`holdout_2025_exclude_from_development_modelling`

The remaining 2025 prediction rows do not contain daily text features in the current handover.

These rows remain in the final dataset with missing text fields rather than being filled with neutral or zero sentiment.

In the final integrated dataset:

- 1460 rows contain development-period text features
- 2 rows contain the available 2025 holdout boundary
- 730 rows do not contain daily text features

## Target Leakage Prevention

Predictor variables and future outcomes are kept separate throughout the integration.

`integrated_daily_predictors_with_text` contains only the crypto, financial and text information available at the relevant prediction boundary.

The future price and return variables remain separate until the final `integrated_daily_dataset` view is created.

This prevents future target information from entering the predictor construction.

## Final Integrated Dataset

The final exported dataset is stored at:

`data/integrated/integrated_daily_dataset.csv`

It contains:

- 2192 rows
- 70 columns
- 1096 BTC observations
- 1096 ETH observations
- 0 duplicate prediction keys
- 0 missing target rows

The dataset contains the crypto and financial predictors first, followed by the text and social features, while the future outcome variables are kept at the end.

## Validation

The integration was checked for:

- expected source row counts
- database relationships
- UTC timestamp alignment
- equity availability timing
- weekend and holiday handling
- duplicate prediction rows
- missing equity context
- text aggregation and coverage
- prevention of row multiplication after the text joins
- separation of predictors and future outcomes
- final dataset completeness
- PostgreSQL backup and restoration

Detailed validation results are stored in:

`docs/integration/validation_summary.md`

## Reproducibility

The database and integrated dataset can be recreated using the files stored in the repository.

Main files:

- `database/schema.sql`
- `database/integration.sql`
- `database/validation.sql`
- `src/load_postgres.py`
- `src/export_integrated_dataset.py`

A final PostgreSQL backup is stored at:

`database/bd_project.dump`

The final backup was restored into a separate test database and reproduced all 10 source tables, all 7 integration views and the expected final dataset row counts.

Database setup, loading and restoration instructions are documented in:

`database/README.md`

## Diagrams

### Architecture Diagram

The architecture diagram shows how the text, equity and crypto pipelines connect to MongoDB, PostgreSQL and the final integrated daily dataset.

![Project architecture](architecture_diagram.png)

### Entity–Relationship Diagram

The ER diagram shows the PostgreSQL tables, their fields and the relationships defined through the database schema.

![PostgreSQL ER diagram](er_diagram.png)