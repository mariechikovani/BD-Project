
# Financial Data Processing

## 1. Dataset Overview
The data was collected from Yahoo Finance using yfinance Python library. 
The financial data used in this project is extracted from 4 assets: Apple (AAPL), Microsoft (MSFT), NVIDIA (NVDA) and SPY.
The original dataset contains 800 trading observations per stock with a total of 3200 observations. The main study period is 2023 to 2025 and additional historical data from November 2022 supports the calculations. 

## 2. Data Cleaning

The column names were standardized for better comparison, all the trading dates were converted into a consistent format. All four stocks were combined into one dataset, and we checked for missing values, duplicate observations and invalid data. We also removed the capital_gains column because it was not needed for this analysis. 

## 3. Feature Engineering

Daily returns were calculated using adjusted closing prices, volatility was measured using a 20-trading-day window and we created available_at_utc to ensure only the information available before a prediction is used. 

## 4. Data Validation

The final dataset contained 3200 rows and 14 columns. There were no duplicate ticker-date observations. Each stock had one missing daily return and 20 missing volatility values at the beginning of the dataset which were expected as the calculations needed past observations. 
There were no missing availability timestamps and the rolling volatility calculations were all correct. 

## 5. Output Files

The financial processing produced two files:

- `data/processed/financial/equity_daily_clean.csv` — Cleaned financial dataset.
- `data/processed/financial/equity_features.csv` — Financial dataset with additional features.
- `data/processed/financial/equity_weekly_features.csv` and `equity_biweekly_features.csv` — Weekly and bi-weekly returns and volatility per stock (`python src/weekly_financial_features.py`).

A weekly row at Monday 00:00 UTC uses only sessions with `available_at_utc` up to that time: the return is the latest adjusted close against the one available a week (or two weeks) earlier, and the volatility is the standard deviation of the daily returns that became available inside the period.

## 6. Integration With the Rest of the Project

The available_at_utc was used to prevent future information from entering predictions. This column used the midnight UTC on the day after each trading session as the assumed time. It is a conservative assumption rather than the exact time the information was published. 

For the exploratory analysis, we used 2023-2024 for development and saved 2025 for final testing. 
