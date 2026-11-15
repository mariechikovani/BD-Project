"""
    python src/run_text_pipeline.py whale-hourly
"""
import gzip
import json
import re

import pandas as pd

from . import config

RAW = config.ROOT / "data/raw/social/telegram/whale_alert_io/messages.jsonl.gz"
OUT = config.ROOT / "data/processed/text/sentiment-v2"
MIN_USD, MAX_USD = 50_000_000, 10_000_000_000
ALERT = re.compile(r"([\d,.]+) #(\w+) \(([\d,]+) USD\) (transferred|minted|burned)(?: from (.+?) to (.+?))?(?: at (.+))?$")
ASSETS = {"BTC": "BTC", "ETH": "ETH", "USDT": "stablecoin", "USDC": "stablecoin", "BUSD": "stablecoin",
          "PYUSD": "stablecoin", "DAI": "stablecoin", "TUSD": "stablecoin", "FDUSD": "stablecoin",
          "USDP": "stablecoin"}
EXCHANGES = {"coinbase", "binance", "binanceus", "bitfinex", "kraken", "bitstamp", "okex", "okx", "robinhood",
             "htx", "huobi", "bybit", "gemini", "cryptocom", "bitso", "gateio", "upbit", "bitget", "bitvavo",
             "kucoin", "bithumb", "deribit", "coinbene", "coincheck", "mexc", "poloniex", "bittrex"}


def is_exchange(side):
    return bool(side) and any(t.lower() in EXCHANGES for t in re.findall(r"#(\w+)", side))


def parse(m):
    first = (m.get("text") or "").split("\n")[0].replace("🚨", "").replace("💵", "").replace("🔥", "").strip()
    x = ALERT.search(first)
    if not x or x.group(2) not in ASSETS:
        return None
    usd = float(x.group(3).replace(",", ""))
    action, src, dst = x.group(4), x.group(5), x.group(6)
    to_ex, from_ex = is_exchange(dst), is_exchange(src)
    return dict(doc_id=f"telegram:whale_alert_io:{m['message_id']}", published_at_utc=m["published_at_utc"],
                coin=x.group(2), asset=ASSETS[x.group(2)], action=action, usd=usd,
                from_side=src, to_side=dst, to_exchange=to_ex and not from_ex,
                from_exchange=from_ex and not to_ex)


def main(argv=None):
    rows = [p for p in (parse(json.loads(l)) for l in gzip.open(RAW, "rt", encoding="utf-8")) if p]
    d = pd.DataFrame(rows)
    d["published_at_utc"] = pd.to_datetime(d.published_at_utc, utc=True)
    d = d[(d.published_at_utc >= "2023-01-01") & (d.published_at_utc < "2026-01-01") & d.usd.between(MIN_USD, MAX_USD)]
    d["hour_utc"] = d.published_at_utc.dt.floor("h")
    d["usd_to_exchange"] = d.usd.where(d.to_exchange, 0.0)
    d["usd_from_exchange"] = d.usd.where(d.from_exchange, 0.0)
    d["usd_minted"] = d.usd.where(d.action == "minted", 0.0)
    d["usd_burned"] = d.usd.where(d.action == "burned", 0.0)
    d.sort_values("published_at_utc").to_csv(OUT / "whale_alerts.csv.gz", index=False,
                                              date_format="%Y-%m-%dT%H:%M:%SZ")

    hourly = d.groupby(["hour_utc", "asset"]).agg(
        n_alerts=("doc_id", "size"), usd_total=("usd", "sum"), usd_to_exchange=("usd_to_exchange", "sum"),
        usd_from_exchange=("usd_from_exchange", "sum"), usd_minted=("usd_minted", "sum"),
        usd_burned=("usd_burned", "sum")).reset_index()
    hourly["net_to_exchange_usd"] = hourly.usd_to_exchange - hourly.usd_from_exchange
    hourly["period"] = hourly.hour_utc.lt(pd.Timestamp("2025-01-01", tz="UTC")).map(
        {True: "development", False: "holdout_2025"})
    hourly.to_csv(OUT / "whale_hourly.csv.gz", index=False, date_format="%Y-%m-%dT%H:%M:%SZ")
    print(f"alerts: {len(d):,} | hourly: {len(hourly):,} rows")
    print(d.groupby(["asset", d.hour_utc.dt.year]).size().unstack(fill_value=0))
