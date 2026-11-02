from pathlib import Path
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]

RAW_DIR = PROJECT_ROOT / "data" / "raw" / "financial"

TICKERS = ["AAPL", "MSFT", "NVDA", "SPY"]

all_stocks = []
for ticker in TICKERS:
    file_path = RAW_DIR / f"{ticker}.csv"

    df = pd.read_csv(file_path)

    print(f"\n{ticker}")
    print("Rows and columns:", df.shape)
    print(df.head(3))
    print("\nMissing values:")
    print(df.isnull().sum())

    print("Duplicate dates:", df["Date"].duplicated().sum())

    print("Date range:", df["Date"].iloc[0], "to", df["Date"].iloc[-1])
    df = df.rename(columns={
        "Open": "open",
        "High": "high",
        "Low": "low",
        "Close": "close",
        "Adj Close": "adj_close",
        "Volume": "volume",
        "Dividends": "dividends",
        "Stock Splits": "stock_splits",
        "Capital Gains": "capital_gains"
    })

    df["session_date"] = pd.to_datetime(
        df["Date"].str[:10],
        format="%Y-%m-%d"
    )

    df["ticker"] = ticker

    print("\nStandardized data:")
    print(df[["ticker", "session_date", "open", "close", "adj_close"]].head(3))
    all_stocks.append(df)


financial_data = pd.concat(all_stocks, ignore_index=True)

financial_data = financial_data.sort_values(
    ["ticker", "session_date"]
).reset_index(drop=True)

print("\nCombined financial dataset:")
print("Total rows and columns:", financial_data.shape)
print(financial_data.groupby("ticker").size())

print("\nMissing values in combined dataset:")
print(financial_data.isnull().sum())

print("\nDuplicate ticker-date combinations:")
print(
    financial_data.duplicated(
        subset=["ticker", "session_date"]
    ).sum()
)


spy_gains = financial_data.loc[
    financial_data["ticker"] == "SPY",
    "capital_gains"
]

print("\nSPY capital gains values:")
print(spy_gains.value_counts(dropna=False))

print("Non-zero capital gains observations:")
print((spy_gains != 0).sum())


financial_data = financial_data.drop(columns=["capital_gains"])

print("\nFinal dataset shape:", financial_data.shape)
print("\nRemaining missing values:")
print(financial_data.isnull().sum())


price_cols = ["open", "high", "low", "close", "adj_close"]

invalid_prices = (financial_data[price_cols] <= 0).any(axis=1)

invalid_ohlc = (
    (financial_data["low"] > financial_data["high"]) |
    (financial_data["open"] < financial_data["low"]) |
    (financial_data["open"] > financial_data["high"]) |
    (financial_data["close"] < financial_data["low"]) |
    (financial_data["close"] > financial_data["high"])
)

invalid_volume = financial_data["volume"] < 0

print("\nFinancial price validation:")
print("Invalid prices:", invalid_prices.sum())
print("Invalid OHLC relationships:", invalid_ohlc.sum())
print("Negative volume:", invalid_volume.sum())

PROCESSED_DIR = PROJECT_ROOT / "data" / "processed" / "financial"

PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

output_path = PROCESSED_DIR / "equity_daily_clean.csv"

financial_data.to_csv(output_path, index=False)

print("\nCleaned financial dataset saved to:")
print(output_path)