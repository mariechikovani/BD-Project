from pathlib import Path
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]

INPUT_PATH = PROJECT_ROOT / "data" / "processed" / "financial" / "equity_daily_clean.csv"

df = pd.read_csv(INPUT_PATH, parse_dates=["session_date"])

print("Financial dataset loaded successfully!")
print("Rows and columns:", df.shape)
print("\nColumns:", df.columns.tolist())
print("\nObservations per stock:")
print(df.groupby("ticker").size())

df = df.sort_values(["ticker", "session_date"]).reset_index(drop=True)

df["daily_return"] = (
    df.groupby("ticker")["adj_close"].pct_change(fill_method=None)
)

print("\nDaily stock returns:")
print(
    df.groupby("ticker")[["session_date", "adj_close", "daily_return"]]
      .head(5)
      .to_string(index=False)
)


df["volatility_20d"] = (
    df.groupby("ticker")["daily_return"]
    .transform(lambda x: x.rolling(window=20, min_periods=20).std())
)


print("\n20-day rolling volatility:")
for ticker, group in df.groupby("ticker"):
    print(f"\n{ticker}")
    print(
        group[["session_date", "daily_return", "volatility_20d"]]
        .iloc[18:23]
        .to_string(index=False)
    )


print("\nVolatility validation:")

for ticker, group in df.groupby("ticker"):
    stock = group.reset_index(drop=True)

    manual_vol = stock.loc[1:20, "daily_return"].std()
    calculated_vol = stock.loc[20, "volatility_20d"]

    print(ticker, "Match:", abs(manual_vol - calculated_vol) < 1e-10)


df["available_at_utc"] = (
    df["session_date"] + pd.Timedelta(days=1)
).dt.tz_localize("UTC")


print("\nFinancial data availability:")
print(
    df[["ticker", "session_date", "available_at_utc"]]
    .head(5)
)


OUTPUT_DIR = PROJECT_ROOT / "data" / "processed" / "financial"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

output_path = OUTPUT_DIR / "equity_features.csv"

df.to_csv(output_path, index=False)

print("\nFinancial features saved successfully!")
print("File:", output_path)
print("Final shape:", df.shape)


saved_df = pd.read_csv(output_path)

print("\nFinal features validation:")

print("Dataset shape:", saved_df.shape)

print(
    "Duplicate ticker-date records:",
    saved_df.duplicated(["ticker", "session_date"]).sum()
)

print("\nMissing daily returns per stock:")
print(
    saved_df.groupby("ticker")["daily_return"]
    .apply(lambda x: x.isna().sum())
)

print("\nMissing volatility values per stock:")
print(
    saved_df.groupby("ticker")["volatility_20d"]
    .apply(lambda x: x.isna().sum())
)

print(
    "\nMissing availability timestamps:",
    saved_df["available_at_utc"].isna().sum()
)