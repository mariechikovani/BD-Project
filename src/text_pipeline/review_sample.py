"""Human-review samples: calibration round and main review options.

    python src/run_text_pipeline.py review-sample                 # dry run: both options
    python src/run_text_pipeline.py review-sample calibration     # writes the 12-post calibration round
    python src/run_text_pipeline.py review-sample write weekend   # main batch (only after approval)
    python src/run_text_pipeline.py review-sample write full

Sampling frame: development-period social posts (2023-2024). Groups are
DISJOINT and each item records its inclusion probability:
  CAL  12 calibration posts chosen by documented category rules; their related
       groups are removed from every other block and never used for evaluation.
  A    census of posts with a v2 crypto cue (inclusion probability 1).
  B1   stratified random sample of NON-risk no-cue posts, by actor x quarter
       (probability n_h / N_h).
  B2   simple random sample of RISK no-cue posts: crypto-like handle substring
       or crypto-site link (probability n / N_risk). Deliberately enriched.
  C    random company-news headlines from the expanded collection, by ticker.
Population-level miss rates for no-cue posts are estimated by weighting B1 and
B2 with 1 / inclusion probability; B2 alone never represents the archive.

Raters never see AI output, model predictions, routes, block names or market
data; A and B items are shuffled together. Related posts (same exact-text
group or repost parent) share a split: 30% development, 70% evaluation.
"""
import csv
import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone

from . import config

SEED = 20261101
OPTIONS = {
    "weekend": dict(b1_per_stratum=6, b2=50, c_per_ticker=20),
    "full": dict(b1_per_stratum=12, b2=100, c_per_ticker=40),
}
DEV_SHARE = 0.30
RATERS = ["R1", "R2", "R3", "R4"]
# Planning guesses until the calibration round measures real times.
SECONDS = dict(A=45, B=15, C=30)
RISK_HANDLE = re.compile(r"(?<!\w)@\w*(?:crypto|btc|doge|coin|eth|satoshi|nft|bitcoin)\w*", re.I)
RISK_LINK = re.compile(r"https?://(?:www\.)?(?:coindesk|cointelegraph|theblock|decrypt|bitcoinmagazine|"
                       r"binance|coinbase|coinmarketcap|coingecko)\.", re.I)
CAL_DIR = config.ROOT / "data/review/calibration_v1"
CAL_CATEGORIES = [   # (label, predicate on (doc, v2 annotation))
    ("explicit_bitcoin", lambda d, a: a["label"] == "explicit_crypto_text" and "BTC" in a["target_candidates"]),
    ("explicit_crypto_general", lambda d, a: a["label"] == "explicit_crypto_text" and a["target_candidates"] == ["crypto_general"]),
    ("nft_collectibles", lambda d, a: "NFT_COLLECTIBLES" in a["target_candidates"]),
    ("explicit_dogecoin", lambda d, a: "DOGE_COIN" in a["target_candidates"]),
    ("doge_government_wording", lambda d, a: a["label"] == "doge_government_wording"),
    ("doge_handle_only", lambda d, a: a["label"] == "doge_government_handle_only"),
    ("doge_bare_token", lambda d, a: a["label"] == "doge_token_unresolved"),
    ("ambiguous_term", lambda d, a: a["label"] == "context_dependent_term"),
    ("repost_with_cue", lambda d, a: a["cue_present"] and d["relationship"]["post_type"] == "repost"),
    ("media_only_no_text", lambda d, a: d["quality_flags"].get("media_only")),
    ("reply_missing_context", lambda d, a: not a["cue_present"] and d["relationship"]["post_type"] == "reply_or_mention"
     and len(d["text_clean"] or "") > 40),
    ("clearly_unrelated", lambda d, a: not a["cue_present"] and d["relationship"]["post_type"] == "original_or_unidentified"
     and len(d["text_clean"] or "") > 60),
]


_RT_PREFIX = re.compile(r"^(?:RT:?\s*(?:https?://\S+)?\s*|RT @\w+:?\s*)", re.I)


def content_key(d):
    """Near-duplicate key: text without repost prefix, links, handles, case or spacing."""
    t = _RT_PREFIX.sub("", d["text_clean"] or "")
    t = re.sub(r"https?://\S+|(?<!\w)@\w+", " ", t)
    t = re.sub(r"\W+", " ", t).strip().lower()
    return t[:160] if len(t) >= 30 else None


def suffix_key(d):
    """Second key from the END of the text: survives glued repost handles
    ('RT @realDonaldTrumpBack by...'); skipped for text cut off with '…'."""
    raw = (d["text_clean"] or "").rstrip()
    if raw.endswith("…"):
        return None
    t = re.sub(r"https?://\S+|(?<!\w)@\w+", " ", raw)
    t = re.sub(r"\W+", " ", t).strip().lower()
    return t[-80:] if len(t) >= 60 else None


def build_groups(docs):
    """Union related posts (same near-duplicate text, same repost/quote parent, parent itself)."""
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    for k, d in docs.items():
        find(k)
        ck = content_key(d)
        if ck:
            union(k, "ck:" + ck)
        sk = suffix_key(d)
        if sk:
            union(k, "sk:" + sk)
        par = d["relationship"].get("parent_document_id")
        if par:
            union(k, par)
    return {k: "grp:" + hashlib.sha1(find(k).encode()).hexdigest()[:12] for k in docs}


_GROUPS = {}


def _group(d):
    return _GROUPS.get(d["document_id"], d["document_id"])


def _split(group_id):
    h = int(hashlib.sha256(f"{SEED}:{group_id}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "development" if h < DEV_SHARE else "evaluation"


def _quarter(ts):
    return f"{ts[:4]}Q{(int(ts[5:7]) - 1) // 3 + 1}"


def _risk(d):
    t = d["text_original"] or ""
    return bool(RISK_HANDLE.search(t) or RISK_LINK.search(t))


def load():
    out = config.output_dir()
    v2 = {}
    for line in (out / "annotations.jsonl").open(encoding="utf-8"):
        a = json.loads(line)
        if a["method_id"] == "crypto_relevance_routing":
            v2[a["document_id"]] = a
    docs = {}
    for line in (out / "documents_development.jsonl").open(encoding="utf-8"):
        d = json.loads(line)
        if d["doc_type"] == "social_post":
            docs[d["document_id"]] = d
    _GROUPS.clear()
    _GROUPS.update(build_groups(docs))
    return docs, v2


def calibration_items(docs, v2):
    rng = random.Random(SEED - 1)
    chosen, groups = [], set()
    for label, pred in CAL_CATEGORIES:
        pool = sorted(k for k in docs if pred(docs[k], v2[k]) and _group(docs[k]) not in groups)
        k = rng.choice(pool)
        chosen.append((label, k, len(pool)))
        groups.add(_group(docs[k]))
    return chosen, groups


def build(option, docs, v2):
    spec = OPTIONS[option]
    cal, cal_groups = calibration_items(docs, v2)
    eligible = {k for k in docs if _group(docs[k]) not in cal_groups}
    rng = random.Random(SEED)
    items = []
    cue = sorted(k for k in eligible if v2[k]["cue_present"])
    items += [dict(block="A", document_id=k, stratum="cue_census", N=len(cue), n=len(cue)) for k in cue]
    nocue = [k for k in eligible if not v2[k]["cue_present"]]
    risk = sorted(k for k in nocue if _risk(docs[k]))
    nonrisk = defaultdict(list)
    for k in nocue:
        if not _risk(docs[k]):
            d = docs[k]
            nonrisk[(d["actor"]["actor_id"], _quarter(d["timestamp"]["published_at_utc"]))].append(k)
    for key in sorted(nonrisk):
        pool = sorted(nonrisk[key])
        n = min(spec["b1_per_stratum"], len(pool))
        items += [dict(block="B1", document_id=k, stratum=f"{key[0]}|{key[1]}", N=len(pool), n=n)
                  for k in rng.sample(pool, n)]
    n = min(spec["b2"], len(risk))
    items += [dict(block="B2", document_id=k, stratum="risk_no_cue", N=len(risk), n=n)
              for k in sorted(rng.sample(risk, n))]
    for it in items:
        it["inclusion_probability"] = it["n"] / it["N"]
        it["weight"] = it["N"] / it["n"]
        it["group"] = _group(docs[it["document_id"]])
        it["split"] = _split(it["group"])
    news = []
    ars = config.PROCESSED_TEXT / "news_collection/ars_technica/ars-sitemap-1.0/articles.jsonl"
    if ars.exists():
        pilot = {r["source_url"].rstrip("/") for r in csv.DictReader(config.NEWS_PILOT_LABELS.open(encoding="utf-8"))}
        by_t = defaultdict(list)
        for line in ars.open(encoding="utf-8"):
            r = json.loads(line)
            if (r["eligible_company_news"] and r["period"] == "development"
                    and r["url"].rstrip("/") not in pilot and not r.get("redirected_off_site")):
                for t in r["company_in_headline"].split(";"):
                    by_t[t].append(r)
        for t in sorted(by_t):
            pool = sorted(by_t[t], key=lambda r: r["url"])
            n = min(spec["c_per_ticker"], len(pool))
            for r in rng.sample(pool, n):
                news.append(dict(block="C", document_id=r["url"], stratum=t, N=len(pool), n=n,
                                 inclusion_probability=n / len(pool), weight=len(pool) / n,
                                 group=r["url"], split=_split(r["url"]), record=r, ticker=t))
    population = dict(development_social_posts=len(docs), calibration_posts=len(cal),
                      excluded_with_calibration_groups=len(docs) - len(eligible),
                      cue_posts_eligible=len(cue), no_cue_posts=len(nocue),
                      no_cue_risk=len(risk), no_cue_nonrisk=len(nocue) - len(risk))
    return cal, items, news, population


def summarise(option, items, news, population):
    blocks = Counter(i["block"] for i in items)
    sent_items = blocks["A"] + len(news)          # always get target + sentiment questions
    rel_first = blocks["B1"] + blocks["B2"]      # relevance first; sentiment only if a rater says yes
    ratings = 2 * (len(items) + len(news))
    secs = 2 * (blocks["A"] * SECONDS["A"] + rel_first * SECONDS["B"] + len(news) * SECONDS["C"])
    return dict(option=option, seed=SEED, population=population,
                blocks=dict(blocks, C=len(news)), items=len(items) + len(news),
                items_with_sentiment_questions=sent_items, items_relevance_first=rel_first,
                ratings_total=ratings, ratings_per_person=ratings // len(RATERS),
                sentiment_ratings_per_person=2 * sent_items // len(RATERS),
                relevance_first_ratings_per_person=2 * rel_first // len(RATERS),
                est_hours_per_person=round(secs / len(RATERS) / 3600, 1),
                splits=dict(Counter(i["split"] for i in items + news)))


def assign(n_items, rng):
    pairs = [(a, b) for i, a in enumerate(RATERS) for b in RATERS[i + 1:]]
    out = []
    for i in range(n_items):
        if i % len(pairs) == 0:
            rng.shuffle(pairs)
        out.append(pairs[i % len(pairs)])
    return out


def _context_notes(d):
    notes = []
    pt = d["relationship"]["post_type"]
    if pt == "reply_or_mention":
        notes.append("Reply or mention: the post it answers is not shown")
    if pt == "repost":
        notes.append("REPOST: these words may be another account's, shared by the author")
    if d["relationship"].get("quoted_context_available"):
        notes.append("Quotes/reposts another post whose text is not shown")
    if d["quality_flags"].get("suspected_truncation"):
        notes.append("May be cut off (ends with …)")
    if d["media"]["status"] == "present":
        notes.append(f"{d['media']['count']} image/video attached but not shown")
    if d["media"]["status"] == "unknown_not_in_archive":
        notes.append("Archive does not record attached media")
    if re.search(r"https?://", d["text_clean"] or ""):
        notes.append("Contains a link (not opened)")
    return "; ".join(notes)


HEAD = ["item_id", "platform", "author", "date_utc", "text", "context_notes", "company_target_if_given",
        "Q1_crypto_related", "Q2_target", "Q3_sentiment_toward_target", "Q4_confidence", "notes"]
CHOICES = {"H": '"yes,no,unclear"',
           "I": '"BTC,ETH,DOGE_COIN,NFT_COLLECTIBLES,crypto_general,other_crypto_asset,not_crypto,unclear"',
           "J": '"positive,negative,neutral,unclear,not_applicable"', "K": '"high,medium,low"'}


def _workbook(path, rows, timing=False):
    from openpyxl import Workbook
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = "items"
    ws.append(HEAD)
    for r in rows:
        ws.append([r["item_id"], r["platform"], r["author"], r["date_utc"], None, r["context"],
                   r["target_fixed"], None, None, None, None, None])
        c = ws.cell(row=ws.max_row, column=5)
        c.value = r["text"]
        c.data_type = "s"     # always text, never a formula
    for col, formula in CHOICES.items():
        dv = DataValidation(type="list", formula1=formula, allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{ws.max_row}")
    ws.column_dimensions["E"].width = 90
    ws.freeze_panes = "B2"
    if timing:
        t = wb.create_sheet("timing")
        for row in (["Write the clock time when you start and finish, and any instruction that was unclear."],
                    ["start_time (HH:MM)", None], ["finish_time (HH:MM)", None],
                    ["unclear_instructions_or_items", None]):
            t.append(row)
    wb.save(path)


def _social_row(d):
    return dict(platform=d["source"]["platform_name"], author=d["actor"]["name"],
                date_utc=d["timestamp"]["published_date"],
                text=d["text_clean"] if d["text_clean"] else "[no text in archive]",
                target_fixed="", context=_context_notes(d))


def write_calibration():
    docs, v2 = load()
    cal, _ = calibration_items(docs, v2)
    (CAL_DIR / "for_raters").mkdir(parents=True, exist_ok=False)
    (CAL_DIR / "private").mkdir(parents=True, exist_ok=False)
    rows = []
    for i, (label, k, pool) in enumerate(cal, 1):
        rows.append(dict(item_id=f"P{i:02d}", **_social_row(docs[k])))
    rng = random.Random(SEED + 7)
    for r in RATERS:   # every rater rates all 12, in a different order
        order = rows[:]
        rng.shuffle(order)
        _workbook(CAL_DIR / "for_raters" / f"calibration_{r}.xlsx", order, timing=True)
    with (CAL_DIR / "private/calibration_key.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["item_id", "selection_category", "document_id", "category_pool_size", "group",
                    "use", "excluded_from_evaluation"])
        for i, (label, k, pool) in enumerate(cal, 1):
            w.writerow([f"P{i:02d}", label, k, pool, _group(docs[k]), "calibration_only", True])
    (CAL_DIR / "private/manifest.json").write_text(json.dumps(dict(
        created_at_utc=datetime.now(timezone.utc).isoformat(), seed=SEED - 1,
        rule="one post per category, chosen at random from the category pool, distinct groups",
        processing_version=config.PROCESSING_VERSION), indent=2) + "\n")
    print(f"Wrote calibration round to {CAL_DIR}")


def write_main(option):
    docs, v2 = load()
    cal, items, news, population = build(option, docs, v2)
    rows = []
    for it in items:
        rows.append(dict(it, kind="social", target_fixed="", **_social_row(docs[it["document_id"]])))
    for it in news:
        r = it.pop("record")
        rows.append(dict(it, kind="news", platform="Ars Technica (headline only)", author="Ars Technica",
                         date_utc=(r["published_at_utc"] or "")[:10], text=r["headline"],
                         target_fixed=it["ticker"], context="Judge the headline only"))
    rng = random.Random(SEED + 1)
    rng.shuffle(rows)
    pairs = assign(len(rows), rng)
    base = config.ROOT / "data/review" / f"review_batch_v1_{option}"
    (base / "for_raters").mkdir(parents=True, exist_ok=False)
    (base / "private").mkdir(parents=True, exist_ok=False)
    per = defaultdict(list)
    keys = []
    for i, (r, pair) in enumerate(zip(rows, pairs), 1):
        r["item_id"] = f"I{i:04d}"
        keys.append({k: r.get(k) for k in ("item_id", "kind", "block", "document_id", "stratum", "N", "n",
                                           "inclusion_probability", "weight", "group", "split", "target_fixed")}
                    | dict(rater_a=pair[0], rater_b=pair[1]))
        for p in pair:
            per[p].append(r)
    for p, rs in per.items():
        _workbook(base / "for_raters" / f"review_{p}.xlsx", sorted(rs, key=lambda x: x["item_id"]))
    with (base / "private/item_key.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(keys[0])); w.writeheader(); w.writerows(keys)
    (base / "private/sample_manifest.json").write_text(json.dumps(
        summarise(option, items, news, population), indent=2) + "\n")
    print(f"Wrote {len(rows)} items to {base}")


def main(argv=None):
    argv = argv or []
    if argv[:1] == ["calibration"]:
        write_calibration()
    elif argv[:1] == ["write"] and len(argv) > 1 and argv[1] in OPTIONS:
        write_main(argv[1])
    else:
        docs, v2 = load()
        for opt in OPTIONS:
            cal, items, news, pop = build(opt, docs, v2)
            print(json.dumps(summarise(opt, items, news, pop), indent=2))
        print("DRY RUN: no files written.")
