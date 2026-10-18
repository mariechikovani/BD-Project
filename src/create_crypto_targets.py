"""Step 3 of 3: build forward-return targets, run all checks, write the quality report.

Input : data/processed/crypto/crypto_daily_clean.csv
Output: data/processed/crypto/crypto_targets.csv
        docs/crypto/quality_report.md

Definitions
-----------
A prediction is made at a boundary t = 00:00 UTC on each calendar day
from 2023-01-01 to 2025-12-31 (inclusive), for each asset separately.

    P(t)              = close of the daily candle that ENDS at boundary t
                        (i.e. the candle that opened at t - 1 day)
    target_h(t)       = P(t + h days) / P(t) - 1,     h in {1, 7, 30}

Example: t = 2023-01-10 00:00 UTC
    reference price   = close of the 2023-01-09 candle
    1-day endpoint    = close of the 2023-01-10 candle (ends 2023-01-11 00:00)
    7-day endpoint    = close of the 2023-01-16 candle (ends 2023-01-17 00:00)
    30-day endpoint   = close of the 2023-02-08 candle (ends 2023-02-09 00:00)

Prices are looked up by EXACT timestamp within each asset, never by row shift,
so a missing day produces a blank target rather than a wrong one.

future_price_* and target_* are OUTCOMES. They must never be model inputs.

Usage (from the repository root):
    python src/create_crypto_targets.py
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
CLEAN_PATH = REPO_ROOT / "data" / "processed" / "crypto" / "crypto_daily_clean.csv"
OUT_PATH = REPO_ROOT / "data" / "processed" / "crypto" / "crypto_targets.csv"
REPORT_PATH = REPO_ROOT / "docs" / "crypto" / "quality_report.md"

HORIZONS = [1, 7, 30]
STUDY_START = pd.Timestamp("2023-01-01", tz="UTC")
STUDY_END = pd.Timestamp("2025-12-31", tz="UTC")
RAW_START = pd.Timestamp("2022-11-01", tz="UTC")
RAW_END = pd.Timestamp("2026-01-31", tz="UTC")
EXPECTED_ASSETS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT"}
EXPECTED_CANDLES_PER_ASSET = 1188
EXPECTED_TARGETS_PER_ASSET = 1096
# Spot-checked by hand in the report: start of study, a year boundary, late Dec 2025
VERIFY_DATES = ["2023-01-10", "2024-01-01", "2025-12-28"]

TARGET_COLUMNS = (
    ["asset", "symbol", "prediction_time_utc", "reference_price"]
    + [f"target_end_{h}d_utc" for h in HORIZONS]
    + [f"future_price_{h}d" for h in HORIZONS]
    + [f"target_{h}d" for h in HORIZONS]
)
TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def load_clean() -> pd.DataFrame:
    df = pd.read_csv(CLEAN_PATH)
    for col in ["candle_open_utc", "period_end_utc", "source_close_time_utc"]:
        df[col] = pd.to_datetime(df[col], utc=True)
    return df


def build_targets(clean: pd.DataFrame) -> pd.DataFrame:
    frames = []
    for asset, symbol in EXPECTED_ASSETS.items():
        candles = clean[clean["asset"] == asset]
        # close indexed by the boundary at which that candle is complete
        close_at_boundary = candles.set_index("period_end_utc")["close"]
        t = pd.date_range(STUDY_START, STUDY_END, freq="D", tz="UTC")
        out = pd.DataFrame({"asset": asset, "symbol": symbol, "prediction_time_utc": t})
        out["reference_price"] = close_at_boundary.reindex(t).values
        for h in HORIZONS:
            end = t + pd.Timedelta(days=h)
            out[f"target_end_{h}d_utc"] = end
            out[f"future_price_{h}d"] = close_at_boundary.reindex(end).values
            out[f"target_{h}d"] = out[f"future_price_{h}d"] / out["reference_price"] - 1
        frames.append(out)
    return pd.concat(frames, ignore_index=True)[TARGET_COLUMNS]


class Checks:
    """Collects pass/fail results; any failure makes the script exit non-zero."""

    def __init__(self) -> None:
        self.results: list[tuple[str, bool, str]] = []

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        self.results.append((name, bool(ok), detail))

    @property
    def failed(self) -> list[tuple[str, bool, str]]:
        return [r for r in self.results if not r[1]]


def run_checks(clean: pd.DataFrame, targets: pd.DataFrame) -> Checks:
    c = Checks()

    # --- Clean candles -------------------------------------------------------
    c.check("Exactly two assets in clean candles", set(clean["asset"]) == set(EXPECTED_ASSETS),
            f"found {sorted(clean['asset'].unique())}")
    c.check("Asset/symbol pairing is BTC-BTCUSDT and ETH-ETHUSDT",
            all(clean.loc[clean["asset"] == a, "symbol"].eq(s).all() for a, s in EXPECTED_ASSETS.items()))
    c.check("quote_currency is USDT everywhere", clean["quote_currency"].eq("USDT").all())
    c.check("Unique (asset, candle_open_utc)", not clean.duplicated(["asset", "candle_open_utc"]).any())
    for asset, g in clean.groupby("asset"):
        c.check(f"{asset}: candles sorted by date", g["candle_open_utc"].is_monotonic_increasing)
        full = pd.date_range(RAW_START, RAW_END, freq="D", tz="UTC")
        missing = full.difference(g["candle_open_utc"])
        c.check(f"{asset}: complete daily coverage 2022-11-01..2026-01-31", len(missing) == 0,
                f"{len(missing)} missing" + (f": {[d.date().isoformat() for d in missing[:10]]}" if len(missing) else ""))
        c.check(f"{asset}: {EXPECTED_CANDLES_PER_ASSET} candles", len(g) == EXPECTED_CANDLES_PER_ASSET, f"found {len(g)}")
    c.check("candle_open_utc at exactly 00:00 UTC",
            (clean["candle_open_utc"] == clean["candle_open_utc"].dt.normalize()).all())
    c.check("period_end_utc = candle_open_utc + 1 day",
            (clean["period_end_utc"] - clean["candle_open_utc"]).eq(pd.Timedelta(days=1)).all())
    gap = clean["period_end_utc"] - clean["source_close_time_utc"]
    c.check("source close time is within the final second before period_end_utc (ms and µs eras)",
            ((gap > pd.Timedelta(0)) & (gap <= pd.Timedelta(seconds=1))).all(),
            f"gap range {gap.min()} .. {gap.max()}")
    c.check("All prices positive", (clean[["open", "high", "low", "close"]] > 0).all().all())
    c.check("Volumes and trade counts non-negative",
            (clean[["volume_base", "volume_quote", "trade_count"]] >= 0).all().all())
    c.check("low <= open <= high", ((clean["low"] <= clean["open"]) & (clean["open"] <= clean["high"])).all())
    c.check("low <= close <= high", ((clean["low"] <= clean["close"]) & (clean["close"] <= clean["high"])).all())

    # --- Targets -------------------------------------------------------------
    c.check("Exactly two assets in targets", set(targets["asset"]) == set(EXPECTED_ASSETS))
    c.check("Unique (asset, prediction_time_utc)", not targets.duplicated(["asset", "prediction_time_utc"]).any())
    for asset, g in targets.groupby("asset"):
        c.check(f"{asset}: {EXPECTED_TARGETS_PER_ASSET} target rows", len(g) == EXPECTED_TARGETS_PER_ASSET, f"found {len(g)}")
    c.check("Prediction times only 2023-01-01..2025-12-31 (no 2026 rows)",
            targets["prediction_time_utc"].between(STUDY_START, STUDY_END).all())
    c.check("Prediction times at 00:00 UTC",
            (targets["prediction_time_utc"] == targets["prediction_time_utc"].dt.normalize()).all())
    for h in HORIZONS:
        delta = targets[f"target_end_{h}d_utc"] - targets["prediction_time_utc"]
        c.check(f"target_end_{h}d_utc is exactly {h} calendar day(s) after prediction", delta.eq(pd.Timedelta(days=h)).all())
        c.check(f"target_end_{h}d_utc never precedes prediction", (delta > pd.Timedelta(0)).all())

    # Independent recomputation: look every price up again from the asset's OWN
    # candles via (asset, candle_open) keys. This also proves no BTC row used an ETH price.
    lookup = clean.set_index(["asset", "candle_open_utc"])["close"]
    one_day = pd.Timedelta(days=1)

    def price(assets: pd.Series, boundaries: pd.Series) -> pd.Series:
        keys = pd.MultiIndex.from_arrays([assets, boundaries - one_day])
        return pd.Series(lookup.reindex(keys).values, index=assets.index)

    ref = price(targets["asset"], targets["prediction_time_utc"])
    same_ref = (ref == targets["reference_price"]) | (ref.isna() & targets["reference_price"].isna())
    c.check("reference_price matches own-asset close of preceding candle", same_ref.all())
    for h in HORIZONS:
        fut = price(targets["asset"], targets[f"target_end_{h}d_utc"])
        same = (fut == targets[f"future_price_{h}d"]) | (fut.isna() & targets[f"future_price_{h}d"].isna())
        c.check(f"future_price_{h}d matches own-asset close (no cross-asset prices)", same.all())
        recomputed = fut / ref - 1
        diff = (recomputed - targets[f"target_{h}d"]).abs()
        c.check(f"target_{h}d = future/reference - 1 (decimal, not %)",
                ((diff < 1e-12) | (recomputed.isna() & targets[f"target_{h}d"].isna())).all())

    btc_close = clean[clean["asset"] == "BTC"].set_index("period_end_utc")["close"]
    eth_rows = targets[targets["asset"] == "ETH"]
    overlap = eth_rows["reference_price"].isin(btc_close.values).mean() if len(eth_rows) else 0
    c.check("ETH reference prices are not BTC prices", overlap < 0.01, f"{overlap:.2%} overlap")
    return c


def missing_target_summary(targets: pd.DataFrame, clean: pd.DataFrame) -> list[str]:
    lines = []
    have = set(zip(clean["asset"], clean["period_end_utc"]))
    for h in HORIZONS:
        col = f"target_{h}d"
        miss = targets[targets[col].isna()]
        if miss.empty:
            continue
        for _, row in miss.iterrows():
            reasons = []
            if (row["asset"], row["prediction_time_utc"]) not in have:
                reasons.append(f"reference candle ending {row['prediction_time_utc']:%Y-%m-%d} missing")
            if (row["asset"], row[f"target_end_{h}d_utc"]) not in have:
                reasons.append(f"endpoint candle ending {row[f'target_end_{h}d_utc']:%Y-%m-%d} missing")
            lines.append(f"| {row['asset']} | {row['prediction_time_utc']:%Y-%m-%d} | {col} | {'; '.join(reasons)} |")
    return lines


def worked_examples(targets: pd.DataFrame, clean: pd.DataFrame) -> list[str]:
    """Hand-check table: dates of every candle used, the prices, and the arithmetic."""
    lines = []
    closes = clean.set_index(["asset", "candle_open_utc"])["close"]
    for asset in EXPECTED_ASSETS:
        for d in VERIFY_DATES:
            t = pd.Timestamp(d, tz="UTC")
            ref_day = t - pd.Timedelta(days=1)
            ref = closes.get((asset, ref_day))
            row = targets[(targets["asset"] == asset) & (targets["prediction_time_utc"] == t)].iloc[0]
            lines.append(f"\n**{asset}, prediction at {d} 00:00 UTC** — reference = close of {ref_day:%Y-%m-%d} candle = {ref}\n")
            lines.append("| Horizon | Endpoint candle | Endpoint close | Calculation | Stored target | Match |")
            lines.append("|---|---|---|---|---|---|")
            for h in HORIZONS:
                end_day = t + pd.Timedelta(days=h) - pd.Timedelta(days=1)
                fut = closes.get((asset, end_day))
                hand = fut / ref - 1 if ref is not None and fut is not None else float("nan")
                stored = row[f"target_{h}d"]
                ok = abs(hand - stored) < 1e-12
                lines.append(f"| {h}d | {end_day:%Y-%m-%d} | {fut} | {fut} / {ref} − 1 = {hand:.6f} | {stored:.6f} | {'✅' if ok else '❌'} |")
    return lines


def write_report(clean: pd.DataFrame, targets: pd.DataFrame, checks: Checks) -> None:
    n_pass = sum(ok for _, ok, _ in checks.results)
    lines = [
        "# Crypto data quality report",
        "",
        f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC} by `src/create_crypto_targets.py`.",
        "",
        "## Source limitation",
        "",
        "Prices are Binance spot **BTCUSDT / ETHUSDT**, quoted in **USDT (Tether), not USD**, from a single exchange.",
        "They are not a cross-exchange USD reference rate and must not be relabelled USD or mixed with another provider's prices.",
        "",
        "## Row counts",
        "",
        "| Dataset | Asset | Rows | Expected | First | Last |",
        "|---|---|---|---|---|---|",
    ]
    for asset, g in clean.groupby("asset"):
        lines.append(f"| Clean candles | {asset} | {len(g)} | {EXPECTED_CANDLES_PER_ASSET} | "
                     f"{g['candle_open_utc'].min():%Y-%m-%d} | {g['candle_open_utc'].max():%Y-%m-%d} |")
    for asset, g in targets.groupby("asset"):
        lines.append(f"| Target rows | {asset} | {len(g)} | {EXPECTED_TARGETS_PER_ASSET} | "
                     f"{g['prediction_time_utc'].min():%Y-%m-%d} | {g['prediction_time_utc'].max():%Y-%m-%d} |")
    lines += ["", f"## Automated checks — {n_pass}/{len(checks.results)} passed", "",
              "| Check | Result | Detail |", "|---|---|---|"]
    for name, ok, detail in checks.results:
        lines.append(f"| {name} | {'PASS' if ok else '**FAIL**'} | {detail} |")

    lines += ["", "## Missing targets", ""]
    missing = missing_target_summary(targets, clean)
    if missing:
        lines += ["Missing targets are left blank. Reasons:", "", "| Asset | Prediction date | Target | Reason |", "|---|---|---|---|"] + missing
    else:
        lines.append("None. Every target for every asset and date was computed.")

    lines += ["", "## Automatically checked target examples", "",
              "Each endpoint candle is the candle that *ends* at prediction + h days, so it opens at prediction + h − 1 days."]
    lines += worked_examples(targets, clean)
    lines += [
        "",
        "## Reminders for users of this data",
        "",
        "- `future_price_*` and `target_*` are outcomes. Never use them as model inputs.",
        "- At boundary t, only candles with `period_end_utc <= t` are known. Today's high, low, volume are not.",
        "- 2025 is the held-out final test year. These checks are structural only; do not use 2025 returns to choose models, features or horizons.",
        "",
    ]
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines))


def main() -> int:
    if not CLEAN_PATH.exists():
        print("crypto_daily_clean.csv not found. Run src/clean_crypto_data.py first.", file=sys.stderr)
        return 1
    clean = load_clean()
    targets = build_targets(clean)
    checks = run_checks(clean, targets)

    out = targets.copy()
    for col in ["prediction_time_utc"] + [f"target_end_{h}d_utc" for h in HORIZONS]:
        out[col] = out[col].dt.strftime(TS_FORMAT)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT_PATH, index=False)  # NaN targets are written as blank cells
    write_report(clean, targets, checks)

    print(f"Wrote {len(targets)} rows to {OUT_PATH.relative_to(REPO_ROOT)}")
    print(f"Wrote {REPORT_PATH.relative_to(REPO_ROOT)}")
    for name, ok, detail in checks.results:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" ({detail})" if detail and not ok else ""))
    if checks.failed:
        print(f"\n{len(checks.failed)} check(s) FAILED. Investigate before handing over.", file=sys.stderr)
        return 1
    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
