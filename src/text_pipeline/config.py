"""Shared settings for the news/social text pipeline.

Everything that affects research outputs (periods, versions, source files) lives
here so a reader can see the rules in one place.
"""
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Bump when the meaning or content of processed outputs changes.
SCHEMA_VERSION = "text-schema-1.0"
PROCESSING_VERSION = "text-pipeline-1.1.0"
# Annotations first created by 1.0.0 keep that tag so they stay identical (insert-only history).
V1_ANNOTATION_VERSION = "text-pipeline-1.0.0"

UTC = timezone.utc
# Half-open periods: start inclusive, end exclusive.
PERIODS = {
    "development": (datetime(2023, 1, 1, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC)),
    "holdout_2025": (datetime(2025, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)),
}

RAW_SOCIAL = ROOT / "data/raw/social"
PROCESSED_TEXT = ROOT / "data/processed/text"
MANIFESTS = ROOT / "data/manifests/text"
NEWS_PILOT_LABELS = ROOT / "sentiment_pilot/data/approved_labels.csv"
SCREEN_V1_SCRIPT = ROOT / "src/screen_social_posts.py"
SCREEN_V1_ORIGINAL_RUN = ROOT / "data/processed/social/screen_20261018T190530524543Z"

# Source definitions. `recorded_sha256` is the checksum noted when the archive
# was first downloaded; a mismatch means a different file version, not corruption.
SOCIAL_SOURCES = {
    "musk_x": dict(
        path=ROOT / "data/input/social_musk_x_2023_2025.csv",
        original_archive="data/raw/social/elonmusk-all-tweets.csv",
        format="csv",
        platform="x",
        platform_name="X (formerly Twitter)",
        actor_id="elon_musk",
        actor_name="Elon Musk",
        account_handle="elonmusk",
        collection="third-party archive: github.com/cmj/elontweets",
        collection_url="https://github.com/cmj/elontweets",
        legacy_platform_label="X",
        recorded_sha256="2742866d843ff8417ad150a88c948d07786c43878d77a70d224945611cc6d567",
    ),
    "trump_truthsocial": dict(
        path=ROOT / "data/input/social_trump_truthsocial_2023_2025.csv",
        original_archive="data/raw/social/truth_archive.json",
        format="csv",
        platform="truthsocial",
        platform_name="Truth Social",
        actor_id="donald_trump",
        actor_name="Donald Trump",
        account_handle="realDonaldTrump",
        collection="third-party archive: github.com/stiles/trump-truth-social-archive",
        collection_url="https://github.com/stiles/trump-truth-social-archive",
        legacy_platform_label="Truth Social",
        recorded_sha256="97a45b0f6756729279a189e0eb606368b0e9c0beb20a5a52868241cf4f6555e3",
    ),
}


def output_dir(version: str = PROCESSING_VERSION) -> Path:
    return PROCESSED_TEXT / version


# Separately versioned newer archive copies. Approved by Jade (2026-10-31): the
# CNN-hosted Trump feed is used ONLY for the 2025 holdout, merged by post ID.
ARCHIVE_VERSIONS = {
    "trump_truthsocial": dict(
        label="trump_cnn_feed",
        path="data/input/social_trump_truthsocial_cnn_copy_2025.csv",
        original_sha256="fec4e62ae51f34fed3857c268157354f71ec44e78e13d27ad2c06e9eeb9f1e26",
        retrieved_at_utc="2026-10-31T10:51:38.539574Z",
        url="https://ix.cnn.io/data/truth-social/truth_archive.json",
        documented_by="https://github.com/stiles/trump-truth-social-archive (README names this CNN feed)",
        licence_note=("Repository licensed CC0-1.0, 'for archival and research purposes'. "
                      "No separate terms found for the CNN-hosted file; publicly served without login."),
        periods=["holdout_2025"],
        selection_rule=("Shared IDs keep the originally downloaded record as primary (first-acquired "
                        "version); the newer text is kept as a variant. IDs only in the newer copy "
                        "are added from it."),
    ),
}
NEWS_METADATA_RUN = "20261031T104755Z"
