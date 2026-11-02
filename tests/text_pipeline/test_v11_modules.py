"""Relevance v2 routing, news eligibility, cross-check text handling and the
review-sample design (all inputs SYNTHETIC)."""
import random

import pytest

from text_pipeline import crosscheck_trumpstruth as cc
from text_pipeline import news_ars, relevance_v2 as rv, review_sample as rs


@pytest.mark.parametrize("text,route", [
    ("Buying more #Bitcoin today", "explicit_crypto_text"),
    ("I like Dogecoin", "explicit_crypto_text"),
    ("The Department of Government Efficiency (DOGE) begins", "doge_government_wording"),
    ("@SenX @DOGE Great", "doge_government_handle_only"),
    ("Who let the DOGE out?", "doge_token_unresolved"),
    ("@crypto yes", "crypto_cue_only_in_handle_or_url"),
    # A crypto-like username alone is not a cue; such posts go to the risk-enriched audit.
    ("@CryptoWhale yes", "no_crypto_cue"),
    ("see https://example.com/bitcoin-news", "crypto_cue_only_in_handle_or_url"),
    ("Nice coin collection", "context_dependent_term"),
    ("Rockets are cool", "no_crypto_cue"),
    ("", "no_crypto_cue"),
])
def test_routes(text, route):
    assert rv.route(text)["route"] == route


def test_handle_only_is_not_a_target_and_nft_is_separate():
    assert rv.route("@DOGE thanks")["target_candidates"] == []
    assert rv.route("My Digital Trading Cards sold out")["target_candidates"] == ["NFT_COLLECTIBLES"]
    assert rv.route("Bitcoin and Ethereum both up")["target_candidates"] == ["BTC", "ETH"]
    assert rv.route("Crypto is the future")["target_candidates"] == ["crypto_general"]


def test_news_eligibility_needs_company_in_headline():
    a = news_ars.classify(dict(headline="Apple’s new iPhone ships", description="", body_text="Nvidia too"))
    assert a["eligible_company_news"] and a["company_in_headline"] == "AAPL"
    assert a["company_in_body_only"] == "NVDA"
    b = news_ars.classify(dict(headline="New iPhone ships", description="", body_text="Apple said"))
    assert not b["eligible_company_news"]
    c = news_ars.classify(dict(headline="Court rules on FTX", description="", body_text=""))
    assert c["eligible_crypto_news"]


def test_slug_preselection_is_wider_than_eligibility():
    assert news_ars.SLUG_COMPANY["AAPL"].search("report-m3-macbooks-delayed")
    assert not news_ars.SLUG_COMPANY["AAPL"].search("pineapple-farming-robots")


def test_crosscheck_text_normalisation():
    assert cc._tt_text('<p>Hi &amp; bye</p><p><a href="x">View image</a></p>') == "Hi & bye"
    assert cc._norm("It’s  “ok” https://t.co/x") == cc._norm("It's \"ok\"")


def test_review_assignment_gives_two_distinct_raters_balanced():
    pairs = rs.assign(600, random.Random(1))
    assert all(a != b for a, b in pairs)
    load = {r: sum(r in p for p in pairs) for r in rs.RATERS}
    assert max(load.values()) - min(load.values()) <= 2 and sum(load.values()) == 1200


def test_split_is_by_group_and_deterministic():
    assert rs._split("txt:group1") == rs._split("txt:group1")
    shares = sum(rs._split(f"g{i}") == "development" for i in range(4000)) / 4000
    assert 0.27 < shares < 0.33


def test_evaluation_metrics_on_synthetic_labels():
    from text_pipeline import evaluate_review as ev
    y = ["positive", "negative", "neutral", "unclear", "positive", "negative"]
    p = ["positive", "negative", "neutral", "neutral", "negative", "negative"]
    r = ev.method_report(y, p)
    assert r["n"] == 6 and round(r["accuracy"], 3) == round(4 / 6, 3)
    assert r["per_class"]["unclear"]["recall"] == 0
    assert sum(map(sum, r["confusion_matrix"]["rows_true_cols_pred"])) == 6
    assert ev.cohen_kappa(["a", "b", "a"], ["a", "b", "a"]) == 1.0


def test_relevance_audit_rows_keep_actor_words_separate_and_have_no_sentiment():
    from text_pipeline import relevance_audit as ra
    d = dict(document_id="truthsocial:1", actor=dict(name="Synthetic"), source=dict(platform_name="X"),
             timestamp=dict(published_at_utc="2024-01-01T00:00:00Z"), source_url="u",
             relationship=dict(post_type="quote", authorship="quote_with_own_comment"),
             text_original="own words", text_clean="own words", media=dict(status="none_listed", count=0),
             quality_flags={}, source_versions=[dict(label="trumpstruth_rss", appended_context_type="quoted_post",
                                                     appended_context_text="someone else's words")])
    row = ra._row(d, dict(label="explicit_crypto_text", target_candidates=["BTC"]), "g1")
    assert row["exact_archived_text"] == "own words"
    assert row["archived_context_text_NOT_actor_words"] == "someone else's words"
    assert not any("sentiment" in k.lower() for k in row)
