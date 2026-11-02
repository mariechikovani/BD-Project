"""Relevance screening v2: review routing for every development-period post.

Approved by Jade (2026-10-31) as a REVIEW-ROUTING tool, not final relevance
labels. v1 (src/screen_social_posts.py) is preserved unchanged.

Each post gets exactly one route (priority order):
  1 explicit_crypto_text            explicit crypto term in the post body
                                    (handles and URLs removed); includes Dogecoin
  2 doge_government_wording         'doge' with explicit government wording
  3 doge_government_handle_only     'doge' only as the @DOGE handle (NOT treated
                                    as definitely government-related)
  4 doge_token_unresolved           bare 'DOGE' token, context unclear
  5 crypto_cue_only_in_handle_or_url  crypto term only inside a handle/URL
  6 context_dependent_term          ambiguous term (coin, token, wallet, mining...)
  7 no_crypto_cue                   none of the above
Routes 1-6 are "cue present" and go to human review; route 7 is audited by a
random sample to look for missed relevant content.

Target candidates (for review, not final): BTC, ETH, DOGE_COIN, crypto_general.
A post can name more than one. Nothing is assigned BTC/ETH unless named.
"""
import csv
import hashlib
import json
import re
from collections import Counter

from . import config, textclean

# 2.1 = same routing rules as 2.0; context_flags corrected after Truth Social
# "RT: <url>" posts were reclassified as quotes (2026-10-31). 2.0 stays in MongoDB as history.
METHOD = dict(method_id="crypto_relevance_routing", method_version="2.1",
              annotator="src/text_pipeline/relevance_v2.py")

EXPLICIT = re.compile(
    r"\b(?:bitcoins?|bitcoiners?|btc|ethereum|eth|crypto(?:currency|currencies|s)?|"
    r"blockchains?|nfts?|stablecoins?|cbdcs?|defi|decentralized\s+finance|"
    r"tokeni[sz](?:ation|ed|ing)|digital\s+(?:assets?|currenc(?:y|ies)|trading\s+cards?)|"
    r"world\s*liberty(?:\s*financial)?|worldlibertyfi|wlfi|dogecoin|altcoins?|memecoins?|"
    r"shitcoins?|satoshi|hodl|web3|coinbase|binance|ftx|microstrategy|lightning\s+network|"
    r"usdc|usdt|solana|xrp)\b|\$(?:btc|eth|doge)\b|#(?:bitcoin|crypto|dogecoin|btc|eth)\b", re.I)
DOGE = re.compile(r"\bdoge\b", re.I)
GOV_WORDING = re.compile(
    r"department\s+of\s+government\s+efficiency|government\s+efficiency|"
    r"\bD\.O\.G\.E\b|\bDOGE\s+(?:team|cuts?|savings|staff|office|website|department)\b", re.I)
GOV_HANDLE = re.compile(r"(?<!\w)@DOGE\b", re.I)
AMBIGUOUS = re.compile(r"\b(?:coins?|tokens?|wallets?|sats|mining|miners?|tether|ether|sbf|mint(?:ed|ing)?)\b", re.I)
URL = re.compile(r"https?://\S+")
HANDLE = re.compile(r"(?<!\w)@\w+")

TARGET_RULES = [
    ("BTC", re.compile(r"\bbitcoins?\b|\bbitcoiners?\b|\bbtc\b|\$btc\b|\bsatoshi\b|lightning\s+network", re.I)),
    ("ETH", re.compile(r"\bethereum\b|\beth\b|\$eth\b", re.I)),
    ("DOGE_COIN", re.compile(r"\bdogecoin\b|\$doge\b|#dogecoin", re.I)),
    # NFTs/collectibles are kept apart: not Bitcoin- or Ethereum-specific.
    ("NFT_COLLECTIBLES", re.compile(r"\bnfts?\b|digital\s+trading\s+cards?", re.I)),
]


def _body(surface: str) -> str:
    return HANDLE.sub(" ", URL.sub(" ", surface))


def route(text_original: str | None) -> dict:
    s = textclean.keyword_surface(text_original or "")
    body = _body(s)
    explicit_body = sorted({m.group(0).lower() for m in EXPLICIT.finditer(body)})
    explicit_any = sorted({m.group(0).lower() for m in EXPLICIT.finditer(s)})
    doge_body = bool(DOGE.search(GOV_HANDLE.sub(" ", s)))
    ambiguous = sorted({m.group(0).lower() for m in AMBIGUOUS.finditer(body)})
    if explicit_body:
        r = "explicit_crypto_text"
    elif DOGE.search(s) and GOV_WORDING.search(s):
        r = "doge_government_wording"
    elif GOV_HANDLE.search(s) and not doge_body:
        r = "doge_government_handle_only"
    elif DOGE.search(body):
        r = "doge_token_unresolved"
    elif explicit_any or DOGE.search(s):
        r = "crypto_cue_only_in_handle_or_url"
    elif ambiguous:
        r = "context_dependent_term"
    else:
        r = "no_crypto_cue"
    targets = [t for t, rx in TARGET_RULES if rx.search(body)]
    if r == "explicit_crypto_text" and not targets:
        targets = ["crypto_general"]
    return dict(route=r, explicit_terms_body=explicit_body, explicit_terms_any=explicit_any,
                ambiguous_terms=ambiguous, target_candidates=targets)


def relevance_v2_annotations(dev_social_docs):
    anns = []
    for d in dev_social_docs:
        r = route(d["text_original"])
        a = dict(document_id=d["document_id"], target_link_id=None, target_id="crypto_topic",
                 task="crypto_relevance_routing", origin="rule", **METHOD,
                 label=r["route"], cue_present=r["route"] != "no_crypto_cue",
                 matched_terms=r["explicit_terms_any"], explicit_terms_body=r["explicit_terms_body"],
                 ambiguous_terms=r["ambiguous_terms"], target_candidates=r["target_candidates"],
                 reason="review routing only; not a final relevance decision",
                 context_flags=dict(post_type=d["relationship"]["post_type"],
                                    media_status=d["media"]["status"],
                                    blank_text=d["quality_flags"].get("blank_text"),
                                    suspected_truncation=d["quality_flags"].get("suspected_truncation")),
                 annotated_at=None, review_status="routing_not_reviewed", independent=False,
                 processing_version=config.PROCESSING_VERSION)
        a["_id"] = a["annotation_id"] = "ann:" + hashlib.sha1("\x1f".join(
            [d["document_id"], "crypto_topic", a["task"], METHOD["method_id"],
             METHOD["method_version"], METHOD["annotator"]]).encode()).hexdigest()[:16]
        anns.append(a)
    return anns


def compare(out=None):
    out = out or config.output_dir()
    anns = [json.loads(l) for l in (out / "annotations.jsonl").open(encoding="utf-8")]
    v1 = {a["document_id"]: a for a in anns if a["method_id"] == "keyword_screen"}
    v2 = {a["document_id"]: a for a in anns if a["method_id"] == METHOD["method_id"]}
    docs = {}
    for line in (out / "documents_development.jsonl").open(encoding="utf-8"):
        d = json.loads(line)
        if d["doc_type"] == "social_post":
            docs[d["document_id"]] = d
    cross = Counter((v1[k]["label"], v2[k]["label"]) for k in v2)
    by_actor = Counter((docs[k]["actor"]["actor_id"], v2[k]["label"]) for k in v2)
    # DOGE reconciliation: population = development posts whose v1 terms include 'doge'.
    doge_pop = [k for k, a in v1.items() if "doge" in a["matched_terms"]]
    doge_only = [k for k in doge_pop if v1[k]["matched_terms"] == ["doge"]]
    doge_table = Counter(v2[k]["label"] for k in doge_only)
    doge_other = Counter((";".join(v1[k]["matched_terms"]), v2[k]["label"]) for k in doge_pop if k not in doge_only)
    added = sorted(k for k in v2 if v1[k]["label"] == "no_keyword_match" and v2[k]["cue_present"])
    rows = []
    for k in sorted(v2):
        a1, a2 = v1[k], v2[k]
        if a1["label"] == "keyword_candidate" or a2["cue_present"]:
            rows.append(dict(document_id=k, actor=docs[k]["actor"]["actor_id"],
                             published_at_utc=docs[k]["timestamp"]["published_at_utc"],
                             v1_label=a1["label"], v1_terms="; ".join(a1["matched_terms"]),
                             v2_route=a2["label"], v2_terms_body="; ".join(a2["explicit_terms_body"]),
                             v2_ambiguous="; ".join(a2["ambiguous_terms"]),
                             v2_targets="; ".join(a2["target_candidates"]),
                             post_type=docs[k]["relationship"]["post_type"],
                             text_clean=docs[k]["text_clean"]))
    with (out / "relevance_v2_vs_v1.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    report = dict(
        population="development-period social posts", posts=len(v2),
        v2_routes=dict(Counter(a["label"] for a in v2.values())),
        v2_routes_by_actor={f"{a}|{r}": n for (a, r), n in sorted(by_actor.items())},
        v1_x_v2={f"{a}|{b}": n for (a, b), n in sorted(cross.items())},
        v2_cue_present=sum(a["cue_present"] for a in v2.values()),
        v1_candidates_with_no_v2_cue=sorted(k for k in v2 if v1[k]["label"] == "keyword_candidate"
                                            and not v2[k]["cue_present"]),
        added_by_v2_not_in_v1=len(added),
        added_by_v2_routes=dict(Counter(v2[k]["label"] for k in added)),
        added_by_v2_terms=dict(Counter(t for k in added for t in (v2[k]["explicit_terms_body"] or v2[k]["ambiguous_terms"]))),
        doge_reconciliation=dict(
            population_all_v1_doge_matches=len(doge_pop),
            v1_doge_only_candidates=len(doge_only),
            v1_doge_only_by_v2_route=dict(doge_table),
            v1_doge_plus_other_term=len(doge_pop) - len(doge_only),
            v1_doge_plus_other_term_detail={f"{a}|{b}": n for (a, b), n in doge_other.items()}),
    )
    (out / "relevance_v2_report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main(argv=None):
    print(json.dumps(compare(), indent=2)[:4000])
