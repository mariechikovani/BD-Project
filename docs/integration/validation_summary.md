# Database Validation Summary

## 1. Purpose

This document summarizes the validation carried out on the PostgreSQL database and the daily integration layer.

The main checks focused on:

- source-data completeness
- table relationships and relational integrity
- timestamp and prediction-time alignment
- prevention of target leakage
- duplicate prevention
- handling of weekends and market holidays
- completeness of the final integrated dataset
- PostgreSQL backup and restoration

## 2. Source Table Validation

The PostgreSQL database currently contains the following validated row counts:

| Table | Rows |
| --- | ---: |
| `assets` | 6 |
| `equity_observations` | 3200 |
| `equity_features` | 3200 |
| `crypto_observations` | 2376 |
| `crypto_targets` | 2192 |
| `text_event_references` | 0 |

The `text_event_references` table is currently empty because the final reviewed sentiment dataset is still being prepared.

The remaining tables were loaded from the processed financial and crypto datasets already available in the project repository.

## 3. Equity Data Validation

The equity observations and equity features were joined using:

- `asset_id`
- `session_date`

The database contains:

- 3200 equity observation rows
- 3200 equity feature rows

For the equity data, the availability convention is:

`available_at_utc = 00:00 UTC on the day after the trading session`

This rule is used during the integration so that equity information is only included once it would have been available at the corresponding prediction time.

## 4. Crypto Data Validation

The cryptocurrency data contains:

- 2376 completed daily candle observations
- 2192 target rows

This corresponds to:

- 1188 BTC candle rows
- 1188 ETH candle rows
- 1096 BTC target rows
- 1096 ETH target rows

Crypto target rows were matched to the completed crypto observations using:

- `asset_id`
- `prediction_time_utc = period_end_utc`

The crypto reference price was also checked against the closing price of the completed candle at the prediction boundary.

## 5. UTC and Timing Validation

The full integration is based on a daily prediction boundary of:

`00:00 UTC`

During validation, PostgreSQL displayed timestamps using the Europe/Madrid timezone. This created an issue around daylight-saving-time changes when the original constraints used normal calendar-day intervals.

To avoid this problem, the timing constraints were changed to use exact elapsed time instead.

The validated durations are:

- 1 day = 86,400 seconds
- 7 days = 604,800 seconds
- 30 days = 2,592,000 seconds

This keeps the timing consistent in UTC regardless of changes between winter and summer time.

## 6. Daily Integration Validation

The crypto prediction rows are used as the base of the integrated dataset.

For every prediction boundary, the latest equity observation satisfying:

`available_at_utc <= prediction_time_utc`

is selected.

The resulting predictor dataset contains:

| Asset | Rows |
| --- | ---: |
| BTC | 1096 |
| ETH | 1096 |
| **Total** | **2192** |

The integration was also checked for duplicate or missing rows.

The validation confirmed:

- 2192 total integrated predictor rows
- 0 duplicate `(crypto_asset, prediction_time_utc)` keys
- 0 missing AAPL context rows
- 0 missing MSFT context rows
- 0 missing NVDA context rows
- 0 missing SPY context rows

This confirms that the equity joins did not remove or multiply any of the crypto prediction rows.

## 7. Weekends and Market Holidays

Crypto trades continuously, while equity markets do not operate every calendar day.

Because of this, on weekends and market holidays, the integration carries forward the most recent equity observation that was already available.

No artificial weekend or holiday equity returns are created.

Instead, the age of the most recent available equity session is recorded using:

- `aapl_session_age_days`
- `msft_session_age_days`
- `nvda_session_age_days`
- `spy_session_age_days`

The maximum carried-forward age observed in the integrated dataset was:

**4 days**

This reflects normal gaps caused by weekends and market holidays.

## 8. Target Leakage Prevention

Predictor variables and future outcome variables are kept separate during the integration process.

### `integrated_daily_predictors`

This view contains only information that was available at or before the prediction boundary.

### `integrated_daily_dataset`

This view adds the future outcome fields required for modelling and evaluation:

- `future_price_1d`
- `future_price_7d`
- `future_price_30d`
- `target_1d`
- `target_7d`
- `target_30d`

These future values are not included in the construction of the predictor dataset and are only attached afterwards as target variables.

## 9. Final Integrated Dataset

The final exported dataset contains:

- 2192 rows
- 39 columns
- 1096 BTC observations
- 1096 ETH observations
- 0 missing target rows

The exported file is stored at:

`data/integrated/integrated_daily_dataset.csv`

The dataset combines the processed crypto data with the latest available equity information at each prediction boundary.

## 10. PostgreSQL Backup and Restoration Test

A PostgreSQL custom-format backup was created:

`database/bd_project.dump`

The backup was then restored into a separate test database to confirm that the database could be reproduced successfully.

The restored database contained:

- all 6 PostgreSQL tables
- all 3 integration views
- 6 asset rows
- 3200 equity observation rows
- 3200 equity feature rows
- 2376 crypto observation rows
- 2192 crypto target rows

After the restoration was verified, the temporary test database was removed.

This confirms that the PostgreSQL database can be exported and recreated using the provided backup file.

## 11. Sentiment Integration Status

The PostgreSQL schema already includes the `text_event_references` table, which is intended to connect reviewed text and sentiment records from MongoDB using stable `mongo_document_id` values.

The final sentiment dataset is still pending.

Once the sentiment dataset is available:

- text records must have been published before the prediction boundary
- sentiment records must be aggregated before joining to the daily dataset
- the sentiment join must not create duplicate prediction rows
- missing sentiment must not automatically be treated as neutral sentiment
- full text will remain in MongoDB, while PostgreSQL will store the structured references and sentiment-related fields

## 12. Validation Result

The current PostgreSQL database and daily structured integration passed the implemented validation checks.

The processed financial and cryptocurrency data are correctly connected through the daily prediction boundary, with no duplicated prediction rows, no missing equity context and no use of future information in the predictor construction.

The structured integration is therefore ready for downstream modelling, while the sentiment component can be added later without changing the main database structure.