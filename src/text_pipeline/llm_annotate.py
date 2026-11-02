"""FUTURE WORK - NOT USED FOR THE MIDTERM. Jade decided (2026-10-31) not to use paid
APIs or send data to an external AI service for the midterm. This module has
only been dry-run locally (no request was ever sent). Kept for later work.

AI-generated relevance and target-specific sentiment via the Claude API.

Status: annotations are AI-GENERATED and NOT independently validated against
human labels. Pipeline checks establish processing consistency, not semantic
accuracy.

Method: one Claude model call per (record, target) with a fixed written rubric
and a JSON schema the response must follow (structured outputs). Requests go
through the Message Batches API (50% price). Every result is cached by an input
hash, so an interrupted run resumes without repeating paid calls.

    python src/run_text_pipeline.py llm dry-run   # builds requests, estimates cost; sends nothing
    python src/run_text_pipeline.py llm submit    # PAID: sends texts to the Anthropic API
    python src/run_text_pipeline.py llm collect   # polls and caches finished results
    python src/run_text_pipeline.py llm apply     # writes annotations_llm.jsonl from the cache

`submit` requires ANTHROPIC_API_KEY in the environment or the git-ignored .env,
and an explicit --confirm flag. The key is never printed or saved.

Author-text policy: the model sees only the author's own archived text plus
context notes (reply / repost / quote / media not shown). Quoted text from
other accounts is never supplied or attributed to the author. Pure reposts are
annotated, but carry authorship = repost_of_other_account so they can be
analysed separately from own statements.
"""
import hashlib
import json
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone

from . import config
from .mongo_store import _read_dotenv

MODEL = "claude-opus-5-5"
EFFORT = "low"
MAX_TOKENS = 4096
PROMPT_VERSION = "sentiment-rubric-1.0"
SCHEMA_VERSION = "llm-schema-1.0"
METHOD_ID = "llm_target_sentiment"
METHOD_VERSION = f"{MODEL}|{PROMPT_VERSION}|{SCHEMA_VERSION}|effort-{EFFORT}"
WORK = config.PROCESSED_TEXT / "llm_annotations" / PROMPT_VERSION
PRICE_PER_MTOK = {"claude-opus-5-5": (4.00, 20.00)}   # standard; batch is 50%

CRYPTO_TARGETS = ["BTC", "ETH", "DOGE_COIN", "NFT_COLLECTIBLES", "crypto_general", "other_crypto_asset"]
SENTIMENTS = ["positive", "negative", "neutral", "unclear"]

RUBRIC = """You annotate public text for a university research project. You do not
know, and must not consider, what any market price did before or after the text.

Sentiment labels (always TOWARD THE NAMED TARGET, not the overall tone):
- positive: clearly favourable information or evaluation of the target.
- negative: clearly unfavourable information or evaluation of the target.
- neutral: the target is mentioned without a clear favourable or unfavourable direction.
- unclear: mixed signals, sarcasm you cannot resolve, ambiguous target, or too little context.
Sentiment is not factual accuracy, credibility or later market direction. A new
product, launch or expansion is not automatically positive. Read praise,
criticism and humour in terms of their direction toward the target.

Context rules:
- Judge only the text shown. Do not guess the content of unseen replies, quoted
  posts, images, videos or links; if the meaning depends on them, use unclear.
- "DOGE" as the US Department of Government Efficiency, or the @DOGE account, is
  NOT cryptocurrency. A crypto-sounding username alone does not make a post crypto-related.
- NFTs and digital trading cards are NFT_COLLECTIBLES, not Bitcoin or Ethereum.
  Name BTC or ETH only if the coin is named or unmistakably meant.
- For a REPOST, the words belong to another account; label what those words say.
- Keep the evidence_excerpt a short verbatim quote (max 20 words) from the text, or "" if none.
Return only the JSON object required by the schema."""

SCHEMA_CRYPTO = {
    "type": "object",
    "properties": {
        "crypto_related": {"type": "string", "enum": ["yes", "no", "unclear"]},
        "government_doge_only": {"type": "boolean"},
        "insufficient_context": {"type": "boolean"},
        "relevance_reason": {"type": "string"},
        "targets": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "enum": CRYPTO_TARGETS},
                "sentiment": {"type": "string", "enum": SENTIMENTS},
                "evidence_excerpt": {"type": "string"},
                "reason": {"type": "string"}},
            "required": ["target", "sentiment", "evidence_excerpt", "reason"],
            "additionalProperties": False}},
    },
    "required": ["crypto_related", "government_doge_only", "insufficient_context",
                 "relevance_reason", "targets"],
    "additionalProperties": False,
}
SCHEMA_COMPANY = {
    "type": "object",
    "properties": {
        "about_target": {"type": "string", "enum": ["yes", "no", "unclear"]},
        "sentiment": {"type": "string", "enum": SENTIMENTS},
        "evidence_excerpt": {"type": "string"},
        "reason": {"type": "string"},
    },
    "required": ["about_target", "sentiment", "evidence_excerpt", "reason"],
    "additionalProperties": False,
}
COMPANY_NAMES = {"AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "Nvidia"}


def _jsonl(path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def _context(d):
    rel, notes = d["relationship"], []
    if rel.get("post_type") == "reply_or_mention":
        notes.append("reply or mention; the post it answers is not shown")
    if rel.get("authorship") == "repost_of_other_account":
        notes.append("REPOST: the words are another account's, shared by the author")
    if rel.get("authorship") == "quote_with_own_comment":
        notes.append("quotes another post that is not shown; the text is the author's own comment")
    if d["quality_flags"].get("suspected_truncation"):
        notes.append("may be cut off (ends with …)")
    if d["media"]["status"] == "present":
        notes.append("image/video attached but not shown")
    if re.search(r"https?://", d["text_clean"] or ""):
        notes.append("contains a link that is not opened")
    return "; ".join(notes) or "none"


def build_items(out=None):
    """Return the list of (record, target) items to annotate, with exact input text."""
    out = out or config.output_dir()
    docs = {d["document_id"]: d for d in _jsonl(out / "documents_development.jsonl")}
    items = []
    for a in _jsonl(out / "annotations.jsonl"):
        if a["method_id"] == "crypto_relevance_routing" and a["cue_present"]:
            d = docs[a["document_id"]]
            text = (f"TASK: social_post\nPlatform: {d['source']['platform_name']}\nAuthor account: "
                    f"{d['actor']['name']}\nDate (UTC): {d['timestamp']['published_date']}\n"
                    f"Context notes: {_context(d)}\nPOST TEXT (author's archived text):\n"
                    f"\"\"\"{d['text_clean'] or '[no text in archive]'}\"\"\"\n"
                    "Decide whether the post is about cryptocurrency, and for each crypto target it "
                    "concerns, the sentiment toward that target.")
            items.append(dict(document_id=d["document_id"], target_id="crypto_topic", task="crypto_text",
                              population="social_crypto_cue", input_text=text))
    for t in _jsonl(out / "document_targets.jsonl"):
        d = docs.get(t["document_id"])
        if not d or d["doc_type"] != "news_article":
            continue
        pub = d["actor"]["name"]
        orig = (d.get("source_record") or {}).get("republished_from")
        if t["category"] == "company_news":
            name = COMPANY_NAMES[t["target_id"]]
            text = (f"TASK: company_headline\nPublisher: {pub}" + (f" (originally {orig})" if orig else "") +
                    f"\nDate (UTC): {d['timestamp']['published_date']}\nTARGET: {name} ({t['target_id']})\n"
                    f"HEADLINE:\n\"\"\"{d['text_clean']}\"\"\"\n"
                    f"Is the headline about {name}, and what is its sentiment toward {name}? "
                    "Judge the headline only.")
            items.append(dict(document_id=d["document_id"], target_id=t["target_id"], task="company_headline",
                              population="news_company", target_link_id=t["target_link_id"], input_text=text))
        elif t["category"] == "crypto_news":
            desc = d.get("description") or ""
            text = (f"TASK: crypto_news\nPublisher: {pub}" + (f" (originally {orig})" if orig else "") +
                    f"\nDate (UTC): {d['timestamp']['published_date']}\nHEADLINE:\n\"\"\"{d['text_clean']}\"\"\"\n"
                    f"STANDFIRST:\n\"\"\"{desc}\"\"\"\nDecide whether this is about cryptocurrency, and the "
                    "sentiment toward each crypto target it concerns.")
            items.append(dict(document_id=d["document_id"], target_id="crypto_topic", task="crypto_text",
                              population="news_crypto", target_link_id=t["target_link_id"], input_text=text))
    for it in items:
        it["input_sha256"] = hashlib.sha256(it["input_text"].encode()).hexdigest()
        it["cache_key"] = hashlib.sha256(f"{METHOD_VERSION}|{it['task']}|{it['input_sha256']}".encode()).hexdigest()[:32]
    return items


def _params(it):
    schema = SCHEMA_COMPANY if it["task"] == "company_headline" else SCHEMA_CRYPTO
    return dict(model=MODEL, max_tokens=MAX_TOKENS,
                system=[{"type": "text", "text": RUBRIC, "cache_control": {"type": "ephemeral"}}],
                output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": it["input_text"]}])


def _cache():
    path = WORK / "cache.jsonl"
    done = {}
    if path.exists():
        for r in _jsonl(path):
            if r["status"] == "succeeded":
                done[r["cache_key"]] = r
    return done


def dry_run():
    items = build_items()
    done = _cache()
    todo = {it["cache_key"]: it for it in items if it["cache_key"] not in done}
    chars_in = sum(len(it["input_text"]) for it in todo.values()) + len(RUBRIC) * len(todo)
    tok_in = chars_in / 3.5
    tok_out = 450 * len(todo)        # JSON answer plus low-effort thinking (assumption)
    pin, pout = PRICE_PER_MTOK[MODEL]
    std = tok_in / 1e6 * pin + tok_out / 1e6 * pout
    summary = dict(method_version=METHOD_VERSION, items=len(items), unique_inputs=len({i["cache_key"] for i in items}),
                   already_cached=len(done), to_send=len(todo),
                   by_population=dict(Counter(i["population"] for i in items)),
                   est_input_tokens=round(tok_in), est_output_tokens=tok_out,
                   est_cost_usd_standard=round(std, 2), est_cost_usd_batch=round(std / 2, 2),
                   note="Estimate only; output tokens include thinking and are uncertain. Nothing was sent.")
    WORK.mkdir(parents=True, exist_ok=True)
    with (WORK / "requests_preview.jsonl").open("w", encoding="utf-8") as f:
        for k, it in list(todo.items())[:20]:
            f.write(json.dumps(dict(custom_id=k, params=_params(it)), ensure_ascii=False) + "\n")
    print(json.dumps(summary, indent=2))
    return summary


def _client():
    import anthropic
    key = os.environ.get("ANTHROPIC_API_KEY") or _read_dotenv().get("ANTHROPIC_API_KEY")
    if not key:
        raise SystemExit("ANTHROPIC_API_KEY not set (see docs/text/sentiment_method.md). Nothing sent.")
    return anthropic.Anthropic(api_key=key)


def submit(confirm=False):
    if not confirm:
        raise SystemExit("Paid step: rerun with --confirm after approval. Nothing sent.")
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request
    items = build_items()
    done = _cache()
    todo = {it["cache_key"]: it for it in items if it["cache_key"] not in done}
    if not todo:
        print("Everything already cached; nothing to send.")
        return
    client = _client()
    batch = client.messages.batches.create(requests=[
        Request(custom_id=k, params=MessageCreateParamsNonStreaming(**_params(it))) for k, it in todo.items()])
    WORK.mkdir(parents=True, exist_ok=True)
    with (WORK / "batches.jsonl").open("a") as f:
        f.write(json.dumps(dict(batch_id=batch.id, submitted_at_utc=datetime.now(timezone.utc).isoformat(),
                                requests=len(todo), method_version=METHOD_VERSION)) + "\n")
    with (WORK / "pending_items.jsonl").open("a", encoding="utf-8") as f:
        for k, it in todo.items():
            f.write(json.dumps(dict(it, batch_id=batch.id), ensure_ascii=False) + "\n")
    print("Submitted batch", batch.id, "with", len(todo), "requests")


def collect(wait=True):
    client = _client()
    pending = {}
    for it in _jsonl(WORK / "pending_items.jsonl"):
        pending[it["cache_key"]] = it
    done = _cache()
    batches = [json.loads(l) for l in (WORK / "batches.jsonl").open()]
    with (WORK / "cache.jsonl").open("a", encoding="utf-8") as cache:
        for b in batches:
            while True:
                st = client.messages.batches.retrieve(b["batch_id"])
                if st.processing_status == "ended" or not wait:
                    break
                time.sleep(60)
            if st.processing_status != "ended":
                print(b["batch_id"], st.processing_status); continue
            for r in client.messages.batches.results(b["batch_id"]):
                if r.custom_id in done:
                    continue
                rec = dict(cache_key=r.custom_id, batch_id=b["batch_id"], status=r.result.type,
                           retrieved_at_utc=datetime.now(timezone.utc).isoformat(), method_version=METHOD_VERSION)
                if r.result.type == "succeeded":
                    msg = r.result.message
                    rec.update(message_id=msg.id, model=msg.model, stop_reason=msg.stop_reason,
                               usage=msg.usage.to_dict())
                    text = next((blk.text for blk in msg.content if blk.type == "text"), None)
                    try:
                        rec["output"] = json.loads(text) if text else None
                    except json.JSONDecodeError:
                        rec.update(status="failed_parse", raw_text=text)
                    if msg.stop_reason == "refusal":
                        rec["status"] = "refused"
                else:
                    rec["error"] = str(getattr(r.result, "error", ""))[:500]
                cache.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("collected; cache now", len(_cache()), "succeeded")


def apply():
    """Turn cached outputs into versioned annotations (one per record x target)."""
    items = build_items()
    cache = {}
    for r in _jsonl(WORK / "cache.jsonl"):
        cache[r["cache_key"]] = r          # last record per key wins (retries)
    anns, stats = [], Counter()
    for it in items:
        r = cache.get(it["cache_key"])
        base = dict(document_id=it["document_id"], target_link_id=it.get("target_link_id"),
                    origin="ai_generated", annotator=MODEL, method_id=METHOD_ID, method_version=METHOD_VERSION,
                    prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION,
                    inference_settings=dict(model=MODEL, effort=EFFORT, max_tokens=MAX_TOKENS,
                                            thinking="adaptive (model default)", api="message_batches"),
                    input_sha256=it["input_sha256"], population=it["population"],
                    review_status="ai_generated_not_independently_validated", independent=False,
                    processing_version=config.PROCESSING_VERSION)
        if not r or r["status"] != "succeeded" or not r.get("output"):
            status = "not_processed" if not r else r["status"]
            anns.append(dict(base, task="annotation_status", target_id=it["target_id"], label=status,
                             annotated_at=r.get("retrieved_at_utc") if r else None))
            stats[f"{it['population']}|{status}"] += 1
            continue
        o, when = r["output"], r["retrieved_at_utc"]
        prov = dict(message_id=r.get("message_id"), model_returned=r.get("model"), annotated_at=when)
        if it["task"] == "company_headline":
            rel = o["about_target"]
            sent = o["sentiment"] if rel == "yes" else "not_applicable"
            anns.append(dict(base, **prov, task="target_relevance", target_id=it["target_id"], label=rel,
                             reason=o["reason"]))
            anns.append(dict(base, **prov, task="sentiment_toward_target", target_id=it["target_id"],
                             label=sent, evidence_excerpt=o["evidence_excerpt"], reason=o["reason"]))
            stats[f"{it['population']}|{sent}"] += 1
        else:
            rel = o["crypto_related"]
            anns.append(dict(base, **prov, task="crypto_relevance", target_id="crypto_topic", label=rel,
                             reason=o["relevance_reason"], government_doge_only=o["government_doge_only"],
                             insufficient_context=o["insufficient_context"]))
            targets = o["targets"] if rel == "yes" else []
            for t in targets:
                anns.append(dict(base, **prov, task="sentiment_toward_target", target_id=t["target"],
                                 label=t["sentiment"], evidence_excerpt=t["evidence_excerpt"], reason=t["reason"]))
                stats[f"{it['population']}|{t['target']}|{t['sentiment']}"] += 1
            if rel == "yes" and not targets:
                stats[f"{it['population']}|relevant_without_target"] += 1
            stats[f"{it['population']}|relevance_{rel}"] += 1
    for a in anns:
        a["_id"] = a["annotation_id"] = "ann:" + hashlib.sha1("\x1f".join(
            [a["document_id"], a["target_id"], a["task"], METHOD_ID, METHOD_VERSION]).encode()).hexdigest()[:16]
    out = config.output_dir() / "annotations_llm.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for a in sorted(anns, key=lambda a: a["_id"]):
            f.write(json.dumps(a, ensure_ascii=False, sort_keys=True) + "\n")
    (config.output_dir() / "annotations_llm_summary.json").write_text(json.dumps(dict(
        method_version=METHOD_VERSION, items=len(items), annotations=len(anns), counts=dict(sorted(stats.items())),
        statement="AI-generated; not independently validated against human labels."), indent=2) + "\n")
    print(json.dumps(dict(sorted(stats.items())), indent=2))


def main(argv=None):
    argv = argv or []
    cmd = argv[0] if argv else ""
    if cmd == "dry-run":
        dry_run()
    elif cmd == "submit":
        submit("--confirm" in argv)
    elif cmd == "collect":
        collect(wait="--no-wait" not in argv)
    elif cmd == "apply":
        apply()
    else:
        print(__doc__)
