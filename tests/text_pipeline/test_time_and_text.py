"""Timestamp, period, boundary and cleaning rules (synthetic inputs only)."""
from datetime import datetime, timezone

import pytest

from text_pipeline import textclean, timeutils as tu

UTC = timezone.utc


def test_musk_format_parses_as_explicit_utc():
    p = tu.parse_musk("Fri Jun 04 18:31:57 UTC 2010")
    assert p["published_at_utc"] == datetime(2010, 6, 4, 18, 31, 57, tzinfo=UTC)
    assert p["precision"] == "second" and p["original"] == "Fri Jun 04 18:31:57 UTC 2010"


def test_iso_with_offset_converts_to_utc_and_keeps_precision():
    p = tu.parse_iso_utc("2023-02-27T16:12:21+01:00")
    assert p["published_at_utc"] == datetime(2023, 2, 27, 15, 12, 21, tzinfo=UTC)
    assert tu.parse_iso_utc("2023-02-22T00:30:23.797Z")["precision"] == "millisecond"


def test_timestamp_without_timezone_is_rejected():
    with pytest.raises(tu.TimestampError):
        tu.parse_iso_utc("2023-02-22T00:30:23")


def test_date_only_gets_no_invented_time():
    p = tu.parse_date_only("2023-02-27")
    assert p["published_at_utc"] is None and p["precision"] == "date"
    assert p["timezone_basis"] == "unknown"
    with pytest.raises(tu.TimestampError):
        tu.parse_iso_utc("2023-02-27")


@pytest.mark.parametrize("ts,expected", [
    (datetime(2024, 3, 10, 0, 0, 0, tzinfo=UTC), "2024-03-11"),   # exactly at boundary -> next
    (datetime(2024, 3, 10, 23, 59, 59, 999999, tzinfo=UTC), "2024-03-11"),
    (datetime(2024, 3, 9, 23, 59, 59, tzinfo=UTC), "2024-03-10"),
])
def test_half_open_daily_boundary(ts, expected):
    assert tu.daily_boundary(ts) == expected


def test_record_at_boundary_is_excluded_from_preceding_interval():
    t = datetime(2024, 3, 10, tzinfo=UTC)
    assert tu.daily_boundary(t) != "2024-03-10"


def test_period_edges():
    assert tu.period_for(datetime(2024, 12, 31, 23, 59, 59, tzinfo=UTC)) == "development"
    assert tu.period_for(datetime(2025, 1, 1, tzinfo=UTC)) == "holdout_2025"
    assert tu.period_for(datetime(2022, 12, 31, 23, 59, tzinfo=UTC)) == "outside_study_period"
    assert tu.period_for(None, "2023-01-01") == "development"


def test_cleaning_never_changes_original_and_repairs_mojibake():
    original = "Itâ\u0080\u0099s â\u0080\u009cgreatâ\u0080\u009d &amp; ready"
    copy = str(original)
    out = textclean.clean_text(original)
    assert original == copy
    assert out["text_clean"] == "It’s “great” & ready"
    assert out["flags"]["encoding_repair_applied"] and not out["flags"]["encoding_issue_remaining"]
    assert "html_entities_decoded" in out["steps"]


def test_truncated_multibyte_sequence_is_flagged_not_guessed():
    out = textclean.clean_text("MAGA ð\u009f\u0087ºð\u009f")
    assert out["flags"]["encoding_issue_remaining"]
    assert out["text_clean"].startswith("MAGA \U0001F1FA")


def test_emoji_hashtags_negation_preserved():
    s = "Not bullish on #Bitcoin \U0001F680 don't buy"
    assert textclean.clean_text(s)["text_clean"] == s


def test_blank_and_url_only_flags():
    assert textclean.clean_text("")["flags"]["blank_text"]
    assert textclean.clean_text(None)["flags"]["text_missing"]
    assert textclean.clean_text("https://example.com/x")["flags"]["url_only"]
