"""
    python src/run_text_pipeline.py weekly-text
"""
import pandas as pd

from . import config

EXPORTS = config.ROOT / "data/processed/text"
NEWS = EXPORTS / "text-expansion-1.0/exports/daily_text_features_expansion.csv"
SOCIAL = EXPORTS / "text-pipeline-1.1.0/exports/daily_social_crypto_features.csv"
OUT = EXPORTS / "text-expansion-1.0/exports"
PERIODS = {"weekly": (7, "2023-01-09"), "biweekly": (14, "2023-01-16")}
LAST_BOUNDARY = pd.Timestamp("2025-12-31")
HOLDOUT_START = pd.Timestamp("2025-01-01")
COUNTS = {"n_documents": "n_documents", "sentiment_denominator_scored": "n_scored", "n_positive": "n_positive",
          "n_negative": "n_negative", "n_neutral": "n_neutral", "n_unclear": "n_unclear",
          "n_not_processed": "n_not_processed"}
ACTORS = {"elon_musk": "musk", "donald_trump": "trump"}
SOCIAL_COUNTS = ["n_posts_in_archive", "n_explicit_crypto_posts", "n_explicit_own_or_comment_text"]


def boundaries(days, first):
    return pd.date_range(first, LAST_BOUNDARY, freq=f"{days}D")


def window_of(daily_boundaries, t, days):
    return (daily_boundaries > t - pd.Timedelta(days=days)) & (daily_boundaries <= t)


def tone(sums, prefix):
    scored = sums["n_scored"]
    out = {f"{prefix}_{v}": sums[v] for v in COUNTS.values()}
    out[f"{prefix}_share_positive"] = sums["n_positive"] / scored if scored > 0 else None
    out[f"{prefix}_share_negative"] = sums["n_negative"] / scored if scored > 0 else None
    out[f"{prefix}_net_tone"] = (sums["n_positive"] - sums["n_negative"]) / scored if scored > 0 else None
    return out


def build(news, social, days, first):
    last_text_day = news["boundary_utc"].max()
    first_text_day = news["boundary_utc"].min()
    rows = []
    for t in boundaries(days, first):
        covered = t - pd.Timedelta(days=days - 1) >= first_text_day and t <= last_text_day
        in_window = window_of(news["boundary_utc"], t, days)
        general = news[in_window & (news["target"] == "crypto_general")][list(COUNTS)].sum().rename(COUNTS)
        social_window = social[window_of(social["boundary_utc"], t, days)]
        actor_counts = {}
        for actor, prefix in ACTORS.items():
            sums = social_window[social_window["actor_id"] == actor][SOCIAL_COUNTS].sum()
            for c in SOCIAL_COUNTS:
                actor_counts[f"{prefix}_{c}"] = int(sums[c]) if covered else None
        for asset in ("BTC", "ETH"):
            target = news[in_window & (news["target"] == asset)][list(COUNTS)].sum().rename(COUNTS)
            row = dict(crypto_asset=asset, prediction_time_utc=t,
                       period="development" if t < HOLDOUT_START else "holdout_2025",
                       text_coverage="labelled" if covered else "not_labelled_in_midterm")
            target_cols, general_cols = tone(target, "target_text"), tone(general, "general_text")
            if not covered:
                target_cols = {k: None for k in target_cols}
                general_cols = {k: None for k in general_cols}
            row.update(target_cols)
            row.update(general_cols)
            row.update(actor_counts)
            rows.append(row)
    return pd.DataFrame(rows)


def check(df, name):
    assert not df[["crypto_asset", "prediction_time_utc"]].duplicated().any(), f"{name}: duplicate keys"
    labelled = df[df["text_coverage"] == "labelled"]
    parts = labelled["target_text_n_positive"] + labelled["target_text_n_negative"] + \
        labelled["target_text_n_neutral"] + labelled["target_text_n_unclear"]
    assert (parts == labelled["target_text_n_scored"]).all(), f"{name}: label counts do not add up"
    assert labelled["target_text_net_tone"].dropna().between(-1, 1).all(), f"{name}: tone out of range"


def main(argv=None):
    news = pd.read_csv(NEWS, parse_dates=["boundary_utc"])
    social = pd.read_csv(SOCIAL, parse_dates=["boundary_utc"])
    for name, (days, first) in PERIODS.items():
        df = build(news, social, days, first)
        check(df, name)
        path = OUT / f"{name}_text_features.csv"
        df["prediction_time_utc"] = df["prediction_time_utc"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        counts = [c for c in df.columns if "_n_" in c]
        df[counts] = df[counts].astype("Int64")
        df.to_csv(path, index=False)
        labelled = df[df["text_coverage"] == "labelled"]
        print(f"{path.relative_to(config.ROOT)}: {len(df)} rows, {len(labelled)} with midterm labels")
        print(labelled.groupby("crypto_asset")[["target_text_n_documents", "target_text_n_scored"]].sum().to_string())
        print("periods without BTC/ETH text:", int(labelled["target_text_net_tone"].isna().sum()))
