"""Document building, IDs, duplicates and screening (synthetic archives in tmp_path)."""
import csv
import json

from text_pipeline import config, documents, screening

MUSK_COLS = ["Id", "Date", "Text", "Replies", "ReTweets", "Likes", "Views", "Source", "Birdwatch", "Url"]


def musk_csv(tmp_path, rows):
    p = tmp_path / "synthetic_musk.csv"
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=MUSK_COLS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in MUSK_COLS})
    return dict(config.SOCIAL_SOURCES["musk_x"], path=p)


def entry():
    return dict(file="synthetic", sha256="0" * 64, retrieval_time_note="synthetic")


def test_long_ids_stay_exact_strings_and_duplicates_are_kept(tmp_path):
    big = "1612345678901234567"  # beyond float precision
    src = musk_csv(tmp_path, [
        dict(Id=big, Date="Mon Jan 02 10:00:00 UTC 2023", Text="first", Replies="1,422"),
        dict(Id=big, Date="Mon Jan 02 10:00:00 UTC 2023", Text="first null"),
        dict(Id="7", Date="Mon Jan 02 11:00:00 UTC 2023", Text="RT @someone: long text …", Likes=""),
    ])
    docs = documents.build_social_documents("musk_x", src, entry())
    assert [d["document_id"] for d in docs] == [f"x:{big}", "x:7"]
    first = docs[0]
    assert first["source_record_id"] == big and first["text_original"] == "first"
    assert first["source"]["duplicate_rows"][0]["identical_record"] is False
    assert first["engagement"]["replies"] == 1422 and first["engagement"]["predictor_eligible"] is False
    rt = docs[1]
    assert rt["relationship"]["post_type"] == "repost"
    assert rt["quality_flags"]["suspected_truncation"] and rt["quality_flags"]["truncation_confirmed"] is None
    assert rt["engagement"]["likes"] is None  # blank stays missing, not zero


def test_truth_media_only_and_parent_link(tmp_path):
    recs = [
        dict(id="111", created_at="2024-05-01T12:00:00.000Z", content="", url="u1",
             media=["https://example.invalid/a.jpg"], replies_count=1, reblogs_count=2, favourites_count=3),
        dict(id="112", created_at="2024-05-01T13:00:00.000Z",
             content="RT: https://truthsocial.com/users/someone/statuses/999Text", url="u2", media=[]),
    ]
    p = tmp_path / "synthetic_truth.json"
    p.write_text(json.dumps(recs))
    src = dict(config.SOCIAL_SOURCES["trump_truthsocial"], path=p, format="json")
    docs = {d["source_record_id"]: d for d in documents.build_social_documents("trump_truthsocial", src, entry())}
    assert docs["111"]["quality_flags"]["media_only"] and docs["111"]["text_original"] == ""
    assert docs["112"]["relationship"]["parent_document_id"] == "truthsocial:999"
    assert docs["112"]["relationship"]["post_type"] == "quote"   # text after the URL is own comment
    assert docs["111"]["source_record"] == recs[0]  # original record preserved


def test_v1_terms_match_original_script_rule():
    v1 = screening.load_v1_module()
    assert screening.v1_terms("Buying #Bitcoin &amp; ETH", v1.KEYWORDS) == ["bitcoin", "eth"]
    assert screening.v1_terms("Department of Government Efficiency", v1.KEYWORDS) == []


def test_doge_proposal_keeps_handles_and_tokens_unresolved():
    f = screening.doge_context_v2
    assert f("I like Dogecoin") == "explicit_dogecoin"
    assert f("The Department of Government Efficiency (DOGE) starts") == "explicit_government_wording"
    assert f("@SenX @DOGE Great") == "government_handle_only_unresolved"
    assert f("Who let the DOGE out?") == "doge_token_only_unresolved"
    assert f("No relevant word") is None


def test_v1_annotations_are_deterministic(tmp_path):
    src = musk_csv(tmp_path, [dict(Id=str(i), Date="Mon Jan 02 10:00:00 UTC 2023",
                                   Text="crypto" if i == 3 else f"post {i}") for i in range(1, 12)])
    docs = documents.build_social_documents("musk_x", src, entry())
    a1 = screening.screen_v1_annotations(docs)
    a2 = screening.screen_v1_annotations(docs)
    assert a1 == a2
    assert sum(a["label"] == "keyword_candidate" for a in a1) == 1
    assert sum("v1_nonmatch_audit" in a["samples"] for a in a1) == 5
