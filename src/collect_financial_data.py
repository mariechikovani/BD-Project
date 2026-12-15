"""
    python src/collect_financial_data.py            # writes only the files that are missing
    python src/collect_financial_data.py --overwrite

Downloads daily prices for AAPL, MSFT, NVDA and SPY from Yahoo Finance (yfinance, free,
no key) with the settings recorded in data/raw/financial/collection_log.csv:
1 November 2022 to 10 January 2026 (end date exclusive), interval 1d,
auto_adjust=False (keeps both Close and Adj Close) and actions=True (dividends and splits).

Existing files are kept unless --overwrite is given, so a re-run cannot silently replace
the data the reported results were computed on. Yahoo may revise past adjusted prices,
so after an overwrite compare the new log with the old one.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = REPO_ROOT / "data" / "raw" / "financial"
TICKERS = ["AAPL", "MSFT", "NVDA", "SPY"]
START, END = "2022-11-01", "2026-01-10"
COLUMNS = ["Open", "High", "Low", "Close", "Adj Close", "Volume", "Dividends", "Stock Splits"]


def download(ticker):
    import yfinance as yf

    df = yf.Ticker(ticker).history(start=START, end=END, interval="1d", auto_adjust=False, actions=True)
    df = df.reindex(columns=COLUMNS)
    df.index.name = "Date"
    return df


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    overwrite = "--overwrite" in argv
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    log = []
    for ticker in TICKERS:
        path = RAW_DIR / f"{ticker}.csv"
        if path.exists() and not overwrite:
            print(f"{ticker}: kept existing {path.relative_to(REPO_ROOT)}")
            continue
        df = download(ticker)
        status = "success" if len(df) and df.index.is_unique else "check"
        df.to_csv(path)
        log.append(dict(ticker=ticker, provider="Yahoo Finance via yfinance",
                        retrieved_at_utc=datetime.now(timezone.utc).isoformat(), download_start=START,
                        download_end=END, interval="1d", auto_adjust=False, actions=True, rows=len(df),
                        status=status))
        print(f"{ticker}: {len(df)} rows -> {path.relative_to(REPO_ROOT)} ({status})")
    if log:
        log_path = RAW_DIR / "collection_log.csv"
        old = pd.read_csv(log_path) if log_path.exists() else pd.DataFrame()
        new = pd.DataFrame(log)
        if len(old):
            old = old[~old.ticker.isin(new.ticker)]
        pd.concat([old, new]).sort_values("ticker").to_csv(log_path, index=False)


if __name__ == "__main__":
    main()
