"""
    python src/run_text_pipeline.py sentiment-v2 news
    python src/run_text_pipeline.py sentiment-v2 social
    python src/run_text_pipeline.py sentiment-v2 telegram
    python src/run_text_pipeline.py sentiment-v2 reddit
"""
import csv
import gzip
import json
import time
from datetime import datetime, timezone

from . import config
from .expansion_rules import targets_for

MODELS = {
    "finbert": "ProsusAI/finbert",
    "twitter": "cardiffnlp/twitter-roberta-base-sentiment-latest",
}
OUT = config.ROOT / "data/processed/text/sentiment-v2"
BATCH = 64
MAX_TOKENS = 128
TARGETS = ("BTC", "ETH", "crypto_general")
SUBREDDIT_DEFAULT = {"Bitcoin": "BTC", "btc": "BTC", "ethereum": "ETH", "ethfinance": "ETH"}

_loaded = {}


def revision(name):
    from pathlib import Path
    from huggingface_hub.constants import HF_HUB_CACHE
    ref = Path(HF_HUB_CACHE) / f"models--{name.replace('/', '--')}" / "refs" / "main"
    return ref.read_text().strip() if ref.exists() else None


def load_models():
    if _loaded:
        return _loaded
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    for key, name in MODELS.items():
        tok = AutoTokenizer.from_pretrained(name)
        model = AutoModelForSequenceClassification.from_pretrained(name).to(device).eval()
        labels = {i: l.lower() for i, l in model.config.id2label.items()}
        labels = {i: {"bullish": "positive", "bearish": "negative"}.get(l, l) for i, l in labels.items()}
        _loaded[key] = dict(tok=tok, model=model, labels=labels, device=device, revision=revision(name))
    return _loaded


def score(texts):
    import torch
    models = load_models()
    out = [dict() for _ in texts]
    for key, m in models.items():
        for i in range(0, len(texts), BATCH):
            chunk = [t or "" for t in texts[i:i + BATCH]]
            with torch.no_grad():
                enc = m["tok"](chunk, padding=True, truncation=True, max_length=MAX_TOKENS,
                               return_tensors="pt").to(m["device"])
                probs = torch.softmax(m["model"](**enc).logits.float(), -1).cpu().tolist()
            for j, p in enumerate(probs):
                d = {m["labels"][k]: v for k, v in enumerate(p)}
                row = out[i + j]
                row[f"{key}_pos"] = round(d["positive"], 4)
                row[f"{key}_neu"] = round(d["neutral"], 4)
                row[f"{key}_neg"] = round(d["negative"], 4)
                row[f"{key}_score"] = round(d["positive"] - d["negative"], 4)
    for row in out:
        row["score"] = round(sum(row[f"{k}_score"] for k in models) / len(models), 4)
    return out


def period(ts):
    return "development" if ts < "2025-01-01" else "holdout_2025"


def keep_targets(found, default=None):
    t = [x for x in found if x in TARGETS]
    if not t and default:
        t = [default]
    return ";".join(t)


def write(source, rows, append=False):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{source}.csv.gz"
    if not rows:
        return path
    fields = list(rows[0])
    new = not (append and path.exists())
    with gzip.open(path, "wt" if new else "at", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerows(rows)
    return path


def scored(base_rows, texts):
    t0 = time.time()
    results = score(texts)
    rows = [dict(**b, **r) for b, r in zip(base_rows, results)]
    rate = len(texts) / max(time.time() - t0, 1e-9)
    return rows, rate


def run_news():
    from .mongo_store import connect
    client, db = connect()
    base, texts = [], []
    for coll in ("expansion_documents", "expansion_documents_holdout_2025"):
        for d in db[coll].find({"eligibility.eligible": True}):
            ts = (d.get("timestamp") or {}).get("published_at_utc")
            day = ts or (d.get("timestamp") or {}).get("published_date")
            base.append(dict(
                doc_id=d["document_id"], source="news_official",
                sub_source=d["source"]["source_key"], actor_type=d["actor"]["actor_type"],
                content_type=d.get("content_type"), published_at_utc=ts,
                timestamp_precision=(d.get("timestamp") or {}).get("precision"),
                period=period(day), targets=";".join(t for t in d.get("sentiment_targets") or [] if t in TARGETS),
                influence=None))
            texts.append(" ".join(x for x in (d.get("title"), d.get("lede")) if x))
    client.close()
    rows, rate = scored(base, texts)
    print(f"news_official: {len(rows):,} documents scored ({rate:.0f}/s)")
    return write("news_official", rows)


def run_social():
    from .mongo_store import connect
    client, db = connect()
    routes = {a["document_id"]: a.get("label") for a in db.annotations.find(
        {"method_id": "crypto_relevance_routing"}, {"document_id": 1, "label": 1})}
    base, texts = [], []
    for coll in ("documents", "documents_holdout_2025"):
        for d in db[coll].find({"doc_type": "social_post"}):
            if routes.get(d["document_id"]) != "explicit_crypto_text":
                continue
            ts = (d.get("timestamp") or {}).get("published_at_utc")
            text = d.get("text_clean") or ""
            base.append(dict(
                doc_id=d["document_id"], source="musk_trump", sub_source=d["actor"].get("actor_id"),
                actor_type="individual", content_type=d.get("relationship", {}).get("authorship"),
                published_at_utc=ts, timestamp_precision="second", period=period(ts),
                targets=keep_targets(targets_for(text), "crypto_general"), influence=None))
            texts.append(text)
    client.close()
    rows, rate = scored(base, texts)
    print(f"musk_trump: {len(rows):,} crypto posts scored ({rate:.0f}/s)")
    return write("musk_trump", rows)


def run_telegram():
    folder = config.ROOT / "data/raw/social/telegram"
    base, texts = [], []
    for f in sorted(folder.glob("*/messages.jsonl.gz")):
        if f.parent.name == "whale_alert_io":
            continue
        for line in gzip.open(f, "rt", encoding="utf-8"):
            m = json.loads(line)
            if not m["text"]:
                continue
            base.append(dict(
                doc_id=f"telegram:{m['channel']}:{m['message_id']}", source="telegram",
                sub_source=m["channel"], actor_type=m["channel_type"], content_type="channel_message",
                published_at_utc=m["published_at_utc"], timestamp_precision="second",
                period=period(m["published_at_utc"]), targets=keep_targets(targets_for(m["text"])),
                influence=m.get("views")))
            texts.append(m["text"])
    rows, rate = scored(base, texts)
    print(f"telegram: {len(rows):,} messages scored ({rate:.0f}/s)")
    return write("telegram", rows)


def run_reddit():
    folder = config.ROOT / "data/raw/social/reddit"
    path = OUT / "reddit.csv.gz"
    done_file = OUT / "reddit_done.txt"
    done = set(done_file.read_text().split()) if done_file.exists() and path.exists() else set()
    if not done:
        path.unlink(missing_ok=True)
        done_file.unlink(missing_ok=True)
    total = 0
    for f in sorted(folder.glob("*/*.jsonl.gz")):
        key = f"{f.parent.name}/{f.name}"
        if key in done:
            continue
        base, texts = [], []
        for line in gzip.open(f, "rt", encoding="utf-8"):
            p = json.loads(line)
            ts = datetime.fromtimestamp(int(p["created_utc"]), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            body = (p.get("selftext") or "")
            if body in ("[removed]", "[deleted]"):
                body = ""
            text = " ".join(x for x in (p.get("title"), body[:400]) if x)
            found = [t for t in targets_for(text) if t in ("BTC", "ETH")]
            default = SUBREDDIT_DEFAULT.get(p["subreddit"])
            if not found and not default:
                continue
            base.append(dict(
                doc_id=f"reddit:{p['id']}", source="reddit", sub_source=p["subreddit"],
                actor_type="reddit_user", content_type="post", published_at_utc=ts,
                timestamp_precision="second", period=period(ts), targets=";".join(found or [default]),
                influence=p.get("score")))
            texts.append(text)
        if texts:
            rows, rate = scored(base, texts)
            write("reddit", rows, append=True)
            total += len(rows)
            print(f"reddit {key}: {len(rows):,} posts ({rate:.0f}/s), total {total:,}", flush=True)
        with open(done_file, "a") as fh:
            fh.write(key + "\n")
    return path


def save_model_info():
    OUT.mkdir(parents=True, exist_ok=True)
    info = {k: dict(name=MODELS[k], revision=v["revision"], device=v["device"])
            for k, v in load_models().items()}
    info["max_tokens"] = MAX_TOKENS
    (OUT / "models.json").write_text(json.dumps(info, indent=2) + "\n")


def main(argv=None):
    jobs = {"news": run_news, "social": run_social, "telegram": run_telegram, "reddit": run_reddit}
    argv = argv or []
    if not argv or argv[0] not in jobs:
        print(__doc__)
        return
    save_model_info()
    print(jobs[argv[0]]())
