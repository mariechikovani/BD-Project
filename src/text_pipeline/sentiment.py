"""Midterm sentiment annotations (approved by Jade, 2026-10-31).

Sentiment annotations were generated automatically and were not independently
validated against human labels for the midterm. Pipeline checks establish
processing consistency, not semantic accuracy. Any financial findings using
these annotations are exploratory.

1. Company news: `headline_classifier` = the saved October-2026 TF-IDF +
   logistic-regression model (sentiment_pilot/artifacts/sentiment_baseline.joblib,
   read-only, never retrained). Input exactly as in training:
   "Target company: <Apple|Microsoft|Nvidia>. Headline: <headline>". Output
   labels positive / negative / neutral / unclear as predicted. The model learned
   from 177 AI-generated, bulk-approved pilot labels; predictions on pilot
   articles are in-sample and flagged.

2. Social posts: `vader_overall_polarity` = VADER 3.3.2 compound score on the
   author's archived text (cleaned). Mapping: >= 0.05 positive, <= -0.05
   negative, otherwise neutral; no text -> not_processed_no_text. This is the
   OVERALL TONE OF THE TEXT. It is not sentiment toward BTC, ETH or any other
   target, and target candidates are kept only as unconfirmed rule output.
   Applied to every post with a crypto cue (relevance v2.1 routes 1-6).

Earlier exploratory runs (headline model transferred to posts, VADER labelled
as target sentiment) remain in MongoDB as history but are not used.
"""
import hashlib
import json
from collections import Counter

from . import config

HEADLINE = dict(method_id="headline_classifier", method_version="baseline-2026-10-15",
                annotator="sentiment_pilot/artifacts/sentiment_baseline.joblib")
VADER = dict(method_id="vader_overall_polarity", method_version="vaderSentiment-3.3.2|t0.05",
             annotator="vaderSentiment.SentimentIntensityAnalyzer")
COMPANY = {"AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "Nvidia"}

# The ONLY model accepted for company-news sentiment: the original (unmasked)
# baseline saved on 2026-10-15. The masked experiment's file has a different
# checksum (dd300e74...) but the same text_format metadata, so the checksum is
# the guard. The file is git-ignored; see docs/text/README.md "Reproduce".
MODEL_PATH = "sentiment_pilot/artifacts/sentiment_baseline.joblib"
EXPECTED_MODEL_SHA256 = "c774d9b7082ce06e3e4611065296edb39e740df7d68e96b5e705bd0ca34892f3"
EXPECTED_TRAINING_INPUT_SHA256 = "1079b76d03f75888a213ade0144e10da4643bdaa3afab42ef2c9b04d562f12e2"
EXPECTED_TEXT_FORMAT = "Target company: {company}. Headline: {headline}"
EXPECTED_LABELS = ["positive", "negative", "neutral", "unclear"]
EXPECTED_VADER_VERSION = "3.3.2"


class ModelCheckError(SystemExit):
    pass


def verify_headline_model(path=None):
    """Load the headline model only if checksum, training input and preprocessing match."""
    import joblib
    path = path or (config.ROOT / MODEL_PATH)
    if not path.exists():
        raise ModelCheckError(f"{path} not found. Obtain the saved baseline (see docs/text/README.md).")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if sha != EXPECTED_MODEL_SHA256:
        raise ModelCheckError(f"Model checksum {sha} != expected {EXPECTED_MODEL_SHA256}. "
                              "Refusing to predict: this is not the saved original baseline.")
    bundle = joblib.load(path)
    problems = []
    if bundle.get("text_format") != EXPECTED_TEXT_FORMAT:
        problems.append(f"text_format {bundle.get('text_format')!r}")
    if bundle.get("preprocessing", "original") != "original":
        problems.append(f"preprocessing {bundle.get('preprocessing')!r}")
    if bundle.get("input_sha256") != EXPECTED_TRAINING_INPUT_SHA256:
        problems.append("training input checksum differs")
    if list(bundle.get("labels", [])) != EXPECTED_LABELS:
        problems.append(f"labels {bundle.get('labels')}")
    if problems:
        raise ModelCheckError("Model metadata check failed: " + "; ".join(problems))
    return bundle, dict(model_path=MODEL_PATH, model_sha256=sha,
                        training_input_sha256=bundle["input_sha256"], text_format=bundle["text_format"],
                        preprocessing="original", training_rows=bundle.get("training_rows"),
                        library_versions=bundle.get("versions"))


def verify_vader():
    from importlib.metadata import version
    v = version("vaderSentiment")
    if v != EXPECTED_VADER_VERSION:
        raise ModelCheckError(f"vaderSentiment {v} installed; expected {EXPECTED_VADER_VERSION}.")
    return dict(package="vaderSentiment", version=v, thresholds="+/-0.05 on compound")
STATEMENT = ("Sentiment annotations were generated automatically and were not independently validated "
             "against human labels for the midterm. Pipeline checks establish processing consistency, "
             "not semantic accuracy. Any financial findings using these annotations are exploratory.")


def _jsonl(path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def _id(*parts):
    return "ann:" + hashlib.sha1("\x1f".join(parts).encode()).hexdigest()[:16]


def _sha(text):
    return hashlib.sha256((text or "").encode()).hexdigest()


def run(out=None):
    out = out or config.output_dir()
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
    bundle, model_check = verify_headline_model()
    vader_check = verify_vader()
    model = bundle["pipeline"]
    vader = SentimentIntensityAnalyzer()
    docs = {d["document_id"]: d for d in _jsonl(out / "documents_development.jsonl")}
    holdout_ids = set()   # 2025 is not annotated for the midterm
    routes = {a["document_id"]: a for a in _jsonl(out / "annotations.jsonl")
              if a["method_id"] == "crypto_relevance_routing"}
    pilot_urls = {(d["source_url"] or "").rstrip("/") for d in docs.values()
                  if d["source"]["source_key"] == "news_pilot"}
    anns, stats = [], Counter()
    common = dict(origin="model", independent=False, processing_version=config.PROCESSING_VERSION,
                  review_status="model_generated_not_independently_validated", annotated_at=None,
                  annotated_at_note="deterministic local model; see ingestion_runs for load time")

    # 1. Company news (pilot and systematic populations kept separate by `population`).
    for t in _jsonl(out / "document_targets.jsonl"):
        d = docs.get(t["document_id"])
        if not d or t["category"] != "company_news" or d["document_id"] in holdout_ids:
            continue
        text = f"Target company: {COMPANY[t['target_id']]}. Headline: {d['text_clean']}"
        in_training = (d["source"]["source_key"] == "news_pilot"
                       or (d["source_url"] or "").rstrip("/") in pilot_urls)
        label = str(model.predict([text])[0]) if d["text_clean"] else "not_processed_no_text"
        a = dict(common, **HEADLINE, document_id=d["document_id"], target_link_id=t["target_link_id"],
                 target_id=t["target_id"], task="sentiment_toward_target", label=label,
                 input_format="Target company: <name>. Headline: <headline> (training format)",
                 input_sha256=_sha(text), population=("pilot_sample" if d["source"]["source_key"] == "news_pilot"
                                                      else "systematic_collection"),
                 in_classifier_training_data=in_training,
                 flags=dict(republished_partner_story=d["quality_flags"].get("republished_partner_story"),
                            historical_wording_verified=False),
                 limitation="trained on 177 AI-generated, bulk-approved headline labels; not validated")
        a["_id"] = a["annotation_id"] = _id(d["document_id"], t["target_id"], a["task"],
                                            HEADLINE["method_id"], HEADLINE["method_version"])
        anns.append(a)
        stats[f"news|{a['population']}|{label}"] += 1

    # 2. Social posts with a crypto cue: overall-text polarity only.
    for doc_id, r in sorted(routes.items()):
        if not r["cue_present"]:
            continue
        d = docs[doc_id]
        text = d["text_clean"] or ""
        if text:
            s = vader.polarity_scores(text)
            label = "positive" if s["compound"] >= 0.05 else "negative" if s["compound"] <= -0.05 else "neutral"
        else:
            s, label = None, "not_processed_no_text"
        cands = r["target_candidates"]
        a = dict(common, **VADER, document_id=doc_id, target_link_id=None,
                 target_id="none_overall_text", task="overall_text_polarity", label=label, score=s,
                 input_sha256=_sha(text), input_format="author's archived text, cleaned (no quoted text)",
                 relevance_route=r["label"], relevance_status="rule_routing_only_not_reviewed",
                 target_candidates_unconfirmed=cands,
                 flags=dict(ambiguous_target=len(cands) != 1,
                            authorship=d["relationship"].get("authorship"),
                            pure_repost=d["relationship"].get("authorship") == "repost_of_other_account",
                            context_missing=d["quality_flags"].get("context_missing"),
                            suspected_truncation=d["quality_flags"].get("suspected_truncation"),
                            media_not_seen=d["media"]["status"] == "present"),
                 limitation="overall tone of the text; NOT sentiment toward BTC/ETH or any target")
        a["_id"] = a["annotation_id"] = _id(doc_id, a["target_id"], a["task"],
                                            VADER["method_id"], VADER["method_version"])
        anns.append(a)
        stats[f"social|{r['label']}|{label}"] += 1

    anns.sort(key=lambda a: a["_id"])
    with (out / "annotations_model.jsonl").open("w", encoding="utf-8") as f:
        for a in anns:
            f.write(json.dumps(a, ensure_ascii=False, sort_keys=True) + "\n")
    summary = dict(statement=STATEMENT, annotations=len(anns),
                   verified_inputs=dict(headline_classifier=model_check, vader=vader_check),
                   methods={HEADLINE["method_id"]: HEADLINE, VADER["method_id"]: VADER},
                   counts=dict(sorted(stats.items())))
    (out / "annotations_model_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    old = out / "sentiment_provisional.jsonl"
    if old.exists():
        old.rename(out / "sentiment_provisional_superseded.jsonl")
    return summary


def main(argv=None):
    print(json.dumps(run(), indent=2))
